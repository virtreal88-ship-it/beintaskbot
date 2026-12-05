"""Disposable PostgreSQL and synthetic local authority records only."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from uuid import uuid4

import pytest

import tenant_zernio_dispatch_authority as auth
import tenant_zernio_outbox as ob
import tenant_zernio_projection as projection
from test_tenant_zernio_outbox import ACCOUNT, CONVERSATION, NATIVE, allow, database, db, enable, staged


@pytest.fixture
def scenario(staged, monkeypatch):
    db, scope = staged
    tenant, source, incarnation = scope
    monkeypatch.setenv('TIKTOK_PILOT_ENABLED', '1')
    monkeypatch.setenv('TIKTOK_STAFF_ENABLED', '1')
    monkeypatch.setenv('TIKTOK_PILOT_TENANT_ID', tenant)
    monkeypatch.setenv('TIKTOK_PILOT_ACCOUNT_ID', source)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    inbound = now - timedelta(minutes=2)
    with db.cursor() as cur:
        projection.migrate(cur)
        enable(cur, scope)
        cur.execute("""INSERT INTO saas_zernio_tiktok_conversations
          VALUES(%s::uuid,%s::uuid,%s,%s,'peer',%s,%s)""", (tenant, source, ACCOUNT, NATIVE, inbound, inbound))
        cur.execute("""INSERT INTO saas_zernio_tiktok_messages
          VALUES(%s::uuid,%s::uuid,%s,%s,'native-inbound','provider-object','incoming',%s,
          'synthetic','peer','human',NULL,NULL,FALSE,'[]'::jsonb,'event',%s)""",
          (tenant, source, ACCOUNT, NATIVE, inbound, inbound))
        lookup = ob.enqueue(cur, *scope, CONVERSATION, uuid4(), 11, 2, authorize=allow, text='synthetic')
        command = ob.Command(tenant, source, incarnation, ACCOUNT, CONVERSATION, NATIVE,
                             lookup['request_id'], 11, 2, None, None)
        route = auth._route(cur, command)
    db.commit()
    body = {'text': 'synthetic'}
    work = auth.Work(route, 'accepted', 11, 2)
    window = auth.ProviderWindow(route, now, 'native-inbound', inbound, ())
    submission = auth.Submission(route, command.request_id, 11, 2,
                                 sha256(json.dumps(body,separators=(',', ':')).encode()).hexdigest())
    return db, command, body, {'work':work, 'window':window, 'submission':submission}


def decide(scenario, *, mutate=None):
    db, command, body, facts = scenario
    if mutate:
        facts = {**facts, **mutate}
    authority = auth.load_authority(read_work=lambda *_: facts['work'], read_window=lambda *_: facts['window'],
                                   read_submission=lambda *_: facts['submission'])
    with db.cursor() as cur:
        return authority(cur, command, body)


def test_real_db_has_no_implied_work_window_or_content_authority(scenario):
    db, command, body, _ = scenario
    with db.cursor() as cur:
        assert auth.load_authority()(cur, command, body) is None
    assert decide(scenario).command == command


@pytest.mark.parametrize('reason', ['disabled_staff', 'other_source', 'wrong_generation', 'transfer',
                                    'closed', 'work_advanced', 'stale_window', 'unexpected_inbound',
                                    'foreign_window', 'unknown_prior', 'changed_text', 'wrong_request'])
def test_missing_or_changed_exact_authority_is_denial(scenario, reason, monkeypatch):
    db, command, body, facts = scenario
    if reason == 'disabled_staff':
        db.execute('UPDATE saas_tenant_members SET active=FALSE WHERE tenant_id=%s::uuid AND telegram_id=11', (command.tenant,))
    elif reason == 'other_source':
        monkeypatch.setenv('TIKTOK_PILOT_ACCOUNT_ID', str(uuid4()))
    elif reason == 'unknown_prior':
        with db.cursor() as cur:
            other = ob.enqueue(cur, command.tenant, command.source, command.incarnation,
                               command.conversation, uuid4(), 11, 2, authorize=allow, text='prior')
            cur.execute("UPDATE saas_zernio_tiktok_outbox SET state='unknown' WHERE request_id=%s::uuid", (other['request_id'],))
        ids = tuple(f'provider-out-{i}' for i in range(9))
        assert decide(scenario, mutate={'window':replace(facts['window'], outgoing_ids=ids)}) is None
        return
    elif reason == 'changed_text':
        body['text'] = 'different'
    work, window, content = (facts[key] for key in ('work','window','submission'))
    overrides = {
        'wrong_generation': {'work':replace(work, route=replace(work.route, incarnation=str(uuid4())))},
        'transfer': {'work':replace(work, operator=22)},
        'closed': {'work':replace(work, state='closed')},
        'work_advanced': {'work':replace(work, revision=3)},
        'stale_window': {'window':replace(window, checked_at=window.checked_at-timedelta(minutes=1))},
        'unexpected_inbound': {'window':replace(window, inbound_id='unverified')},
        'foreign_window': {'window':replace(window, route=replace(window.route, provider_conversation='foreign'))},
        'wrong_request': {'submission':replace(content, request_id=str(uuid4()))},
    }
    assert decide(scenario, mutate=overrides.get(reason)) is None


def test_ai_rechecks_active_mode_schedule_resume_inbound_and_exact_processing_job(scenario):
    db, command, body, facts = scenario
    agent = str(uuid4())
    db.execute("INSERT INTO saas_ai_agent_settings(tenant_id,enabled,emergency_stop) VALUES(%s::uuid,TRUE,FALSE)",
               (command.tenant,))
    db.execute("""INSERT INTO saas_ai_agents(tenant_id,id,name,created_by,enabled,mode,role,scopes)
       VALUES(%s::uuid,%s::uuid,'Synthetic',11,TRUE,'automatic','primary',%s::jsonb)""",
       (command.tenant, agent, json.dumps([{'provider':'tiktok','channel_id':command.source}])))
    db.execute("""INSERT INTO saas_ai_conversation_state(tenant_id,provider,channel_id,conversation_id,
       agent_id,state,last_inbound_message_id,revision) VALUES(%s::uuid,'tiktok',%s,%s,%s::uuid,'paused','native-inbound',1)""",
       (command.tenant,command.source,command.conversation,agent))
    command = replace(command, agent_ref=agent, agent_version=1)
    token = str(uuid4())
    content = replace(facts['submission'], ai_state_revision=1, ai_job_revision=1, ai_job_lease=token)
    scenario = db, command, body, dict(facts, submission=content)
    assert not decide(scenario)
    db.execute("UPDATE saas_ai_conversation_state SET state='active' WHERE tenant_id=%s::uuid", (command.tenant,))
    assert not decide(scenario)
    db.execute("""INSERT INTO saas_tenant_webhook_events(tenant_id,fingerprint,provider,external_id)
       VALUES(%s::uuid,'fp','tiktok','native-inbound')""", (command.tenant,))
    db.execute("""INSERT INTO saas_ai_agent_jobs(tenant_id,agent_id,provider,conversation_id,lead_id,talk_id,
       chat_id,channel_id,event_fingerprint,state,due_at,lease_token,lease_until)
       VALUES(%s::uuid,%s::uuid,'tiktok',%s,0,'test','test',%s,'fp','processing',now(),%s::uuid,now()+interval '60 seconds')""",
       (command.tenant,agent,command.conversation,command.source,token))
    assert decide(scenario).command == command
    assert decide(scenario, mutate={'submission':replace(content,ai_job_lease=str(uuid4()))}) is None
    db.execute("UPDATE saas_ai_agents SET mode='review' WHERE id=%s::uuid", (agent,))
    assert decide(scenario) is None
    db.execute("""UPDATE saas_ai_agents SET mode='automatic',schedule='{"windows":[]}'::jsonb WHERE id=%s::uuid""",(agent,))
    assert decide(scenario) is None


def test_actual_tiktok_source_acl_and_revocation(scenario):
    from tenant_tiktok_source import set_members

    db, command, _, _ = scenario
    db.execute("""UPDATE saas_tenant_members SET role='manager',permissions='["dialogs"]'::jsonb
        WHERE tenant_id=%s::uuid AND telegram_id=11""", (command.tenant,))
    db.execute("""UPDATE saas_tenants SET modules='{"dialogs":true}'::jsonb WHERE id=%s::uuid""", (command.tenant,))
    assert decide(scenario) is None
    with db.cursor() as cur:
        set_members(cur, command.tenant, 11, command.source, [11], 0)
    assert decide(scenario).command == command
    with db.cursor() as cur:
        set_members(cur, command.tenant, 11, command.source, [], 1)
    assert decide(scenario) is None


def test_uploaded_image_must_match_snapshot_bound_to_same_request_and_actor(scenario):
    db, command, _, facts = scenario
    image = b'\x89PNG\r\n\x1a\nsynthetic'
    body = {'image': {'attachment_id':str(uuid4()), 'mime':'image/png', 'size':len(image),
                      'digest':sha256(image).hexdigest()}}
    digest = sha256(json.dumps(body,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    submission = replace(facts['submission'],payload_sha256=digest,image=image)
    scenario = db, command, body, {**facts, 'submission':submission}
    assert decide(scenario).image == image
    assert decide(scenario, mutate={'submission':replace(submission, actor=22)}) is None
    assert decide(scenario, mutate={'submission':replace(submission, image=image[:-1] + b'!')}) is None
