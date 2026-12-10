"""Native signed CASE replies and real worker gates; external boundaries only.

The existing Automatic/Manual pilot send fence intentionally remains intact.
An internal group draft is not evidence that a group message was delivered.
"""
import asyncio
import hashlib
import hmac
import importlib
import json
import logging
import uuid
from unittest.mock import Mock

import pytest

from test_connect_channel_multiprocess import database
from test_tenant_support_inbox import db, A, CA, AGENT, PROFILE
from test_summary_language_integration import language_db, _policy, _case, AZ, RU, SUMMARY

import tenant_ai_agent_actions as actions
import tenant_ai_agent_connect as connect
import tenant_ai_agent_run_store as runs
import tenant_ai_agent_worker as worker
import tenant_ai_pilot as pilot
import tenant_chat_ai_provider as provider
import tenant_connect_transport as transport
import tenant_consultation_group as group_flow
import tenant_internal_consultations as internal


CUSTOMER = '15550007777@s.whatsapp.net'
GROUP = '120363400000999@g.us'
SECRET = 'synthetic-language-worker-signature'
LOGGER = logging.getLogger(__name__)
REPLIES = {
    'group_answer': 'The customer cannot open the sales screen. The developer plans to investigate tomorrow.',
    'customer_question': 'Zəhmət olmasa proqramın versiyasını bildirin.',
    'customer_update': 'Müraciət qəbul edilib. Sabah yoxlanılması planlaşdırılır; zəhmət olmasa proqram versiyasını bildirin.',
}


