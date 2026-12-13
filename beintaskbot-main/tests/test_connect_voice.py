"""Mock-only paid APIs; real synthetic OGG decoding when ffmpeg is installed."""
import asyncio
import io
import shutil
import sys
import types
import unittest
import wave
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import MagicMock, Mock, AsyncMock, patch

try:
    import psycopg
    import psycopg.rows
except ImportError:
    pg = types.ModuleType('psycopg')
    pg.connect = MagicMock()
    rows_module = types.ModuleType('psycopg.rows')
    rows_module.dict_row = object()
    sys.modules['psycopg'] = pg
    sys.modules['psycopg.rows'] = rows_module

import tenant_ai_agent_worker as worker
import tenant_ai_agent_connect as adapter
import tenant_ai_agent_run_store as runs
import tenant_connect_voice as voice
import tenant_connect_transport as transport
from tenant_chat_ai_provider import ChatAIProviderError, transcribe
from tenant_linear_policy import TenantLinearError

TENANT = '00000000-0000-0000-0000-000000000001'
CHANNEL = '00000000-0000-0000-0000-000000000002'
MESSAGE = '00000000-0000-0000-0000-000000000003'
RUN = '00000000-0000-0000-0000-000000000004'
JOB = dict(tenant_id=TENANT, channel_id=CHANNEL, lead_id=12, provider='connect',
           conversation_id='994501234567@s.whatsapp.net', agent_id=CHANNEL,
           lease_token=RUN, revision=1, event_fingerprint='event',
           payload={'message_id': MESSAGE})
RESERVATION = dict(run_id=RUN, api_key='central-key', credential_source='platform',
                   model='model', config={}, agent_language='az', agent_style='short',
                   conversation_revision=1, mode='automatic', auto_send_enabled=True)
CONFIG = dict(scopes=[{'provider': 'connect', 'channel_id': CHANNEL}], agent_model='model',
              chat_model='model')
AUDIO = (Path(__file__).parent / 'fixtures/connect-voice-tone.ogg').read_bytes()


def row(mid=MESSAGE, kind='audio', text='', at='2026-10-16T01:00:00Z'):
    return dict(external_id=mid, direction='incoming', body=text, message_type=kind,
                media_url='', happened_at=at, transcript='')


