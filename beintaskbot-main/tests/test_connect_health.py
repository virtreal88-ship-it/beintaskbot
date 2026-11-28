from datetime import datetime, timedelta, timezone
import json
import unittest
from unittest.mock import patch, AsyncMock, Mock
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tenant_connect_health as health

TENANT='00000000-0000-4000-8000-000000000123'

NOW = datetime(2026,11,11,12,tzinfo=timezone.utc)

class PolicyTests(unittest.TestCase):
    def observe(self, state, status, seconds=0):
        return health.observe(state,status,(NOW+timedelta(seconds=seconds)).isoformat(),NOW+timedelta(seconds=seconds))

    def test_disconnect_debounce(self):
        state,_=self.observe({},'disconnected')
        self.assertFalse(health.due(state,NOW+timedelta(seconds=89)))
        self.assertTrue(health.due(state,NOW+timedelta(seconds=90)))

    def test_connecting_longer_debounce(self):
        state,_=self.observe({},'connecting')
        self.assertFalse(health.due(state,NOW+timedelta(seconds=299)))
        self.assertTrue(health.due(state,NOW+timedelta(seconds=300)))

    def test_transient_reconnect_has_no_notice(self):
        state,_=self.observe({},'connecting')
        state,recovery=self.observe(state,'connected',30)
        self.assertIsNone(recovery)
        self.assertFalse(health.due(state,NOW+timedelta(days=1)))

    def test_repeated_bad_events_do_not_postpone_alert(self):
        state,_=self.observe({},'disconnected')
        again,_=self.observe(state,'disconnected',80)
        self.assertEqual(state['incidentId'],again['incidentId'])
        self.assertTrue(health.due(again,NOW+timedelta(seconds=90)))

    def test_silence_never_causes_outage(self):
        state,_=self.observe({},'connected')
        self.assertFalse(health.due(state,NOW+timedelta(days=365)))
        self.assertFalse(health.due({},NOW))

    def test_unknown_is_neither_failure_nor_recovery(self):
        state,_=self.observe({},'disconnected'); state['alertQueued']=True; state['alertAttempted']=True
        state,recovery=self.observe(state,'unknown',100)
        self.assertIsNone(recovery)
        self.assertFalse(health.due(state,NOW+timedelta(days=1)))
        state,recovery=self.observe(state,'connected',110)
        self.assertIsNotNone(recovery)

    def test_out_of_order_and_duplicate_ignored(self):
        state,_=self.observe({},'connected',20)
        for status,seconds in (('disconnected',0),('connected',20)):
            again,recovery=self.observe(state,status,seconds)
            self.assertEqual(state,again); self.assertIsNone(recovery)

    def test_unknown_retires_unattempted_queue_and_restarts_debounce(self):
        state,_=self.observe({},'error');state['alertQueued']=True
        first=state['incidentId']
        state,_=self.observe(state,'unknown',100)
        self.assertIsNone(state['incidentId']);self.assertFalse(state['alertQueued'])
        state,_=self.observe(state,'error',101)
        self.assertNotEqual(first,state['incidentId']);self.assertEqual(state['incidentGeneration'],2)
        self.assertFalse(health.due(state,NOW+timedelta(seconds=190)))
        self.assertTrue(health.due(state,NOW+timedelta(seconds=191)))

    def test_equal_timestamp_conflict_is_unknown_until_newer_observation(self):
        for first,last in [('disconnected','connected'),('connected','disconnected')]:
            state,_=self.observe({},first)
            state,recovery=self.observe(state,last)
            self.assertEqual(state['status'],'unknown');self.assertIsNone(recovery)
            self.assertIn('ambiguousTimestamp',state)
            self.assertFalse(health.due(state,NOW+timedelta(days=1)))
            state,_=self.observe(state,'connected',1)
            self.assertEqual(state['status'],'connected');self.assertNotIn('ambiguousTimestamp',state)

    def test_one_alert_and_recovery_per_incident(self):
        state,_=self.observe({},'error'); original=state['incidentId']; state['alertQueued']=True
        self.assertFalse(health.due(state,NOW+timedelta(days=1)))
        state,recovery=self.observe(state,'connected',100)
        self.assertEqual(original,recovery)
        state,recovery=self.observe(state,'connected',101)
        self.assertIsNone(recovery)
        state,_=self.observe(state,'disconnected',102)
        self.assertNotEqual(original,state['incidentId'])

    def test_new_incident_invalidates_old_recovery_marker(self):
        state,_=self.observe({},'error'); state['alertQueued']=True
        first=state['incidentId']
        state,_=self.observe(state,'connected',100)
        self.assertEqual(state['recoveredIncidentId'],first)
        state,_=self.observe(state,'connected',101)
        self.assertEqual(state['recoveredIncidentId'],first)
        state,_=self.observe(state,'error',102)
        self.assertIsNone(state['recoveredIncidentId'])
        self.assertEqual(state['incidentGeneration'],2)
        second=state['incidentId'];state['alertQueued']=True
        state,recovery=self.observe(state,'connected',200)
        self.assertEqual(recovery,second)
        self.assertEqual(state['recoveredIncidentId'],second)
        self.assertNotEqual(first,second)

    def test_bad_times_and_status_rejected(self):
        for status,when in [('open',NOW.isoformat()),('connected','2026-11-11T12:00:00'),('connected',(NOW+timedelta(hours=1)).isoformat())]:
            with self.assertRaises(ValueError):health.observe({},status,when,NOW)

    def test_json_restart_preserves_dedup(self):
        state,_=self.observe({},'error');state['alertQueued']=True
        restored=json.loads(json.dumps(state))
        self.assertFalse(health.due(restored,NOW+timedelta(days=1)))
        self.assertEqual(state['incidentId'],self.observe(restored,'error',100)[0]['incidentId'])

class WorkerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.collect=patch('tenant_whatsapp_native_health.collect').start()
        self.revalidate=patch.object(health,'revalidate',return_value=True).start()
        self.addCleanup(patch.stopall)
    async def test_disabled_does_not_prepare_or_send(self):
        with patch.dict('os.environ',{},clear=True), patch.object(health,'prepare') as prepare:
            bot=AsyncMock(); await health.deliver(bot,Mock())
            prepare.assert_not_called();bot.send_message.assert_not_called()

    async def test_uncertain_delivery_checkpoint_no_retry(self):
        item={'send':True,'tenant_id':TENANT,'recipient_id':42,'kind':'down','tenant_name':'Tenant','channel_name':'Channel','state':{}}
        bot=AsyncMock();bot.send_message.side_effect=TimeoutError()
        with patch.dict('os.environ',{'CONNECT_HEALTH_ALERTS_ENABLED':'true','CONNECT_HEALTH_ALERT_TENANT_IDS':TENANT}), patch.object(health,'prepare'), patch.object(health,'claim',side_effect=[item,None]), patch.object(health,'finish') as finish:
            await health.deliver(bot,Mock())
        self.assertEqual(bot.send_message.await_count,1)
        self.assertEqual(finish.call_args.args[1].status,'unknown')
        self.assertEqual(bot.send_message.call_args.kwargs['chat_id'],42)

    async def test_allowlist_removed_after_claim_before_send(self):
        import os
        item={'send':True,'tenant_id':TENANT,'recipient_id':42}
        called=[False]
        def changing_claim():
            if called[0]:return None
            called[0]=True
            os.environ['CONNECT_HEALTH_ALERT_TENANT_IDS']=''
            return item
        bot=AsyncMock()
        with patch.dict('os.environ',{'CONNECT_HEALTH_ALERTS_ENABLED':'true','CONNECT_HEALTH_ALERT_TENANT_IDS':TENANT}), patch.object(health,'prepare'), patch.object(health,'claim',side_effect=changing_claim), patch.object(health,'finish') as finish:
            await health.deliver(bot,Mock())
        bot.send_message.assert_not_called()
        finish.assert_called_once_with(item,skipped=True)

    async def test_missing_allowlist_blocks_sender(self):
        with patch.dict('os.environ',{'CONNECT_HEALTH_ALERTS_ENABLED':'true','CONNECT_HEALTH_ALERT_TENANT_IDS':''}), patch.object(health,'prepare') as prepare:
            bot=AsyncMock();await health.deliver(bot,Mock())
            prepare.assert_not_called();bot.send_message.assert_not_called()

if __name__=='__main__':unittest.main()


