import asyncio
import logging
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import tenant_owner_operational_alerts as alerts


class SignalTests(unittest.TestCase):
    def test_quiet_then_two_confirmed_samples_trigger_only_once(self):
        state, item = alerts.transition({}, 2, 0, 1)
        self.assertIsNone(item)
        state, item = alerts.transition(state, 3, 30, 1)
        self.assertIsNone(item)
        state, item = alerts.transition(state, 4, 90, 1, lambda:'incident')
        self.assertEqual(item, dict(incident='incident',recipient_id=1,kind='down',count=4,send=True))
        state, item = alerts.transition(state, 4, 150, 1)
        self.assertIsNone(item)

    def test_recovery_only_after_down_ack_and_same_owner(self):
        for acknowledged, owner in [(False,1),(True,2),(True,1)]:
            with self.subTest(acknowledged=acknowledged, owner=owner):
                first = dict(incident='incident',recipient=1,acknowledged=acknowledged)
                state, item = alerts.transition(first, 0, 0, owner)
                self.assertIsNone(item)
                state, item = alerts.transition(state, 0, 60, owner)
                self.assertNotIn('incident', state)
                if acknowledged and owner == 1:
                    self.assertEqual(item['kind'], 'up')
                    self.assertIn('не подтверждает', alerts._message('send',item))
                else:
                    self.assertIsNone(item)
                state, item = alerts.transition(state, 0, 120, owner)
                self.assertIsNone(item)

    def test_concurrent_or_delayed_sample_does_not_create_false_incident(self):
        s, i = alerts.transition({}, 10, 1, 1)
        for t, n in [(10,10), (5,0), (300,10), (359,0)]:
            s, i = alerts.transition(s, n, t, 1)
            self.assertIsNone(i)

    def test_sync_details_group_by_source_operation_and_safely_render_reason(self):
        kommo = dict(provider='kommo', entity='deal', operation='update',
                     state='unknown', error_code='scalar_outcome_unknown')
        relation = dict(provider='kommo', entity='contact', operation='contact_company',
                        state='conflict', error_code='relation_readback_conflict')
        hidden = dict.fromkeys(kommo, 'private phone and token')
        rows = [kommo, kommo, relation, hidden]
        rendered = alerts._message('sync', dict(kind='down', count=len(rows),
                                                 sync_groups=alerts._sync_groups(rows)))
        self.assertIn('2 × Kommo: сделка, изменение полей, не подтверждено.', rendered)
        self.assertIn('результат отправки не подтверждён', rendered)
        self.assertIn('связь контакта с компанией, конфликт', rendered)
        self.assertIn('причина не уточнена', rendered)
        self.assertNotIn('private phone and token', rendered)
        capped = alerts._message('sync', dict(kind='down', count=21,
                                    sync_groups=alerts._sync_groups([kommo] * 21)))
        self.assertIn('Показана часть записей', capped)
        self.assertIn('20+', capped)


    def test_sync_recovery_explains_zero_residual_and_unknown_without_false_ok(self):
        zero = alerts._message('sync', dict(kind='up', count=0))
        self.assertIn('Активной тревоги нет', zero)
        self.assertIn('За последние 30 минут', zero)
        self.assertIn('Это не подтверждает', zero)
        self.assertIn('Что делать:', zero)
        residual = dict(provider='kommo', entity='deal', operation='update',
                        state='needs_verification', error_code='scalar_previous_outcome_unknown')
        one = alerts._message('sync', dict(kind='up', count=1, sync_groups=alerts._sync_groups([residual])))
        self.assertIn('Отдельные проблемы остаются', one)
        self.assertIn('1 × Kommo: сделка, изменение полей, нужна сверка.', one)
        self.assertIn('Не повторяйте неподтверждённую операцию до сверки.', one)
        self.assertNotIn('не обнаружено', one)
        unknown = alerts._message('sync', dict(kind='up'))
        self.assertNotIn('не обнаружено', unknown)
        self.assertIn('Это не подтверждает', unknown)

    def test_sync_step_uses_same_bounded_sample_and_dedupes_residual_recovery(self):
        from contextlib import nullcontext
        import json
        import sys

        class Cursor:
            state = dict(incident='abc', recipient=39, acknowledged=True)
            calls = 0
            def execute(self, sql, params):
                self.calls += 1
                if sql.startswith('UPDATE'):
                    self.state = json.loads(params[0])
            def fetchone(self):
                return {'value':self.state}

        cur = Cursor()
        now = [dict(provider='kommo', entity='deal', operation='update',
                    state='unknown', error_code='scalar_outcome_unknown')]
        conn = SimpleNamespace(cursor=lambda:nullcontext(cur))
        with patch.dict(sys.modules, {'tenant_connect_health':SimpleNamespace(_owner=lambda *_:39)}), \
                patch.object(alerts, '_db', return_value=nullcontext(conn)), \
                patch.object(alerts, '_sync_sample', side_effect=[now, now, now, None]) as sample:
            self.assertIsNone(alerts._step('tenant', 'sync', 0))
            up = alerts._step('tenant', 'sync', 60)
            self.assertEqual((up['kind'], up['count'], up['recipient_id']), ('up', 1, 39))
            self.assertEqual(up['sync_groups'], alerts._sync_groups(now))
            self.assertIsNone(alerts._step('tenant', 'sync', 120))
            untouched = cur.calls
            self.assertIsNone(alerts._step('tenant', 'sync', 180))
            self.assertEqual(cur.calls, untouched)
            self.assertEqual(sample.call_count, 4)

    def test_count_only_returns_aggregate_from_each_scoped_queue(self):
        class Cursor:
            statements=[]
            results=iter([{'ready':True},{'n':4},{'ready':True},{'n':17}])
            def execute(self, sql, args):
                self.statements.append((sql,args))
            def fetchone(self):
                return next(self.results)
        cur = Cursor()
        self.assertEqual(alerts._count(cur,'tenant','queue'),21)
        select = [stmt for stmt in cur.statements if ' LIMIT ' in stmt[0]]
        self.assertEqual([stmt[1] for stmt in select],[('tenant',21),('tenant',17)])
        self.assertTrue(all('count(*)' in stmt[0] and 'tenant_id=%s::uuid' in stmt[0] for stmt in select))
        for item in (signal for signal in alerts.SIGNS if signal not in {'dialog_list','hot_order_reward'}):
            rendered = alerts._message(item, {'kind':'down','count':21,'recipient_id':123456789})
            self.assertIn('20+',rendered)
            self.assertNotIn('123456789',rendered)


class DeliveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_entrypoint_one_signal_failure_does_not_interrupt_others(self):
        log = logging.getLogger(__name__)
        received=[]
        async def send(**kwargs):
            received.append(kwargs)
            return SimpleNamespace(message_id=123)
        bot = SimpleNamespace(send_message=send)
        def step(tenant,signal,now):
            if signal == 'queue':
                raise RuntimeError('sensitive payload')
            return dict(incident='current',recipient_id=1,kind='down',count=4,send=True)
        # Stub import so test needs neither database nor live integration.
        from unittest.mock import Mock
        import sys
        fake_operator=SimpleNamespace(configured_workspace_id=lambda:'tenant')
        with patch.dict(sys.modules,{'tenant_beinsystems_operator_access':fake_operator}), patch.object(
            alerts,'_step',side_effect=step
        ), patch.object(alerts,'_still_owner',side_effect=[False,True]), patch.object(
            alerts,'_confirm',new_callable=Mock
        ) as confirm, self.assertLogs(log,level='WARNING') as logs:
            await alerts.deliver(bot,log)
        self.assertEqual(len(received),1)
        self.assertIn('ошибки синхронизации',received[0]['text'])
        self.assertNotIn('sensitive payload', ''.join(logs.output))
        confirm.assert_called_once()


class PostgresSamples(unittest.TestCase):
    def test_exact_tenant_only_stale_work_and_recent_uncertainty(self):
        import os
        from uuid import uuid4
        dsn = os.environ.get('TEST_POSTGRES_DSN')
        if not dsn:
            self.skipTest('Disposable Postgres fixture only')
        import psycopg
        from psycopg.rows import dict_row
        tenant, other = uuid4(), uuid4()
        with psycopg.connect(dsn, row_factory=dict_row) as conn, conn.cursor() as cur:
            for table in ('saas_chat_send_receipts','saas_crm_sync_outbox',
                          'saas_crm_scalar_outbox','saas_crm_relation_outbox'):
                cur.execute(f"""CREATE TEMP TABLE {table}(
                    tenant_id UUID, state TEXT, created_at TIMESTAMPTZ DEFAULT now(),
                    provider TEXT, entity_type TEXT, error_code TEXT, source_action TEXT,
                    changed_type TEXT, relation TEXT,
                    updated_at TIMESTAMPTZ DEFAULT now(), next_attempt_at TIMESTAMPTZ DEFAULT now(),
                    lease_until TIMESTAMPTZ DEFAULT now()
                ) ON COMMIT DROP""")
            cur.execute("""INSERT INTO saas_chat_send_receipts(tenant_id,state,updated_at)
                VALUES (%s,'unknown',now()),(%s,'accepted',now()),(%s,'sending',now()),
                       (%s,'unknown',now()-interval '31 minutes'),(%s,'unknown',now())""",
                (tenant,tenant,tenant,tenant,other))
            cur.execute("""INSERT INTO saas_crm_sync_outbox(tenant_id,state,created_at,next_attempt_at)
                VALUES (%s,'pending',now()-interval '25 minutes',now()-interval '10 minutes'),
                       (%s,'pending',now()-interval '25 minutes',now()+interval '10 minutes'),
                       (%s,'unknown',now(),now()),(%s,'pending',now()-interval '25 minutes',now()-interval '10 minutes')""",
                (tenant,tenant,tenant,other))
            cur.execute("""INSERT INTO saas_crm_relation_outbox(tenant_id,state,updated_at,next_attempt_at)
                VALUES (%s,'processing',now()-interval '30 minutes',now()-interval '20 minutes'),
                       (%s,'pending',now()-interval '30 minutes',now()+interval '20 minutes')""",
                (tenant,tenant))
            self.assertEqual(alerts._count(cur,str(tenant),'send'),1)
            self.assertEqual(alerts._count(cur,str(tenant),'queue'),2)
            self.assertEqual(alerts._count(cur,str(tenant),'sync'),1)
            cur.execute("""INSERT INTO saas_crm_scalar_outbox
                (tenant_id,provider,entity_type,state,source_action,error_code,updated_at)
                VALUES (%s,'kommo','deal','unknown','update','scalar_outcome_unknown',now()),
                       (%s,'kommo','deal','unknown','update','secret payload',now()),
                       (%s,'beinsystems','contact','conflict','update','both_sides_changed',now()-interval '31 minutes')""",
                (tenant,other,tenant))
            cur.execute("""INSERT INTO saas_crm_relation_outbox
                (tenant_id,state,changed_type,relation,error_code)
                VALUES (%s,'conflict','contact','contact_company','relation_remote_conflict')""", (tenant,))
            sample = alerts._sync_sample(cur,str(tenant))
            self.assertEqual(len(sample),3)
            self.assertEqual(len(sample),alerts._count(cur,str(tenant),'sync'))
            self.assertIn(dict(provider='kommo', entity='contact', state='conflict',
                               operation='contact_company', error_code='relation_remote_conflict'),sample)
            self.assertNotIn('secret payload',repr(sample))
            cur.execute("""INSERT INTO saas_crm_scalar_outbox (tenant_id,state)
                SELECT %s,'unknown' FROM generate_series(1,30)""", (tenant,))
            self.assertEqual(len(alerts._sync_sample(cur,str(tenant))), alerts.CAP+1)


    def test_order_reward_mismatch_counts_only_proven_in_tenant_invariant_breaks(self):
        import os
        from uuid import uuid4
        dsn = os.environ.get('TEST_POSTGRES_DSN')
        if not dsn:
            self.skipTest('Disposable Postgres fixture only')
        import psycopg
        from psycopg.rows import dict_row
        tenant, other = uuid4(), uuid4()
        missing, valid, submitted, cancelled, zero, foreign, wrong = [uuid4() for _ in range(7)]
        valid_entry, wrong_entry = uuid4(), uuid4()
        with psycopg.connect(dsn, row_factory=dict_row) as conn, conn.cursor() as cur:
            cur.execute("""CREATE TEMP TABLE saas_hot_orders(
                tenant_id UUID, id UUID, status TEXT, reward_minor BIGINT,
                reward_entry_id UUID, claimed_by BIGINT
            ) ON COMMIT DROP""")
            cur.execute("""CREATE TEMP TABLE saas_finance_entries(
                tenant_id UUID, id UUID, hot_order_id UUID, kind TEXT,
                member_id BIGINT, amount_minor BIGINT
            ) ON COMMIT DROP""")
            cur.execute("""INSERT INTO saas_hot_orders VALUES
                (%s,%s,'completed',2500,NULL,22),
                (%s,%s,'completed',2500,%s,22),
                (%s,%s,'submitted',2500,NULL,22),
                (%s,%s,'cancelled',2500,NULL,22),
                (%s,%s,'completed',0,NULL,22),
                (%s,%s,'completed',2500,NULL,22),
                (%s,%s,'completed',2500,%s,22)""",
                (tenant,missing,tenant,valid,valid_entry,tenant,submitted,tenant,cancelled,
                 tenant,zero,other,foreign,tenant,wrong,wrong_entry))
            cur.execute("""INSERT INTO saas_finance_entries VALUES
                (%s,%s,%s,'credit',22,2500),
                (%s,%s,%s,'credit',22,2499)""",
                (tenant,valid_entry,valid,tenant,wrong_entry,wrong))
            self.assertEqual(alerts._count(cur,str(tenant),'hot_order_reward'),2)
            # A second tenant's missing credit, routine non-final/cancelled work,
            # zero reward and a correctly linked credit do not count.
            cur.execute("UPDATE saas_finance_entries SET amount_minor=2500 WHERE id=%s",(wrong_entry,))
            self.assertEqual(alerts._count(cur,str(tenant),'hot_order_reward'),1)
            missing_entry=uuid4()
            cur.execute("INSERT INTO saas_finance_entries VALUES (%s,%s,%s,'credit',22,2500)",
                        (tenant,missing_entry,missing))
            cur.execute("UPDATE saas_hot_orders SET reward_entry_id=%s WHERE tenant_id=%s AND id=%s",
                        (missing_entry,tenant,missing))
            self.assertEqual(alerts._count(cur,str(tenant),'hot_order_reward'),0)

    def test_order_reward_notice_deduplicates_and_recovers_after_confirmed_match(self):
        state, item = alerts.transition({}, 21, 0, 123, lambda:'reward-incident')
        self.assertIsNone(item)
        state, down = alerts.transition(state, 21, 60, 123, lambda:'reward-incident')
        self.assertEqual(down['kind'],'down')
        self.assertIsNone(alerts.transition(state, 21, 120, 123)[1])
        state['acknowledged']=True
        state, item = alerts.transition(state, 0, 180, 123)
        self.assertIsNone(item)
        state, up = alerts.transition(state, 0, 240, 123)
        self.assertEqual(up['kind'],'up')
        self.assertEqual(up['incident'],down['incident'])
        self.assertIsNone(alerts.transition(state, 0, 300, 123)[1])
        message = alerts._message('hot_order_reward',down)
        self.assertIn('завершённым заказам',message)
        self.assertIn('Время Баку:',message)
        self.assertIn('Область: рабочее пространство CRM',message)
        self.assertIn('https://crm.pro.az/app',message)
        self.assertNotIn('20+',message)
        self.assertNotIn('2500',message)
        self.assertNotIn('123',message)


    def test_checkpoint_claim_ack_and_recovery_use_private_storage(self):
        import os
        import sys
        from contextlib import nullcontext
        from uuid import uuid4
        dsn = os.environ.get('TEST_POSTGRES_DSN')
        if not dsn:
            self.skipTest('Disposable Postgres fixture only')
        import psycopg
        from psycopg.rows import dict_row
        from tenant_platform_schema_operations import migrate_operations_schema
        class Capture:
            sql = ()
            def execute(self, sql, *args):
                self.sql += (sql,)
        capture = Capture()
        migrate_operations_schema(capture)
        (ddl,) = [sql for sql in capture.sql
                  if 'CREATE TABLE IF NOT EXISTS saas_owner_operational_alert_checkpoints' in sql]
        tenant = str(uuid4())
        with psycopg.connect(dsn, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute("CREATE TEMP TABLE saas_tenants(id UUID PRIMARY KEY) ON COMMIT DROP")
                cur.execute("INSERT INTO saas_tenants VALUES (%s::uuid)", (tenant,))
                cur.execute(ddl.replace("CREATE TABLE IF NOT EXISTS", "CREATE TEMP TABLE") + " ON COMMIT DROP")
            owner = SimpleNamespace(_owner=lambda cur, tenant: 123)
            with patch.dict(sys.modules,{'tenant_connect_health':owner}), patch.object(
                alerts,'_db',side_effect=lambda: nullcontext(conn)
            ), patch.object(alerts,'_count',side_effect=[4,4,4,0,0,0]):
                self.assertIsNone(alerts._step(tenant,'send',0))
                down = alerts._step(tenant,'send',60)
                self.assertEqual(down['kind'],'down')
                self.assertIsNone(alerts._step(tenant,'send',120))
                alerts._confirm(tenant,'send',down)
                self.assertIsNone(alerts._step(tenant,'send',180))
                up = alerts._step(tenant,'send',240)
                self.assertEqual(up['kind'],'up')
                self.assertEqual(up['incident'],down['incident'])
                self.assertIsNone(alerts._step(tenant,'send',300))



class DialogListSignalTests(unittest.TestCase):
    def test_only_unexpected_server_errors_qualify(self):
        from tenant_linear_policy import TenantLinearError
        for error in (TenantLinearError('denied',403), TenantLinearError('missing',404),
                      TenantLinearError('conflict',409), SimpleNamespace(status=404),
                      TimeoutError('cancelled'), ConnectionResetError('client disconnected')):
            with self.subTest(error=type(error).__name__):
                self.assertFalse(alerts.dialog_list_failure(error))
        self.assertTrue(alerts.dialog_list_failure(RuntimeError('private payload')))
        self.assertTrue(alerts.dialog_list_failure(SimpleNamespace(status=503)))
        from tenant_operator_list_access import ListAccessRevalidationError
        self.assertTrue(alerts.dialog_list_failure(ListAccessRevalidationError()))
        self.assertFalse(alerts.dialog_list_failure(TenantLinearError('ordinary missing',404)))

    def test_two_failed_reads_dedupe_and_two_empty_successes_recover(self):
        state, item = alerts.dialog_list_transition({}, True, 0, 123, lambda:'incident')
        self.assertIsNone(item)
        state, item = alerts.dialog_list_transition(state, True, 60, 123, lambda:'incident')
        self.assertEqual(item['kind'], 'down')
        self.assertEqual(item['recipient_id'], 123)
        self.assertEqual(state['incident'], 'incident')
        state, item = alerts.dialog_list_transition(state, True, 120, 123)
        self.assertIsNone(item)
        state['acknowledged'] = True
        state, item = alerts.dialog_list_transition(state, False, 180, 123)
        self.assertIsNone(item)
        state, item = alerts.dialog_list_transition(state, False, 240, 123)
        self.assertEqual(item['kind'], 'up')
        self.assertEqual(item['incident'], 'incident')
        state, item = alerts.dialog_list_transition(state, False, 300, 123)
        self.assertIsNone(item)

    def test_short_fault_and_long_sampling_gap_do_not_alert(self):
        state, item = alerts.dialog_list_transition({}, True, 0, 123)
        state, item = alerts.dialog_list_transition(state, False, 20, 123)
        self.assertIsNone(item)
        state, item = alerts.dialog_list_transition({}, True, 0, 123)
        state, item = alerts.dialog_list_transition(state, True, 181, 123)
        self.assertIsNone(item)

    def test_unacknowledged_failure_clears_without_recovery_notice(self):
        state, _ = alerts.dialog_list_transition({}, True, 0, 123)
        state, down = alerts.dialog_list_transition(state, True, 60, 123, lambda:'incident')
        state, _ = alerts.dialog_list_transition(state, False, 120, 123)
        state, up = alerts.dialog_list_transition(state, False, 180, 123)
        self.assertIsNone(up)
        self.assertNotIn('incident', state)
        self.assertNotIn('pending', state)

    def test_tenant_mismatch_never_touches_checkpoint(self):
        import sys
        with patch.dict(sys.modules, {
            'tenant_beinsystems_operator_access': SimpleNamespace(configured_workspace_id=lambda:'tenant-a')
        }), patch.object(alerts,'_db') as db:
            alerts.observe_dialog_list('tenant-b', failed=True, now=60)
            db.assert_not_called()

    def test_selector_is_exact_and_read_only(self):
        self.assertTrue(alerts.is_dialog_list_request('dialogs','GET',{}))
        self.assertFalse(alerts.is_dialog_list_request('history','GET',{}))
        self.assertFalse(alerts.is_dialog_list_request('dialogs','POST',{}))
        self.assertFalse(alerts.is_dialog_list_request('dialogs','GET',{'colleague_options':'1'}))

    def test_checkpoint_scopes_every_read_and_write_to_configured_tenant(self):
        from contextlib import nullcontext
        import sys
        statements = []
        class Cursor:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def execute(self, sql, params=()):
                statements.append((sql, params))
            def fetchone(self):
                return {'value': {}}
        class Connection:
            def cursor(self): return Cursor()
        with patch.dict(sys.modules, {
            'tenant_beinsystems_operator_access': SimpleNamespace(configured_workspace_id=lambda:'tenant-a'),
            'tenant_connect_health': SimpleNamespace(_owner=lambda cur, tenant: 123),
        }), patch.object(alerts, '_db', return_value=nullcontext(Connection())):
            alerts.observe_dialog_list('tenant-a', failed=True, now=60)
        scoped = [params for sql, params in statements if 'tenant_id=%s::uuid' in sql]
        self.assertTrue(scoped)
        self.assertTrue(all('tenant-a' in params for params in scoped))

    def test_notice_contains_only_function_scope_time_and_link(self):
        message = alerts._message('dialog_list', {'kind':'down'})
        self.assertIn('Диалоги', message)
        self.assertRegex(message, r'Время Баку: \d{4}-\d{2}-\d{2} \d{2}:\d{2}')
        self.assertIn('https://crm.pro.az/app', message)
        self.assertNotIn('private payload', message)
        self.assertNotIn('123', message)


class DialogListHandlerTests(unittest.IsolatedAsyncioTestCase):
    async def test_authorized_list_recheck_failure_reaches_checkpoint_and_telegram_notice(self):
        import tenant_operator_api as api
        from tenant_operator_list_access import ListAccessRevalidationError
        samples=iter([0,60])
        state={}
        def checkpoint(tenant, failed):
            self.assertEqual(tenant,'tenant-a')
            nonlocal state
            state, _ = alerts.dialog_list_transition(state, failed, next(samples), 123, lambda:'synthetic-incident')
        observer=api.DialogListObserver(capacity=2, record=checkpoint)
        from aiohttp import web
        from aiohttp.test_utils import TestClient, TestServer
        profile={'tenant_id':'tenant-a','telegram_id':123,'role':'operator','active':True}
        class Timing:
            def __init__(self,*args): pass
            async def authenticate(self, member, request): return profile
            async def run(self, func, *args): return func(*args)
            def finish(self): pass
        class Pool:
            async def run(self, func, *args):
                result=func(*args)
                return await result if hasattr(result,'__await__') else result
        app=web.Application()
        app.router.add_get('/api/platform/operator/dialogs',
            api.handler(lambda request: profile,'https://crm.test',__import__('logging').getLogger(__name__),'dialogs'))
        notices=[]
        async def transport_attempt(item, destination, bot, *, text, parts):
            notices.append(text(item))
            return SimpleNamespace(status='delivered',message_id=7)
        with patch.object(api,'ReadTiming',Timing), patch.object(api,'session_io',Pool()), \
             patch.object(api,'listing',side_effect=ListAccessRevalidationError()), \
             patch.object(api,'_dialog_list_observer',observer), \
             patch.object(alerts,'_claim_dialog_list',side_effect=lambda tenant: state.pop('pending',None)), \
             patch.object(alerts,'_still_owner',return_value=True), \
             patch.object(alerts,'_step',return_value=None), patch.object(alerts,'_confirm') as confirm, \
             patch.object(alerts,'attempt',side_effect=transport_attempt):
            async with TestClient(TestServer(app)) as client:
                for _ in range(2):
                    response=await asyncio.wait_for(client.get('/api/platform/operator/dialogs'),timeout=0.5)
                    self.assertEqual(response.status,404)
                await asyncio.wait_for(asyncio.to_thread(observer._queue.join),timeout=1)
                self.assertEqual(state.get('incident'),'synthetic-incident')
                self.assertEqual(state.get('pending',{}).get('kind'),'down')
                import sys
                with patch.dict(sys.modules,{'tenant_beinsystems_operator_access':SimpleNamespace(configured_workspace_id=lambda:'tenant-a')}):
                    await alerts.deliver(SimpleNamespace(),logging.getLogger(__name__))
        self.assertEqual(len(notices),1)
        self.assertIn('список «Диалоги»',notices[0])
        self.assertIn('Время Баку:',notices[0])
        confirm.assert_called_once()

    async def test_blocked_checkpoint_writer_never_blocks_handler_or_grows_queue(self):
        import threading
        import tenant_operator_api as api
        from tenant_operator_list_access import ListAccessRevalidationError
        from aiohttp import web
        from aiohttp.test_utils import TestClient, TestServer
        started, release = threading.Event(), threading.Event()
        def blocked_record(tenant, failed):
            started.set()
            release.wait(2)
        observer=api.DialogListObserver(capacity=1,record=blocked_record)
        profile={'tenant_id':'tenant-a','telegram_id':123,'role':'operator','active':True}
        class Timing:
            def __init__(self,*args): pass
            async def authenticate(self, member, request): return profile
            async def run(self, func, *args): return func(*args)
            def finish(self): pass
        class Pool:
            async def run(self, func, *args):
                result=func(*args)
                return await result if hasattr(result,'__await__') else result
        app=web.Application()
        app.router.add_get('/api/platform/operator/dialogs',
            api.handler(lambda request: profile,'https://crm.test',__import__('logging').getLogger(__name__),'dialogs'))
        try:
            with patch.object(api,'ReadTiming',Timing), patch.object(api,'session_io',Pool()), \
                 patch.object(api,'listing',side_effect=ListAccessRevalidationError()), \
                 patch.object(api,'_dialog_list_observer',observer):
                async with TestClient(TestServer(app)) as client:
                    response=await asyncio.wait_for(client.get('/api/platform/operator/dialogs'),timeout=0.5)
                    self.assertEqual(response.status,404)
                    self.assertTrue(await asyncio.to_thread(started.wait,1))
                    for _ in range(3):
                        response=await asyncio.wait_for(client.get('/api/platform/operator/dialogs'),timeout=0.5)
                        self.assertEqual(response.status,404)
                    self.assertLessEqual(observer._queue.qsize(),1)
        finally:
            release.set()



    async def test_generic_server_error_reaches_checkpoint_and_notice(self):
        import sys
        import tenant_operator_api as api
        from aiohttp import web
        from aiohttp.test_utils import TestClient, TestServer
        samples=iter([0,60])
        state={}
        def checkpoint(tenant, failed):
            self.assertEqual(tenant,'tenant-a')
            nonlocal state
            state, _ = alerts.dialog_list_transition(state,failed,next(samples),123,lambda:'synthetic-incident')
        observer=api.DialogListObserver(capacity=2,record=checkpoint)
        profile={'tenant_id':'tenant-a','telegram_id':123,'role':'operator','active':True}
        class Timing:
            def __init__(self,*args): pass
            async def authenticate(self, member, request): return profile
            async def run(self, func, *args): return func(*args)
            def finish(self): pass
        class Pool:
            async def run(self, func, *args):
                result=func(*args)
                return await result if hasattr(result,'__await__') else result
        app=web.Application()
        app.router.add_get('/api/platform/operator/dialogs',
            api.handler(lambda request: profile,'https://crm.test',logging.getLogger(__name__),'dialogs'))
        notices=[]
        async def transport_attempt(item, destination, bot, *, text, parts):
            notices.append(text(item))
            return SimpleNamespace(status='delivered',message_id=8)
        with patch.object(api,'ReadTiming',Timing), patch.object(api,'session_io',Pool()), \
             patch.object(api,'listing',side_effect=RuntimeError('synthetic server failure')), \
             patch.object(api,'_dialog_list_observer',observer), \
             patch.object(alerts,'_claim_dialog_list',side_effect=lambda tenant:state.pop('pending',None)), \
             patch.object(alerts,'_still_owner',return_value=True), \
             patch.object(alerts,'_step',return_value=None), patch.object(alerts,'_confirm') as confirm, \
             patch.object(alerts,'attempt',side_effect=transport_attempt):
            async with TestClient(TestServer(app)) as client:
                for _ in range(2):
                    response=await asyncio.wait_for(client.get('/api/platform/operator/dialogs'),timeout=0.5)
                    self.assertEqual(response.status,503)
                await asyncio.wait_for(asyncio.to_thread(observer._queue.join),timeout=1)
                self.assertEqual(state.get('incident'),'synthetic-incident')
                self.assertEqual(state.get('pending',{}).get('kind'),'down')
                with patch.dict(sys.modules,{'tenant_beinsystems_operator_access':SimpleNamespace(
                    configured_workspace_id=lambda:'tenant-a')}):
                    await alerts.deliver(SimpleNamespace(),logging.getLogger(__name__))
        self.assertEqual(len(notices),1)
        self.assertIn('список «Диалоги»',notices[0])
        self.assertIn('Время Баку:',notices[0])
        confirm.assert_called_once()



class DialogOperationSignalTests(unittest.TestCase):
    def test_only_confirmed_unexpected_server_errors_qualify(self):
        from tenant_linear_policy import TenantLinearError
        for error in (
            TenantLinearError('denied',403), TenantLinearError('missing',404),
            TenantLinearError('conflict',409), TenantLinearError('invalid',422),
            SimpleNamespace(status=404), ValueError('bad input'),
            TimeoutError('request cancelled'), ConnectionResetError('client disconnected')
        ):
            with self.subTest(error=type(error).__name__):
                self.assertFalse(alerts.dialog_operation_failure(error))
        self.assertTrue(alerts.dialog_operation_failure(RuntimeError('private payload')))
        self.assertTrue(alerts.dialog_operation_failure(SimpleNamespace(status=503)))
        self.assertFalse(alerts.dialog_operation_failure(SimpleNamespace(status=429)))

    def test_deduplication_and_recovery_are_per_operation(self):
        accept, item = alerts.dialog_operation_transition({}, True, 0, 123, 'dialog_accept', lambda:'accept-id')
        self.assertIsNone(item)
        accept, item = alerts.dialog_operation_transition(accept, True, 60, 123, 'dialog_accept', lambda:'accept-id')
        self.assertEqual(item['incident'], 'accept-id')
        self.assertEqual(item['kind'], 'down')
        accept, item = alerts.dialog_operation_transition(accept, True, 120, 123, 'dialog_accept')
        self.assertIsNone(item)

        history, item = alerts.dialog_operation_transition({}, False, 120, 123, 'dialog_history')
        self.assertIsNone(item)
        history, item = alerts.dialog_operation_transition(history, False, 180, 123, 'dialog_history')
        self.assertIsNone(item)
        self.assertIn('incident', accept)
        self.assertIsNone(alerts.dialog_operation_transition({}, True, 0, 123, 'dialog_unknown')[1])

        accept['acknowledged'] = True
        accept, item = alerts.dialog_operation_transition(accept, False, 180, 123, 'dialog_accept')
        self.assertIsNone(item)
        accept, item = alerts.dialog_operation_transition(accept, False, 240, 123, 'dialog_accept')
        self.assertEqual(item['kind'], 'up')
        self.assertEqual(item['incident'], 'accept-id')
        self.assertNotIn('incident', accept)

    def test_operation_notice_has_function_workspace_time_and_approved_link_only(self):
        for signal in alerts.DIALOG_OPERATION_LABELS:
            text = alerts._message(signal, {'kind':'down'})
            self.assertRegex(text, r'Время Баку: \d{4}-\d{2}-\d{2} \d{2}:\d{2}')
            self.assertIn('Область: рабочее пространство CRM', text)
            self.assertIn('https://crm.pro.az/app', text)
            self.assertNotIn('private payload', text)
            self.assertNotIn('123456789', text)

    def test_checkpoint_rejects_other_tenants_and_scopes_sql(self):
        from contextlib import nullcontext
        import sys
        statements = []
        class Cursor:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def execute(self, sql, params=()): statements.append((sql,params))
            def fetchone(self): return {'value': {}}
        class Connection:
            def cursor(self): return Cursor()
        access=SimpleNamespace(configured_workspace_id=lambda:'tenant-a')
        owner=SimpleNamespace(_owner=lambda cur, tenant:123)
        with patch.dict(sys.modules,{
            'tenant_beinsystems_operator_access':access,
            'tenant_connect_health':owner,
        }), patch.object(alerts,'_db',return_value=nullcontext(Connection())) as db:
            alerts.observe_dialog_operation('tenant-b','dialog_history',failed=True,now=0)
            db.assert_not_called()
            alerts.observe_dialog_operation('tenant-a','dialog_history',failed=True,now=0)
        scoped=[params for sql,params in statements if 'tenant_id=%s::uuid' in sql]
        self.assertTrue(scoped)
        self.assertTrue(all('tenant-a' in params for params in scoped))
        self.assertTrue(all('dialog_history' in params for sql,params in statements if 'signal=%s' in sql or 'VALUES(%s::uuid,%s)' in sql))

    def test_schema_migration_allows_only_named_dialog_operations(self):
        from tenant_platform_schema_operations import migrate_operations_schema
        class Capture:
            def __init__(self): self.sql=[]
            def execute(self,sql,*args): self.sql.append(sql)
        capture=Capture()
        migrate_operations_schema(capture)
        checks=[sql for sql in capture.sql if 'saas_owner_operational_alert_checkpoints_signal_check' in sql]
        self.assertTrue(checks)
        joined=' '.join(checks)
        for signal in alerts.DIALOG_OPERATION_LABELS:
            self.assertIn(signal,joined)
        self.assertIn('%dialog_close%',joined)


class DialogOperationHandlerTests(unittest.IsolatedAsyncioTestCase):
    async def test_history_and_accept_failures_reach_notice_through_authorized_handlers(self):
        import sys
        import logging
        import tenant_operator_api as api
        import tenant_chat_history_api as chat_history_api
        from aiohttp import web
        from aiohttp.test_utils import TestClient, TestServer
        profile={'tenant_id':'tenant-a','telegram_id':123,'role':'operator','active':True}
        states={}
        times={'dialog_history':iter([0,60,120,180]),'dialog_accept':iter([0,60])}
        def checkpoint(tenant,signal,failed):
            self.assertEqual(tenant,'tenant-a')
            state,item=alerts.dialog_operation_transition(states.get(signal,{}),failed,
                next(times[signal]),123,signal,lambda:signal+'-incident')
            if item: state['pending']=dict(item)
            states[signal]=state
        observer=api.DialogListObserver(capacity=8,record=checkpoint)
        class Timing:
            def __init__(self,*args): pass
            async def authenticate(self,member,request): return profile
            async def run(self,func,*args): return func(*args)
            def finish(self): pass
        class Pool:
            async def run(self,func,*args):
                result=func(*args)
                return await result if hasattr(result,'__await__') else result
        class HistoryIO:
            async def run(self,func,*args): return func(*args)
        app=web.Application()
        app.router.add_get('/api/platform/operator/history',
            api.handler(lambda request:profile,'https://crm.test',logging.getLogger(__name__),'history'))
        app.router.add_get('/api/platform/crm/chat/history',
            chat_history_api.handler(lambda request:profile,logging.getLogger(__name__)))
        app.router.add_post('/api/platform/operator/dialogs_lifecycle',
            api.handler(lambda request:profile,'https://crm.test',logging.getLogger(__name__),'dialogs_lifecycle'))
        notices=[]
        async def transport_attempt(item,destination,bot,*,text,parts):
            notices.append(text(item))
            return SimpleNamespace(status='delivered',message_id=7)
        def claim(tenant,signal):
            state=states.get(signal,{})
            return state.pop('pending',None)
        with patch.object(api,'ReadTiming',Timing), patch.object(api,'session_io',Pool()), \
             patch.object(api,'history',side_effect=RuntimeError('synthetic history backend failure')), \
             patch.object(chat_history_api,'session_io',Pool()), patch.object(chat_history_api,'dialog_io',HistoryIO()), \
             patch.object(chat_history_api,'page',side_effect=RuntimeError('synthetic paged history failure')), \
             patch.object(api,'dialog_lifecycle',side_effect=RuntimeError('synthetic lifecycle backend failure')), \
             patch.object(api,'_dialog_list_observer',observer), \
             patch.object(alerts,'_claim_dialog_list',return_value=None), \
             patch.object(alerts,'_claim_dialog_operation',side_effect=claim), \
             patch.object(alerts,'_still_owner',return_value=True), \
             patch.object(alerts,'_step',return_value=None), \
             patch.object(alerts,'_confirm') as confirm, \
             patch.object(alerts,'attempt',side_effect=transport_attempt), \
             patch.dict(sys.modules,{'tenant_beinsystems_operator_access':SimpleNamespace(configured_workspace_id=lambda:'tenant-a')}):
            async with TestClient(TestServer(app)) as client:
                for _ in range(2):
                    response=await asyncio.wait_for(client.get(
                        '/api/platform/operator/history?provider=connect&lead_id=7&channel_id=channel-a&conversation_id=conversation-a'),
                        timeout=0.5)
                    self.assertEqual(response.status,503)
                for _ in range(2):
                    response=await asyncio.wait_for(client.get(
                        '/api/platform/crm/chat/history?lead_id=7&expected_tenant_id=tenant-a&expected_user_id=123'),
                        timeout=0.5)
                    self.assertEqual(response.status,503)
                for _ in range(2):
                    response=await asyncio.wait_for(client.post('/api/platform/operator/dialogs_lifecycle',
                        json={'action':'accept','expected_tenant_id':'tenant-a','expected_user_id':'123'},
                        headers={'Origin':'https://crm.test'}),timeout=0.5)
                    self.assertEqual(response.status,503)
                await asyncio.wait_for(asyncio.to_thread(observer._queue.join),timeout=1)
                self.assertEqual(states['dialog_history'].get('incident'),'dialog_history-incident')
                self.assertEqual(states['dialog_accept'].get('incident'),'dialog_accept-incident')
                from tenant_linear_policy import TenantLinearError
                with patch.object(api,'dialog_lifecycle',side_effect=TenantLinearError('Обычный отказ',404)):
                    denied=await client.post('/api/platform/operator/dialogs_lifecycle',
                        json={'action':'close','expected_tenant_id':'tenant-a','expected_user_id':'123'},
                        headers={'Origin':'https://crm.test'})
                    self.assertEqual(denied.status,404)
                await asyncio.wait_for(asyncio.to_thread(observer._queue.join),timeout=1)
                self.assertEqual(observer._queue.qsize(),0)
                await alerts.deliver(SimpleNamespace(),logging.getLogger(__name__))
        self.assertEqual(len(notices),2)
        self.assertTrue(any('чтение истории диалогов' in text for text in notices))
        self.assertTrue(any('принятие диалога' in text for text in notices))
        self.assertTrue(all('conversation-a' not in text for text in notices))
        self.assertTrue(all('channel-a' not in text for text in notices))
        self.assertEqual(confirm.call_count,2)


if __name__ == '__main__':
    unittest.main()