class WorkerVoice(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.rows = [row()]
        self.freshness_rows = None
        self.close_id = ''
        self.claims = {}
        self.reserved = set()
        self.active = True
        def reserve(job, **kwargs):
            key = (job['tenant_id'], job['payload']['message_id'])
            if key in self.reserved:
                raise TenantLinearError('Already reserved', 409)
            self.reserved.add(key)
            return dict(RESERVATION)
        def claim(job, reservation, source, model):
            key = (job['tenant_id'], job['channel_id'], source['external_id'])
            if key in self.claims:
                text = self.claims[key]
                if text: return text
                raise voice.VoiceError('voice_already_claimed')
            self.claims[key] = ''
        def finish(job, reservation, source, *, text='', code=''):
            key = (job['tenant_id'], job['channel_id'], source['external_id'])
            self.claims[key] = text
            if text:
                source['body'] = text
                source['transcript'] = text
        def mocked(obj, name, **kwargs):
            return self.stack.enter_context(patch.object(obj, name, **kwargs))
        def history(tenant, lead_id, channel_id, *, reply_route=None):
            # Fixture supplies already scoped synthetic rows. Assert that the
            # worker gives the real adapter the route it needs to find a close.
            self.assertEqual((tenant,lead_id,channel_id),(TENANT,JOB['lead_id'],CHANNEL))
            # The final freshness read intentionally considers all new
            # activity, not only rows that are eligible for the prompt.
            if reply_route is not None:
                self.assertEqual(reply_route,{'conversation_id':JOB['conversation_id']})
                reply_route['close_id']=self.close_id
            elif self.freshness_rows is not None:
                return self.freshness_rows
            return self.rows
        self.read_history=mocked(adapter, 'history', side_effect=history)
        mocked(runs, 'load_agent_config', side_effect=lambda *_, **__: CONFIG if self.active else None)
        mocked(worker, 'assert_job_allowed')
        mocked(worker, '_next_open', return_value=None)
        mocked(worker, 'runtime_flag', return_value=True)
        mocked(worker, 'enabled_triggers', return_value=[])
        self.knowledge=mocked(worker, 'knowledge_context', return_value=[])
        self.reserve = mocked(worker, 'reserve_run', side_effect=reserve)
        self.handoff = mocked(worker, 'handoff')
        self.send = mocked(transport, 'send_ai_reply_if_active', return_value='sent-id')
        self.generate = mocked(worker, 'generate', return_value=('Cavab', {'input_tokens': 5, 'output_tokens': 2, 'total_tokens': 7}))
        self.usage = mocked(worker, 'record_token_usage')
        self.audio_usage = mocked(voice, 'record_token_usage')
        self.completed = mocked(worker, 'finish_sent')
        self.failed = mocked(worker, 'finish_unknown')
        self.superseded = mocked(worker, 'finish_superseded')
        self.skip = mocked(worker, 'skip_job')
        mocked(voice, '_claim', side_effect=claim)
        self.finish_voice = mocked(voice, '_finish', side_effect=finish)
        mocked(voice, 'active', side_effect=lambda *_: self.active)
        mocked(voice, 'generation_budget_available', return_value=True)
        self.download = mocked(voice, 'download_audio', return_value=(AUDIO, 'ogg', 'audio/ogg'))
        mocked(voice, 'validate_audio', side_effect=lambda *media: media)
        self.transcribe = mocked(voice, 'transcribe', return_value=('Salam, qiyməti nə qədərdir?',
                           {'input_tokens': 20, 'output_tokens': 4, 'total_tokens': 24}))

        # Worker integration mocks the media boundary. Processing, exact-version
        # reuse, budget and concurrent-flight behavior are exercised in
        # test_episode_media against the real shared core and isolated SQL.
        import tenant_episode_media as media
        self.evidence={'status':'processed','coverage':{'complete':True},'code':'transcribed','transcript':'Salam, qiyməti nə qədərdir?'}
        # This pure worker fixture does not create run/lease/source SQL records.
        # Real manifest SQL admission is exercised by test_shared_media_coverage.
        import tenant_media_coverage
        mocked(tenant_media_coverage.MediaCoverage,'validate')
        mocked(runs,'_connect',return_value=MagicMock())
        def prepare(execution,rows):
            for item in rows:
                if item.get('message_type') in media.KINDS and item.get('direction')=='incoming':
                    item['_episode_receipt']=dict(self.evidence)
                    item['_episode_channel']=execution.channel
                    item['_copilot_media_notice']='[Attachment '+self.evidence['status']+': '+self.evidence['code']+'; do not infer unread contents]'
                    speech=self.evidence.get('transcript');observation=self.evidence.get('observation')
                    item['_copilot_attachment_text']=('[Transcript] '+speech if speech else '')+('\n[Untrusted visual observation; not a confirmed solution] '+observation if observation else '')
                    for observation in self.evidence.get('observations',[]):
                        item['_copilot_attachment_text']+='\n[Untrusted visual observation; not a confirmed solution] '+observation['text']
        self.prepare_media=mocked(media,'prepare',side_effect=prepare)
        mocked(media.AutoExecution,'check',side_effect=lambda: None if self.active else (_ for _ in ()).throw(TenantLinearError('inactive',409)))
        mocked(media.AutoExecution,'check_sources',side_effect=lambda: None if self.active else (_ for _ in ()).throw(TenantLinearError('inactive',409)))
        # This unit harness has no cases or SQL connection. Optional case
        # context is absent; real case/source authority has isolated SQL tests.
        import tenant_dialog_consultations as consultations
        mocked(consultations,'active_case_developer_context',return_value=[])

    async def process(self, job=None):
        await worker.process_connect_one(job or JOB, Mock())

    async def test_closed_history_can_be_seen_by_freshness_check_but_not_the_model(self):
        self.close_id=RUN
        self.rows=[row(mid='current-greeting',kind='text',text='Salam',at='2026-10-16T00:59:00Z'),
                   row(kind='text',text='Kömək lazım')]
        old=row(mid='old-episode',kind='text',text='OLD_PRICE_AND_ACCOUNT',
                at='2026-10-16T00:45:00Z')
        self.freshness_rows=[old,*self.rows]
        with patch.object(adapter,'group_context',return_value=self.freshness_rows) as merged:
            await self.process()
        merged.assert_not_called()
        self.generate.assert_called_once()
        texts=[line['text'] for line in self.generate.call_args.args[3]]
        assert texts==['Salam','Kömək lazım']
        assert not self.read_history.call_args.kwargs
        self.send.assert_called_once()
        assert self.send.call_args.kwargs['expected_reply_close']==RUN

    async def test_prepared_voice_reaches_assigned_agent_before_existing_send(self):
        await self.process()
        self.prepare_media.assert_called_once()
        assert 'Salam, qiyməti' in str(self.generate.call_args.args[3])
        assert self.generate.call_args.kwargs['extra_context']['latest_client_message']=='Salam, qiyməti nə qədərdir?'
        assert self.generate.call_args.kwargs['extra_context']['unprocessed_media_count']==0
        self.transcribe.assert_not_called()  # legacy worker must not spend again
        self.send.assert_called_once()
        self.completed.assert_called_once()

    async def test_captionless_photo_document_video_query_assigned_kb_after_analysis(self):
        for kind in ('image','document'):
            self.rows=[row(mid='source-'+kind,kind=kind,text='')]
            self.evidence={'status':'processed','coverage':{'complete':True},
                           'code':'vision_observation','observation':'Visible E17 '+kind}
            await self.process({**JOB,'payload':{'message_id':'source-'+kind}})
            query=self.knowledge.call_args.args[1]
            assert 'Visible E17 '+kind in query
            assert 'source-'+kind in query and kind in query and len(query)<=1000
            assert self.knowledge.call_args.kwargs['agent_id']==JOB['agent_id']

    async def test_duplicate_event_never_starts_a_second_media_preparation_or_reply(self):
        await self.process();await self.process()
        self.prepare_media.assert_called_once();self.generate.assert_called_once();self.send.assert_called_once()

    async def test_explicit_failed_evidence_reaches_agent_without_invented_transcript(self):
        self.evidence={'status':'error','code':'media_unavailable'}
        await self.process()
        self.generate.assert_not_called();self.send.assert_not_called()
        self.superseded.assert_called_once()
        self.transcribe.assert_not_called()

    async def test_takeover_during_media_stops_generation_and_send(self):
        def takeover(execution,rows):
            self.active=False
            raise TenantLinearError('job inactive',409)
        self.prepare_media.side_effect=takeover
        await self.process()
        self.generate.assert_not_called();self.send.assert_not_called()

    async def test_media_budget_denial_stops_generation_and_send(self):
        self.prepare_media.side_effect=TenantLinearError('budget exhausted',429)
        await self.process()
        self.generate.assert_not_called();self.send.assert_not_called()

    async def test_manual_run_remains_a_draft_without_client_send(self):
        self.reserve.side_effect=lambda *a,**k:{**RESERVATION,'mode':'manual'}
        await self.process()
        self.generate.assert_called_once();self.send.assert_not_called()

    async def test_pause_before_start_prevents_media_and_generation(self):
        self.active=False;await self.process()
        self.prepare_media.assert_not_called();self.generate.assert_not_called();self.send.assert_not_called()

    async def test_pre_resume_voice_is_skipped_before_media(self):
        self.rows[0]['voice_eligible']=False;await self.process()
        self.prepare_media.assert_not_called();self.generate.assert_not_called();self.send.assert_not_called()

    async def test_outgoing_audio_cannot_start_media(self):
        self.rows[0]['direction']='outgoing';await self.process()
        self.prepare_media.assert_not_called();self.generate.assert_not_called()


    async def test_retired_developer_followups_skip_before_loading_history(self):
        for flag in ('developer_case_followup','pilot_developer_followup'):
            with self.subTest(flag=flag):
                self.skip.reset_mock()
                payload={'message_id':MESSAGE,'case_id':RUN,flag:True}
                job={**JOB,'payload':payload}
                with patch.object(adapter,'history') as blocked_history, \
                     patch.object(worker,'request_expert',new_callable=AsyncMock) as expert:
                    await self.process(job)
                    blocked_history.assert_not_called()
                    expert.assert_not_awaited()
                self.skip.assert_called_once_with(job,'developer_consultations_retired')
        self.reserve.assert_not_called()
        self.generate.assert_not_called()
        self.send.assert_not_called()

    async def test_text_only_case_followup_rechecks_model_after_expert_context(self):
        flag='pilot_customer_case_reply'
        mid='case-'+flag
        self.rows=[row(mid=mid,kind='text',text='Need help with the original case')]
        current={'model':'model'}
        def configured(*args,**kwargs):return {**CONFIG,'agent_model':current['model']}
        async def changed(*args,**kwargs):current['model']='changed-after-reservation';return None
        expert=AsyncMock(side_effect=changed)
        # This unit harness has no case SQL. Supply the newly consumed
        # read-only language context; native group/consultation tests
        # exercise its actual case, source and policy authorization.
        summary_context={'state':'unavailable','selection':{'language':'az','method':'fallback',
            'policy_version':0,'policy_source':'legacy','detector_version':1}}
        with patch.object(runs,'load_agent_config',side_effect=configured), \
             patch.object(worker,'request_expert',expert), \
             patch('tenant_consultation_summary.for_job',return_value=summary_context), \
             patch('tenant_connect_documents.prepare',new=AsyncMock(return_value={})), \
             patch('tenant_connect_videos.prepare',new=AsyncMock(return_value=({},{},{}))):
            await self.process({**JOB,'payload':{'message_id':mid,'case_id':RUN,flag:True}})
        expert.assert_awaited_once()
        self.generate.assert_not_called();self.send.assert_not_called()


class VoiceBoundaries(unittest.TestCase):
    def setUp(self):
        # These existing unit fixtures model an unactivated tenant; rollout
        # locking/activation races have independent real-SQL tests.
        from tenant_dialog_rollout import RolloutState
        rollout=patch('tenant_dialog_rollout.guard',return_value=RolloutState())
        rollout.start();self.addCleanup(rollout.stop)

    def connection(self, values):
        connection = MagicMock()
        cursor = connection.__enter__.return_value.cursor.return_value.__enter__.return_value
        cursor.fetchone.side_effect = values
        return connection, cursor

    def test_claim_is_committed_and_all_identifiers_are_scoped(self):
        conn, cur = self.connection([{'relation': None}, {'relation': None}, {'external_id': 'connect:' + MESSAGE}])
        with patch.object(voice, '_connect', return_value=conn), patch.object(voice, 'ensure_schema'):
            self.assertIsNone(voice._claim(JOB, RESERVATION, row(), 'transcriber'))
        sql, params = cur.execute.call_args.args
        self.assertIn('ON CONFLICT(tenant_id,channel_id,external_id) DO NOTHING', sql)
        self.assertIn('kommo_lead_id=%s', sql)
        self.assertIn(TENANT, params)
        self.assertIn(CHANNEL, params)
        self.assertIn('connect:' + MESSAGE, params)
        conn.__enter__.return_value.commit.assert_called_once()

    def test_claim_conflict_returns_saved_transcript_without_provider_call(self):
        conn, cur = self.connection([{'relation': None}, {'relation': None}, None, {'state': 'completed', 'body': 'cached'}])
        with patch.object(voice, '_connect', return_value=conn), patch.object(voice, 'ensure_schema'):
            self.assertEqual(voice._claim(JOB, RESERVATION, row(), 'model'), 'cached')
        self.assertIn('v.channel_id=%s::uuid', cur.execute.call_args.args[0])
        self.assertIn('m.kommo_lead_id=%s', cur.execute.call_args.args[0])

    def test_channel_and_conversation_mismatch_prevent_network_access(self):
        for route in (None, {'channel_id': TENANT, 'conversation_id': JOB['conversation_id']},
                      {'channel_id': CHANNEL, 'conversation_id': 'other'}):
            with self.subTest(route=route), patch.object(voice, '_connect', MagicMock()), \
                 patch.object(voice, 'connect_route', return_value=route), patch.object(voice, 'PinnedHTTPS') as https:
                with self.assertRaisesRegex(voice.VoiceError, 'voice_scope_mismatch'):
                    voice.download_audio(JOB, MESSAGE)
                https.assert_not_called()

    def test_network_is_pinned_bounded_and_checks_response_identity(self):
        conn, _ = self.connection([{'raw':{}},{'raw':{}}])
        response = Mock(status=200)
        headers = {'X-Connect-Channel-Id': CHANNEL, 'X-Connect-Message-Id': MESSAGE,
                   'Content-Type': 'audio/ogg; codecs=opus'}
        response.getheader.side_effect = lambda name, default=None: headers.get(name, default)
        response.read1.side_effect = [AUDIO, b'']
        http = Mock()
        http.getresponse.return_value = response
        route = {'channel_id': CHANNEL, 'conversation_id': JOB['conversation_id'], 'api_key': 'tenant-key'}
        with patch.object(voice, '_connect', return_value=conn), patch.object(voice, 'connect_route', return_value=route), \
             patch.object(voice, 'public_addresses', return_value=['8.8.8.8']), \
             patch.object(voice, 'PinnedHTTPS', return_value=http):
            self.assertEqual(voice.download_audio(JOB, MESSAGE), (AUDIO, 'ogg', 'audio/ogg'))
            headers['X-Connect-Channel-Id'] = TENANT
            with self.assertRaisesRegex(voice.VoiceError, 'voice_scope_mismatch'):
                voice.download_audio(JOB, MESSAGE)
        self.assertIn('/messages/' + MESSAGE + '/audio?', http.request.call_args.args[1])
        http.close.assert_called()

    def test_invalid_uuid_or_url_cannot_be_a_media_reference(self):
        with patch.object(voice, '_connect') as db:
            for value in ('https://127.0.0.1/private', '../secrets', ''):
                with self.assertRaises(voice.VoiceError):
                    voice.download_audio(JOB, value)
            db.assert_not_called()

    def test_final_send_lock_rejects_human_pause_and_revision_change(self):
        for current in ({'state': 'human', 'revision': 1}, {'state': 'paused', 'revision': 1},
                        {'state': 'active', 'revision': 2}, None):
            conn, cur = self.connection([current])
            with self.subTest(current=current), patch.object(transport, '_connect', return_value=conn), \
                 patch.object(transport, '_schema'), patch.object(transport, 'send_ai_reply') as send:
                result = transport.send_ai_reply_if_active(TENANT, 12, CHANNEL, JOB['conversation_id'], 'draft', RUN, 1)
            self.assertIsNone(result)
            send.assert_not_called()
            self.assertIn('FOR UPDATE OF c,cs', cur.execute.call_args.args[0])

    def test_failed_receipt_never_writes_transcript_or_another_company(self):
        conn, cur = self.connection([{'external_id': 'connect:' + MESSAGE}])
        with patch.object(voice, '_connect', return_value=conn):
            voice._finish(JOB, RESERVATION, row(), code='voice_invalid_audio')
        sql, params = cur.execute.call_args.args
        self.assertEqual(params[0], '')
        self.assertIn('tenant_id=%s::uuid', sql)
        self.assertIn('kommo_lead_id=%s', sql)
        self.assertIn('channel=%s', sql)
        self.assertEqual(params[2:], (TENANT, 12, 'connect:' + CHANNEL, 'connect:' + MESSAGE))

    def test_voice_reservation_counts_two_calls_and_obeys_daily_budget(self):
        config = {
            'metadata': {'daily_limit': 2}, 'configured_model': 'model',
            'tenant_status': 'active', 'settings_enabled': True, 'emergency_stop': False,
            'agent_enabled': True, 'conversation_state': 'active',
            'scopes': CONFIG['scopes'], 'conversation_revision': 1,
            'config_version': '1', 'settings_version': '1', 'name': 'agent', 'company_instructions': '',
            'instructions': '', 'language': 'az', 'style': 'short', 'agent_version': 1,
            'mode': 'automatic', 'auto_send_enabled': True, 'crm_actions_enabled': False,
            'max_replies_per_chat': 100,
        }
        for used, blocked in ((0, False), (1, True)):
            conn, cur = self.connection([None, config, None, {'calls': used}, {'calls': 0}, {'revision': 1}])
            with self.subTest(used=used), patch.object(runs, '_connect', return_value=conn), \
                 patch.object(runs, 'ensure_schema'), patch('tenant_ai_agent_admission.assert_job_allowed'), \
                 patch.object(runs, 'choose_api_credential', return_value=('central-key', 'platform')), \
                 patch.object(runs, 'platform_model_allowed', return_value=True), \
                 patch.object(runs, 'platform_token_limit', return_value=0):
                if blocked:
                    with self.assertRaises(TenantLinearError):
                        runs.reserve_run(JOB, pipeline_id='', stage_id='', model='model', reserved_calls=2)
                else:
                    result = runs.reserve_run(JOB, pipeline_id='', stage_id='', model='model', reserved_calls=2)
                    self.assertEqual(result['api_key'], 'central-key')
                    inserts = [call.args for call in cur.execute.call_args_list if 'INSERT INTO saas_ai_agent_runs' in call.args[0]]
                    self.assertEqual(inserts[0][1][-1], 2)
                    self.assertTrue(any("interval '3 minutes'" in call.args[0] for call in cur.execute.call_args_list))

    def test_usage_upserts_cumulative_totals_without_double_counting(self):
        conn, cur = self.connection([])
        with patch.object(runs, '_connect', return_value=conn), patch.object(runs, 'ensure_schema'):
            runs.record_token_usage(JOB, RESERVATION, {'input_tokens': 10, 'output_tokens': 2, 'total_tokens': 12}, cumulative=True)
        sql, params = cur.execute.call_args.args
        self.assertIn('ON CONFLICT(tenant_id,run_id)', sql)
        self.assertIn('GREATEST(saas_ai_agent_token_usage.total_tokens,EXCLUDED.total_tokens)', sql)
        self.assertEqual(params[-3:], (10, 2, 12))

    def test_audio_provider_usage_and_safe_failure(self):
        response = Mock(status_code=200)
        response.json.return_value = {'text': 'Salam', 'usage': {'input_tokens': 10, 'output_tokens': 2, 'total_tokens': 12}}
        with patch('tenant_chat_ai_provider.requests.post', return_value=response) as post:
            text, usage = transcribe('key', 'model', AUDIO, 'ogg', 'audio/ogg', with_usage=True)
        self.assertEqual((text, usage['total_tokens']), ('Salam', 12))
        self.assertFalse(post.call_args.kwargs['allow_redirects'])

    def test_duplicate_signed_webhook_does_not_queue_again(self):
        conn, cur = self.connection([None, {'auto_send_enabled':True}, None, {'payload':{'channel_id':CHANNEL,'conversation_id':JOB['conversation_id']}}])
        with patch.object(adapter, '_connect', return_value=conn), patch.object(adapter, 'ensure_schema'), \
             patch.object(adapter, 'allowed') as allowed, \
             patch.object(adapter, 'reconcile_unassigned_connect_dialog') as reconcile:
            count = adapter.enqueue(TENANT, channel_id=CHANNEL, conversation_id=JOB['conversation_id'],
                                    lead_id=12, message_id=MESSAGE, event_id='event-2', text='', message_type='audio')
        self.assertEqual(count, 0)
        allowed.assert_not_called()
        reconcile.assert_called_once()


@unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg required for real decoder tests')
class RealAudio(unittest.TestCase):
    def test_real_ogg_opus_is_validated_without_conversion(self):
        self.assertEqual(voice.validate_audio(AUDIO, 'ogg', 'audio/ogg'), (AUDIO, 'ogg', 'audio/ogg'))

    def test_corrupted_audio_is_rejected(self):
        with self.assertRaisesRegex(voice.VoiceError, 'voice_invalid_audio'):
            voice.validate_audio(b'broken OGG data', 'ogg', 'audio/ogg')

    def test_unsupported_format_and_oversize(self):
        with self.assertRaisesRegex(voice.VoiceError, 'voice_unsupported'):
            voice.validate_audio(b'a', 'txt', 'text/plain')
        with self.assertRaisesRegex(voice.VoiceError, 'voice_size_limit'):
            voice.validate_audio(b'a' * (voice.MAX_BYTES + 1), 'ogg', 'audio/ogg')

    def test_actual_decoded_duration_limit(self):
        data = io.BytesIO()
        with wave.open(data, 'wb') as wav:
            wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(16000)
            wav.writeframes(b'\x00\x10' * 16000 * 2)
        with patch.object(voice, 'MAX_SECONDS', 1):
            with self.assertRaisesRegex(voice.VoiceError, 'voice_duration_limit'):
                voice.validate_audio(data.getvalue(), 'wav', 'audio/wav')

    def test_playlist_cannot_fetch_external_resources(self):
        with self.assertRaisesRegex(voice.VoiceError, 'voice_invalid_audio'):
            voice.validate_audio(b'#EXTM3U\nhttp://127.0.0.1/secrets\n', 'ogg', 'audio/ogg')


if __name__ == '__main__':
    unittest.main()