def test_owner_error_digest_baku_boundary_and_fixed_safe_payload():
    from datetime import datetime, timezone
    import tenant_owner_error_digest as digest

    assert digest.window(datetime(2026, 11, 28, 13, 59, tzinfo=timezone.utc)) is None
    day, start, end = digest.window(datetime(2026, 11, 28, 14, 0, tzinfo=timezone.utc))
    assert day == "2026-11-28"
    assert start == datetime(2026, 11, 27, 14, 0, tzinfo=timezone.utc)
    assert end == datetime(2026, 11, 28, 14, 0, tzinfo=timezone.utc)
    assert digest.window(datetime(2026, 11, 28, 19, 59, tzinfo=timezone.utc))[0] == day
    text = digest._text({'day': day, 'items': [('Ошибки синхронизации', '100+')],
                         'recipient_id': 12345678, 'raw_log': 'SECRET_CUSTOMER_DATA'})
    assert '100+' in text and '18:00' in text
    assert 'SECRET_CUSTOMER_DATA' not in text and '12345678' not in text



def test_owner_digest_counts_only_exact_recovered_transient_media_pairs():
    import json
    import os
    from uuid import uuid4
    import psycopg
    from psycopg.rows import dict_row
    import tenant_owner_error_digest as digest
    from datetime import datetime, timezone

    dsn = os.environ.get("TEST_POSTGRES_DSN")
    if not dsn:
        import pytest
        pytest.skip("Disposable PostgreSQL fixture only")
    tenant, other = uuid4(), uuid4()
    ids = [uuid4() for _ in range(10)]
    source = [{"id":"message-a","channel_id":"channel-a","media_kind":"image",
               "body_hash":"synthetic-body","media_version":"synthetic-version"}]
    changed_source = [{**source[0],"media_version":"different-version"}]

    def route(retry=None):
        result={"channel_id":"channel-a","conversation_id":"conversation-a"}
        if retry is not None:
            result["retry_of"]=str(retry)
        return result

    def media(status, *, code="media_processing_failed", failure_code=None, stage="visual_analysis"):
        result={"id":"message-a","kind":"image","status":status,"code":code,"failure_stage":stage}
        if failure_code:
            result["failure_code"]=failure_code
        return result

    with psycopg.connect(dsn,row_factory=dict_row) as conn, conn.cursor() as cur:
        cur.execute("""CREATE TEMP TABLE saas_knowledge_extractions(
          tenant_id UUID,id UUID,status TEXT,route JSONB,source_refs JSONB,media_results JSONB,
          created_at TIMESTAMPTZ,completed_at TIMESTAMPTZ) ON COMMIT DROP""")

        def row(row_id, owner, status, rt, refs, result, *, parent=False, done=True):
            cur.execute("""INSERT INTO saas_knowledge_extractions
              VALUES(%s,%s,%s,%s::jsonb,%s::jsonb,%s::jsonb,
                now()-CASE WHEN %s THEN interval '2 minutes' ELSE interval '1 minute' END,
                CASE WHEN %s THEN now() ELSE NULL END)""",
              (owner,row_id,status,json.dumps(rt),json.dumps(refs),json.dumps(result),parent,done))

        # Two positives: timeout and an explicit 429 limit, each linked to a
        # successful exact retry. Remaining rows cover ACL, changed source,
        # missing retry linkage and cross-tenant exclusions.
        row(ids[0],tenant,'failed',route(),source,[media('error',failure_code='provider_timeout')],parent=True,done=False)
        row(ids[1],tenant,'completed',route(ids[0]),source,[media('processed')])
        row(ids[2],tenant,'completed',route(),source,[media('error',code='source_rate_limited',stage='media_download')],parent=True,done=False)
        row(ids[3],tenant,'completed',route(ids[2]),source,[media('processed')])
        row(ids[4],tenant,'failed',route(),source,[media('error',code='source_access_denied',stage='media_download')],parent=True,done=False)
        row(ids[5],tenant,'completed',route(ids[4]),source,[media('processed')])
        row(ids[6],tenant,'failed',route(),source,[media('error',failure_code='provider_timeout')],parent=True,done=False)
        row(ids[7],tenant,'completed',route(ids[6]),changed_source,[media('processed')])
        row(ids[8],other,'failed',route(),source,[media('error',failure_code='provider_timeout')],parent=True,done=False)
        row(ids[9],tenant,'completed',route(ids[8]),source,[media('processed')])

        items=digest._collect(cur,str(tenant),datetime(2026,1,1,tzinfo=timezone.utc),
                              datetime(2030,1,1,tzinfo=timezone.utc))
        assert ('Сбои медиа, исправленные повтором','1') in items
        assert ('Краткие лимиты медиа, снятые повтором','1') in items
        text=digest._text({'day':'2026-11-28','items':items})
        assert 'message-a' not in text and 'channel-a' not in text
        assert 'synthetic-body' not in text and 'provider_timeout' not in text
        assert '18:00' in text