@pytest.fixture
def group_worker(language_db, monkeypatch):
    f = language_db
    # Bind every database entry point to independent connections in the same
    # disposable native database. Do not replace authority/admission functions.
    for name in (
        'tenant_platform', 'tenant_ai_agents_store', 'tenant_ai_agent_actions',
        'tenant_ai_agent_connect', 'tenant_ai_agent_admission', 'tenant_consultation_group',
        'tenant_internal_consultations', 'tenant_public_case', 'tenant_connect_transport',
        'tenant_connect_voice', 'tenant_connect_images', 'tenant_connect_documents',
        'tenant_connect_videos', 'tenant_dialog_audio_store', 'tenant_knowledge_live_queue',
        'tenant_ai_agent_worker', 'tenant_ai_legacy_permit',
    ):
        module = importlib.import_module(name)
        if hasattr(module, '_connect'):
            monkeypatch.setattr(module, '_connect', f['factory'])
    for name in ('AI_AGENTS_AUTO_SEND_ENABLED', 'AI_AGENTS_PILOT_SCOPE_ENABLED',
                 'AI_AGENTS_CRM_ENABLED', 'AI_NATIVE_CRM_ACTIONS_ENABLED', 'AI_SIMULATION_ENABLED'):
        monkeypatch.setenv(name, 'false')
    monkeypatch.setenv('AI_AGENTS_ENABLED', 'true')
    monkeypatch.setenv('AI_AGENTS_SCOPED_LIVE_ENABLED', 'true')
    monkeypatch.setenv('STAGING_MODE', 'false')
    for name, value in (
        ('AI_AGENTS_PILOT_TENANT_ID', A), ('AI_AGENTS_PILOT_CHANNEL_ID', CA),
        ('AI_AGENTS_PILOT_CONVERSATION_ID', CUSTOMER), ('AI_AGENTS_PILOT_GROUP_CONVERSATION_ID', GROUP),
    ):
        monkeypatch.setenv(name, value)
    # Synthetic deployment configuration, retaining the real exact-target checks.
    for name, value in (
        ('SCOPED_LIVE_TENANT', A), ('SCOPED_LIVE_CHANNEL', CA),
        ('SCOPED_LIVE_CUSTOMER', CUSTOMER), ('SCOPED_LIVE_GROUP', GROUP), ('SCOPED_LIVE_AGENT', AGENT),
    ):
        monkeypatch.setattr(pilot, name, value)
    local = f['db']
    local.execute("UPDATE saas_ai_agent_jobs SET state='skipped' WHERE tenant_id=%s::uuid", (A,))
    local.execute("UPDATE saas_ai_agents SET mode='automatic',language='az',delay_seconds=0 WHERE tenant_id=%s::uuid AND id=%s::uuid", (A, AGENT))
    local.execute('UPDATE saas_ai_agent_settings SET auto_send_enabled=TRUE WHERE tenant_id=%s::uuid', (A,))
    local.execute("UPDATE saas_connect_conversations SET conversation_id=%s WHERE tenant_id=%s::uuid AND lead_id=41", (CUSTOMER, A))
    local.execute("UPDATE saas_ai_conversation_state SET conversation_id=%s WHERE tenant_id=%s::uuid AND conversation_id='client'", (CUSTOMER, A))
    local.execute("INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id,contact_name,conversation_kind) VALUES(%s::uuid,%s::uuid,%s,77,'Synthetic developer group','group')", (A, CA, GROUP))
    local.execute("INSERT INTO saas_ai_group_coordination(tenant_id,group_jid,state,reason) VALUES(%s::uuid,%s,'paused','synthetic-explicit-owner-stop')", (A, GROUP))
    local.execute("INSERT INTO saas_ai_group_staff(tenant_id,channel_id,jid,member_id,verified_by) VALUES(%s::uuid,%s::uuid,'15550001111@s.whatsapp.net',33,11)", (A, CA))
    secret = f['cipher'].encrypt(json.dumps({'api_key': 'synthetic-no-live-connect', 'webhook_secret': SECRET}).encode())
    local.execute("INSERT INTO saas_tenant_integrations(tenant_id,provider,status,secrets) VALUES(%s::uuid,'connect','connected',%s)", (A, secret))
    local.commit()
    _policy(mode='fixed', fixed='en')
    page, ids = _case(f, [AZ], expected='en', legacy_open_case=True)
    f['case_id'] = page['ticket']['id']
    f['source_id'] = ids[-1]
    # Model an already-persisted attestation from the previous application
    # version. The retiring UI helpers are not part of this runtime contract.
    # Compute the fingerprint from the real current server-owned scope; all
    # claim, expiry, authority and send checks below remain actual production SQL.
    with local.cursor() as cur:
        row, fingerprint = pilot._snapshot(cur, A, {
            'tenant_id': A, 'channel_id': CA, 'conversation_id': CUSTOMER})
        assert row['agent_mode'] == 'automatic' and row['exact_agent_scope'] is True
        assert len(fingerprint) == 64
        cur.execute("""INSERT INTO saas_ai_pilot_confirmations
          (tenant_id,channel_id,conversation_id,scope_fingerprint,kwid_confirmed_by,
           kwid_confirmed_at,kwid_expires_at,owner_approved_by,owner_approved_at,owner_expires_at)
          VALUES(%s::uuid,%s::uuid,%s,%s,11,clock_timestamp()-interval '1 minute',
           clock_timestamp()+interval '14 minutes',11,clock_timestamp()-interval '1 minute',
           clock_timestamp()+interval '13 minutes')""", (A, CA, CUSTOMER, fingerprint))
    local.commit()
    assert pilot.scoped_live_enabled() and pilot.manual_live_job({
        'provider': 'connect', 'tenant_id': A, 'channel_id': CA, 'conversation_id': CUSTOMER})
    handoff = {'tenant_id': A, 'provider': 'connect', 'agent_id': AGENT, 'channel_id': CA,
        'conversation_id': CUSTOMER, 'chat_id': CUSTOMER, 'lead_id': 41,
        'event_fingerprint': 'native-language-handoff-' + uuid.uuid4().hex}
    local.execute("INSERT INTO saas_tenant_webhook_events(tenant_id,fingerprint,provider,state) VALUES(%s::uuid,%s,'connect','completed')", (A, handoff['event_fingerprint']))
    local.commit()
    assert actions.handoff(handoff, 'ai_developer_consultation:language-fixture', case_message_ids=ids)
    consultation = internal.create_from_ai(handoff, recipient_id=33, reason='missing verified fix',
        evidence={'query': AZ, 'case_message_ids': ids, 'source_external_id': 'connect:' + ids[-1]})
    assert consultation['created']
    f['consultation_id'] = consultation['id']
    # Establish an actual owner-prepared, dispatched and receipted request.
    # This provides the correlation authority for the later signed group reply.
    initial_send = Mock(return_value={'message_id': 'synthetic-initial-group-message',
        'external_message_id': 'SYNTHETIC_CASE_PROVIDER_RECEIPT'})
    monkeypatch.setattr(transport, 'send_consultation_with_receipt', initial_send)
    request_id = str(uuid.uuid4())
    group_flow.prepare(PROFILE, consultation['id'], {'request_id': request_id, 'channel_id': CA,
        'conversation_id': GROUP, 'summary': SUMMARY['en'], 'confirm_group': True, 'attachment_ids': []})
    assert group_flow.dispatch(PROFILE, consultation['id'], request_id)['state'] == 'sent'
    initial_send.assert_called_once()
    f['initial_send'] = initial_send
    f['customer_send'] = Mock(return_value='synthetic-customer-language-reply')
    f['automatic_group_send'] = Mock(side_effect=AssertionError('Existing Automatic/Manual group fence must remain closed'))
    monkeypatch.setattr(transport, 'send_ai_reply', f['customer_send'])
    monkeypatch.setattr(transport, 'send_group_with_receipt', f['automatic_group_send'])
    f['generate'] = Mock()
    monkeypatch.setattr(worker, 'generate', f['generate'])
    event = {'id': 'native-signed-group-' + uuid.uuid4().hex, 'type': 'message.inbound.received', 'data': {
        'id': 'native-developer-message-' + uuid.uuid4().hex, 'channelId': CA,
        'conversationId': GROUP, 'type': 'text', 'fromMe': False,
        'participantJid': '15550001111@s.whatsapp.net', 'participantName': 'Synthetic employee',
        'text': 'CASE:' + consultation['id'] + ' ' + RU,
        'quotedExternalMessageId': 'SYNTHETIC_CASE_PROVIDER_RECEIPT'}}
    raw = json.dumps(event).encode()
    signature = 'sha256=' + hmac.new(SECRET.encode(), raw, hashlib.sha256).hexdigest()
    assert transport.ingest(raw, signature, event)
    followups = local.execute('SELECT * FROM saas_ai_pilot_followups WHERE tenant_id=%s::uuid', (A,))
    assert len(followups) == 1 and followups[0]['state'] == 'queued'
    assert RU in followups[0]['group_reply']
    f['followup_id'] = str(followups[0]['id'])
    local.commit()
    return f


def test_queued_developer_followup_does_not_generate_or_send_after_retirement(group_worker):
    f = group_worker
    job = runs.claim_next()
    assert job and job['payload']['pilot_developer_followup'] is True
    assert job['_pilot_scope_fenced'] is True
    assert pilot.processing_allowed(job) and connect.allowed(job)
    before = f['db'].execute('SELECT * FROM saas_ai_pilot_followups WHERE tenant_id=%s::uuid AND id=%s::uuid',
        (A, f['followup_id']))
    asyncio.run(worker.process_connect_one(job, LOGGER))
    f['generate'].assert_not_called()
    f['automatic_group_send'].assert_not_called()
    f['customer_send'].assert_not_called()
    rows = f['db'].execute('SELECT state,error_code FROM saas_ai_agent_jobs WHERE tenant_id=%s::uuid AND event_fingerprint=%s',
        (A, job['event_fingerprint']))
    assert rows == [{'state': 'skipped', 'error_code': 'developer_consultations_retired'}]
    assert f['db'].execute('SELECT * FROM saas_ai_pilot_followups WHERE tenant_id=%s::uuid AND id=%s::uuid',
        (A, f['followup_id'])) == before
    assert not f['db'].execute("SELECT entity_id FROM saas_tenant_audit_events WHERE tenant_id=%s::uuid AND action='ai_consultation_summary_proposed'", (A,))
    assert runs.claim_next() is None


@pytest.mark.parametrize('confirmation', ['missing', 'expired'])
def test_actual_group_followup_claim_requires_current_separate_owner_and_kwid_attestations(group_worker, confirmation):
    f = group_worker
    if confirmation == 'missing':
        f['db'].execute('DELETE FROM saas_ai_pilot_confirmations WHERE tenant_id=%s::uuid', (A,))
    else:
        f['db'].execute("""UPDATE saas_ai_pilot_confirmations SET
          kwid_confirmed_at=now()-interval '20 minutes',kwid_expires_at=now()-interval '5 minutes',
          owner_approved_at=now()-interval '20 minutes',owner_expires_at=now()-interval '5 minutes'
          WHERE tenant_id=%s::uuid""", (A,))
    f['db'].commit()
    assert runs.claim_next() is None
    result = f['db'].execute('SELECT state,error_code FROM saas_ai_agent_jobs WHERE tenant_id=%s::uuid AND conversation_id=%s', (A, CUSTOMER))[0]
    assert result == {'state': 'skipped', 'error_code': 'pilot_scope_blocked'}
    f['generate'].assert_not_called()
    f['customer_send'].assert_not_called()
    f['automatic_group_send'].assert_not_called()
