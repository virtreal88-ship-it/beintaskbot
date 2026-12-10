"""Current personal ledger visibility and reads on isolated PostgreSQL/WASM."""
import asyncio
import json
import uuid
from urllib.parse import urlencode
from unittest.mock import Mock

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from test_tenant_support_inbox import database, db, A, B, CA, CB, PROFILE
from test_dialog_consultations import ready, prepared, reply
from test_case_consultations_unified import case_ready
import tenant_dialog_consultations as consultations
import tenant_notification_center as center
from tenant_notification_center_api import handler
from tenant_linear_policy import TenantLinearError


@pytest.fixture
def ledger(db, monkeypatch):
    monkeypatch.setattr(center, '_connect', lambda: db)
    return db


def notice(db, *, tenant=A, actor=11, event='task:assigned', target='/app?view=tasks', read=False):
    key = str(uuid.uuid4())
    db.execute('''INSERT INTO saas_tenant_notifications(id,tenant_id,telegram_id,event_key,title,body,target_url,read_at)
      VALUES(%s::uuid,%s::uuid,%s,%s,'Saved notification','Review this item',%s,CASE WHEN %s THEN now() ELSE NULL END)''',
      (key, tenant, actor, event, target, read))
    db.commit()
    return key


def test_empty_and_two_notifications_use_the_same_ledger(ledger):
    assert center.listing(PROFILE) == {'notifications': [], 'unread_count': 0, 'next_before': None, 'status': 'unread'}
    ids = {notice(ledger), notice(ledger, event='task:synthetic', target='/app?view=tasks')}
    result = center.listing(PROFILE)
    assert result['unread_count'] == 2
    assert {n['id'] for n in result['notifications']} == ids
    key = next(iter(ids))
    assert center.mark_read(PROFILE, key)['unread_count'] == 1
    assert center.mark_read(PROFILE, key)['unread_count'] == 1
    assert len(center.listing(PROFILE)['notifications']) == 1
    assert len(center.listing(PROFILE, 'all')['notifications']) == 2


def test_personal_reads_cannot_cross_actor_or_tenant(ledger):
    ours = notice(ledger)
    other = notice(ledger, tenant=B, actor=22)
    with pytest.raises(TenantLinearError) as denied:
        center.mark_read(PROFILE, other)
    assert denied.value.status == 404
    assert center.listing(PROFILE)['unread_count'] == 1
    assert center.listing({'tenant_id': B, 'telegram_id': 22})['unread_count'] == 1
    center.mark_read(PROFILE, ours)
    assert center.listing({'tenant_id': B, 'telegram_id': 22})['unread_count'] == 1
    ledger.execute('UPDATE saas_tenant_members SET active=FALSE WHERE tenant_id=%s::uuid', (A,)); ledger.commit()
    with pytest.raises(TenantLinearError):
        center.listing(PROFILE)


def test_current_module_access_and_invalid_targets_filter_list_and_count(ledger):
    ledger.execute("UPDATE saas_tenants SET modules='{}'::jsonb WHERE id=%s::uuid", (A,))
    ledger.execute('''INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
      VALUES(%s::uuid,33,'operator','Employee','["dialogs"]'::jsonb)''', (A,)); ledger.commit()
    notice(ledger, actor=33)
    notice(ledger, actor=33, event='personal:saved', target='')
    notice(ledger, actor=33, event='personal:remote', target='https://outside.invalid/app?view=dialogs')
    notice(ledger, actor=33, event='personal:missing', target='/app?view=dialogs&lead_id=999&channel_id='+CA+'&conversation_id=missing')
    result = center.listing({'tenant_id': A, 'telegram_id': 33})
    assert result['unread_count'] == 1
    assert [n['event_key'] for n in result['notifications']] == ['personal:saved']


@pytest.mark.parametrize('tenant_modules', [
    {'tasks': True, 'linear': False},
    {'tasks': False, 'linear': True},
])
def test_active_owner_can_see_risk_alert_for_either_source_configuration(ledger, tenant_modules):
    """Owners retain the notification target even when only one source module is configured."""
    ledger.execute('UPDATE saas_tenants SET modules=%s::jsonb WHERE id=%s::uuid',
                   (json.dumps(tenant_modules), A))
    alert_id=str(uuid.uuid4())
    target='/app?view=linear&risk_alert_id='+alert_id
    notification_id=notice(ledger,event='proactive_risk:'+alert_id,target=target)
    result=center.listing(PROFILE)
    assert result['unread_count']==1
    assert len(result['notifications'])==1
    assert result['notifications'][0]['id']==notification_id
    assert result['notifications'][0]['target_url']==target
    assert center.mark_read(PROFILE,notification_id)['unread_count']==0


def test_dialog_targets_match_the_exact_decoded_conversation_for_list_count_and_read(ledger):
    conversation = '120363411822115409@g.us'
    ledger.execute('''INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id)
      VALUES(%s::uuid,%s::uuid,%s,99)''', (A, CA, conversation))
    ledger.commit()
    route = {'view': 'dialogs', 'open_dialog': '1', 'provider': 'connect',
             'lead_id': 99, 'channel_id': CA, 'conversation_id': conversation}
    encoded = notice(ledger, event='dialog:encoded', target='/app?' + urlencode(route))
    plain = notice(ledger, event='dialog:plain', target='/app?view=dialogs&lead_id=99&channel_id='+CA+'&conversation_id='+conversation)
    rejected = [
        notice(ledger, event='dialog:wrong', target='/app?' + urlencode({**route, 'conversation_id': 'another@g.us'})),
        notice(ledger, event='dialog:channel', target='/app?' + urlencode({**route, 'channel_id': CB})),
        notice(ledger, event='dialog:double', target='/app?' + urlencode({**route, 'conversation_id': conversation.replace('@', '%40')})),
        notice(ledger, event='dialog:invalid-utf8', target='/app?view=dialogs&lead_id=99&channel_id='+CA+'&conversation_id=%FF'),
        notice(ledger, event='dialog:invalid-escape', target='/app?view=dialogs&lead_id=99&channel_id='+CA+'&conversation_id=%GG'),
    ]
    result = center.listing(PROFILE)
    assert result['unread_count'] == 2
    assert {row['id'] for row in result['notifications']} == {encoded, plain}
    for key in rejected:
        with pytest.raises(TenantLinearError) as denied:
            center.mark_read(PROFILE, key)
        assert denied.value.status == 404
    assert center.mark_read(PROFILE, encoded)['unread_count'] == 1


def test_dialog_query_encoding_preserves_literal_plus_spaces_and_unicode(ledger):
    conversation = 'Тест +@g.us'
    ledger.execute('''INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id)
      VALUES(%s::uuid,%s::uuid,%s,99)''', (A, CA, conversation))
    ledger.commit()
    route = {'view': 'dialogs', 'lead_id': 99, 'channel_id': CA, 'conversation_id': conversation}
    selected = notice(ledger, event='dialog:unicode', target='/app?' + urlencode(route))
    notice(ledger, event='dialog:raw-plus', target='/app?view=dialogs&lead_id=99&channel_id='+CA+'&conversation_id=Тест++@g.us')
    result = center.listing(PROFILE)
    assert result['unread_count'] == 1 and [row['id'] for row in result['notifications']] == [selected]


def test_pagination_keeps_all_notifications_reachable_without_duplicate_rows(ledger):
    keys = {notice(ledger) for _ in range(23)}
    page = center.listing(PROFILE, limit=5)
    found = []
    while True:
        assert page['unread_count'] == 23
        assert len(page['notifications']) <= 5
        found.extend(n['id'] for n in page['notifications'])
        if not page['next_before']:
            break
        page = center.listing(PROFILE, limit=5, before=page['next_before'])
    assert len(found) == 23 and set(found) == keys
    with pytest.raises(TenantLinearError):
        center.listing(PROFILE, before='invalid cursor')
    cursor = center.listing(PROFILE, limit=5)['next_before']
    with pytest.raises(TenantLinearError):
        center.listing(PROFILE, status='all', before=cursor)


def test_retired_developer_consultation_rows_are_hidden_without_deleting_history(ledger):
    task = notice(ledger)
    retired = [notice(ledger, event=prefix+':synthetic') for prefix in
               ('dialog_consultation', 'ai_consultation', 'internal_consultation')]
    for status in ('unread','all'):
        result = center.listing(PROFILE, status)
        assert result['unread_count'] == 1
        assert [item['id'] for item in result['notifications']] == [task]
    for item_id in retired:
        with pytest.raises(TenantLinearError) as denied:
            center.mark_read(PROFILE, item_id)
        assert denied.value.status == 404
    assert ledger.execute('SELECT count(*) AS n FROM saas_tenant_notifications')[0]['n'] == 4


def test_unavailable_consultation_source_is_not_counted_or_exposed(ready, monkeypatch):
    local, data, _ = ready
    monkeypatch.setattr(center, '_connect', lambda: local)
    result, _ = prepared(ready)
    consultations.dispatch(PROFILE, result['id'], data['request_id'])
    reply(local, result)
    local.execute('UPDATE saas_connect_channels SET active=FALSE WHERE tenant_id=%s::uuid', (A,)); local.commit()
    assert center.listing(PROFILE)['unread_count'] == 0
    assert center.listing(PROFILE, 'all')['notifications'] == []
    assert local.execute('SELECT count(*) AS n FROM saas_tenant_notifications')[0]['n'] == 1


def test_http_boundary_binds_identity_and_only_explicit_read_is_a_write(monkeypatch):
    listing = Mock(return_value={'notifications': [], 'unread_count': 0, 'next_before': None})
    reading = Mock(return_value={'id': str(uuid.uuid4()), 'read_at': 'now', 'unread_count': 0})
    monkeypatch.setattr(center, 'listing', listing); monkeypatch.setattr(center, 'mark_read', reading)
    async def scenario():
        app = web.Application()
        app.router.add_get('/notifications', handler(lambda req: PROFILE, 'https://crm.test', Mock()))
        app.router.add_post('/notifications/{notification_id}/read', handler(lambda req: PROFILE, 'https://crm.test', Mock(), 'read'))
        async with TestClient(TestServer(app)) as client:
            response = await client.get('/notifications?status=all&limit=5')
            assert response.status == 200 and response.headers['Cache-Control'] == 'no-store'
            assert not reading.called
            response = await client.get('/notifications', headers={'X-Tenant-Id': B, 'X-User-Id': '11'})
            assert response.status == 409
            key = str(uuid.uuid4())
            response = await client.post('/notifications/'+key+'/read', json={'expected_tenant_id': A, 'expected_user_id': 11}, headers={'Origin': 'https://crm.test'})
            assert response.status == 200 and reading.call_args.args == (PROFILE, key)
            response = await client.post('/notifications/'+key+'/read', json={'expected_tenant_id': A, 'expected_user_id': 11, 'action': 'handled'}, headers={'Origin': 'https://crm.test'})
            assert response.status == 400
            response = await client.post('/notifications/'+key+'/read', json={'expected_tenant_id': A, 'expected_user_id': 11}, headers={'Origin': 'https://wrong.invalid'})
            assert response.status == 403
    asyncio.run(scenario())


def test_retired_case_reply_preserves_original_history(case_ready, monkeypatch):
    local, data, _ = case_ready
    monkeypatch.setattr(center, '_connect', lambda: local)
    request = consultations.prepare(PROFILE, data, 'https://crm.test')
    consultations.dispatch(PROFILE, request['id'], data['request_id'])
    original = 'CASE:' + request['id'] + ' Replace the printer cable.'
    rid = reply(local, request, text=original)
    assert center.listing(PROFILE, 'all')['notifications'] == []
    assert center.listing(PROFILE)['unread_count'] == 0
    assert local.execute('SELECT body FROM saas_dialog_consultation_replies WHERE id=%s::uuid', (rid,))[0]['body'] == original


# The production approval event key omits actor_id. Require one exact source.
def approval_source(db, request_id, *, tenant=A, creator=11,
                    event='task_approval_requested', step='done', expanded=True):
    db.execute("""INSERT INTO saas_task_commands(tenant_id,actor_id,request_id,fingerprint,state)
      VALUES(%s::uuid,%s,%s::uuid,'synthetic',%s::jsonb)""",
      (tenant,creator,request_id,json.dumps({'step':step})))
    db.execute("""INSERT INTO saas_approval_notification_events(tenant_id,actor_id,request_id,event,expanded)
      VALUES(%s::uuid,%s,%s::uuid,%s,%s)""",(tenant,creator,request_id,event,expanded))
    db.commit()


@pytest.mark.parametrize('event', ['task_approval_requested','task_completion_requested'])
@pytest.mark.parametrize('step', ['done','rejected'])
def test_terminal_approval_leaves_unread_but_preserves_history_and_read_state(ledger,event,step):
    request=str(uuid.uuid4())
    approval_source(ledger,request,event=event,step=step)
    old=notice(ledger,event=request+':'+event)
    active=notice(ledger,event='task:still-important')
    result=center.listing(PROFILE)
    assert result['unread_count']==1
    assert [row['id'] for row in result['notifications']]==[active]
    history=center.listing(PROFILE,'all')
    assert history['unread_count']==1
    assert {row['id'] for row in history['notifications']}=={old,active}
    assert all(row['read_at'] is None for row in history['notifications'])
    assert center.mark_read(PROFILE,active)['unread_count']==0
    assert center.listing(PROFILE)['notifications']==[]
    assert next(row for row in center.listing(PROFILE,'all')['notifications'] if row['id']==old)['read_at'] is None
    # An explicit historical read remains supported and cannot revive a badge.
    assert center.mark_read(PROFILE,old)['unread_count']==0


@pytest.mark.parametrize('step', ['waiting_approval','approval_accepted','task_creating','task_completing','unknown','cancelled',None])
def test_unproven_or_inflight_approval_stays_unread(ledger,step):
    request=str(uuid.uuid4())
    approval_source(ledger,request,step=step)
    key=notice(ledger,event=request+':task_approval_requested')
    result=center.listing(PROFILE)
    assert result['unread_count']==1
    assert [row['id'] for row in result['notifications']]==[key]


def test_missing_ambiguous_wrong_tenant_or_unexpanded_approval_source_does_not_hide(ledger):
    visible=[]
    # Missing command/event, different tenant and an unexpanded event cannot
    # prove ownership of a persisted notification in this tenant.
    for scenario in ('missing','other_tenant','unexpanded','ambiguous','wrong_event'):
        request=str(uuid.uuid4())
        if scenario=='other_tenant':approval_source(ledger,request,tenant=B,creator=22)
        if scenario=='unexpanded':approval_source(ledger,request,expanded=False)
        if scenario=='ambiguous':
            approval_source(ledger,request)
            approval_source(ledger,request,creator=99)
        if scenario=='wrong_event':approval_source(ledger,request,event='task_completion_requested')
        visible.append(notice(ledger,event=request+':task_approval_requested'))
    result=center.listing(PROFILE)
    assert result['unread_count']==len(visible)
    assert {row['id'] for row in result['notifications']}==set(visible)


def test_terminal_proof_cannot_hide_other_notice_types_or_similar_keys(ledger):
    request=str(uuid.uuid4());approval_source(ledger,request)
    visible=[notice(ledger,event=value) for value in (
        'ai_handoff:'+request,request+':task_approval_decided',
        request+':task_approval_requested:extra','prefix:'+request+':task_approval_requested')]
    result=center.listing(PROFILE)
    assert result['unread_count']==len(visible)
    assert {row['id'] for row in result['notifications']}==set(visible)


def test_approval_filter_tracks_current_state_without_modifying_history(ledger):
    request=str(uuid.uuid4());approval_source(ledger,request,step='waiting_approval')
    key=notice(ledger,event=request+':task_approval_requested')
    assert center.listing(PROFILE)['unread_count']==1
    ledger.execute("UPDATE saas_task_commands SET state=jsonb_build_object('step','done') WHERE tenant_id=%s::uuid AND request_id=%s::uuid",(A,request))
    ledger.commit()
    assert center.listing(PROFILE)['unread_count']==0
    assert center.listing(PROFILE,'all')['notifications'][0]['id']==key


@pytest.mark.parametrize('table', ['saas_approval_notification_events','saas_task_commands'])
def test_unavailable_approval_storage_keeps_saved_notifications_visible(ledger,table):
    request=str(uuid.uuid4());approval_source(ledger,request)
    key=notice(ledger,event=request+':task_approval_requested')
    # Names are fixed test parameters; restore before the next shared fixture.
    ledger.execute('ALTER TABLE '+table+' RENAME TO isolated_approval_unavailable')
    ledger.commit()
    try:
        result=center.listing(PROFILE)
        assert result['unread_count']==1
        assert [row['id'] for row in result['notifications']]==[key]
        assert center.mark_read(PROFILE,key)['unread_count']==0
    finally:
        ledger.execute('ALTER TABLE isolated_approval_unavailable RENAME TO '+table)
        ledger.commit()


def test_lifecycle_hides_consultation_bell_content_without_owner_exception(ready,monkeypatch):
    import tenant_dialog_lifecycle as lifecycle
    import tenant_platform
    local,data,_=ready
    result,_=prepared(ready)
    consultations.dispatch(PROFILE,result['id'],data['request_id'])
    reply(local,result)
    notice(local,event='dialog:exact',target='/app?'+urlencode({'view':'dialogs','lead_id':'41','channel_id':CA,'conversation_id':'client'}))
    assert center.listing(PROFILE)['unread_count']==1
    with local.cursor() as cur:
        lifecycle.migrate(cur)
        from tenant_dialog_rollout import transition
        transition(cur,A,mode='active',admission_enabled=True,expected_generation=0)
    local.execute("INSERT INTO saas_dialog_employee_presence(tenant_id,employee_id,status,updated_by) VALUES(%s::uuid,33,'online',33)",(A,))
    local.commit()
    monkeypatch.setattr(tenant_platform,'_connect',lambda:local)
    lifecycle.mutate({'tenant_id':A,'telegram_id':33},dict(provider='connect',channel_id=CA,
      conversation_id='client',lead_id=41,action='accept',expected_revision=0,request_id=str(uuid.uuid4())))
    assert center.listing(PROFILE)['notifications']==[]
    assert center.listing(PROFILE)['unread_count']==0

def test_linear_done_bell_personal_with_exact_current_scope(ledger, monkeypatch):
    from tenant_linear_observer_schema import ensure_observer_schema
    import tenant_linear_observer_schema as schema
    import tenant_linear_notice_outbox as outbox

    monkeypatch.setattr(schema, '_ready', False)
    monkeypatch.setattr(schema, '_ensure_schema', lambda _conn: None)
    monkeypatch.setattr(outbox, '_connect', lambda: ledger)
    ensure_observer_schema(ledger)
    event_id, issue_id, status_id = (str(uuid.uuid4()) for _ in range(3))
    settings = {'team_id': CA, 'done_state_ids': [status_id],
                'workflow': {'enabled': True, 'sync_enabled': True, 'notification_state_ids': [status_id]},
                'members': {'33': {'account': 'mine'}, '34': {'account': 'other'}, '35': {'account': 'mine'}}}
    version = '2026-12-10T18:00:00Z'
    snapshot = {'team': {'id': CA}, 'state': {'id': status_id}, 'description': 'Account: mine',
                'title': 'Sensitive test content'}
    ledger.execute("""UPDATE saas_tenants SET modules='{"linear":true}'::jsonb WHERE id=%s::uuid""", (A,))
    for actor in (33, 34, 35):
        ledger.execute('''INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
          VALUES(%s::uuid,%s,'operator','Synthetic employee','["linear"]'::jsonb)''', (A, actor))
    prefs = {str(actor): {'notifications': {'linear_done': {'internal': True}}} for actor in (11, 33, 34)}
    ledger.execute('''INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value,updated_by)
      VALUES(%s::uuid,'members',%s::jsonb,11)
      ON CONFLICT(tenant_id,policy_key) DO UPDATE SET value=excluded.value''', (A, json.dumps(prefs)))
    ledger.execute('''INSERT INTO saas_tenant_integrations(tenant_id, provider, status, metadata)
      VALUES(%s::uuid,'linear','connected',%s::jsonb)''', (A, json.dumps({'settings': settings})))
    ledger.execute('''INSERT INTO saas_linear_snapshots(tenant_id,issue_id,source_version,state_id,snapshot,source_scope)
      SELECT tenant_id,%s::uuid,%s::timestamptz,%s,%s::jsonb,
        floor(extract(epoch from updated_at)*1000000)::bigint::text||':'||%s
      FROM saas_tenant_integrations WHERE tenant_id=%s::uuid AND provider='linear' ''',
      (issue_id, version, status_id, json.dumps(snapshot), CA, A))
    ledger.execute('''INSERT INTO saas_linear_notice_events(tenant_id,id,issue_id,source_version,event)
      VALUES(%s::uuid,%s::uuid,%s::uuid,%s::timestamptz,'linear_done') ''', (A,event_id,issue_id,version))
    ledger.commit()

    assert outbox.expand_events() == 1
    assert outbox.expand_events() == 0
    staff = {'tenant_id': A, 'telegram_id': 33}
    own = center.listing(staff)
    assert own['unread_count'] == 1
    item = own['notifications'][0]
    assert item['target_url'] == '/app?view=linear'
    assert 'Sensitive test content' not in str(item)
    assert center.listing(PROFILE)['unread_count'] == 1
    assert center.listing({'tenant_id': A, 'telegram_id': 34})['unread_count'] == 0
    assert center.listing({'tenant_id': A, 'telegram_id': 35})['unread_count'] == 0
    assert center.listing({'tenant_id': B, 'telegram_id': 22})['unread_count'] == 0
    assert center.mark_read(staff,item['id'])['unread_count'] == 0
    assert center.listing(PROFILE)['unread_count'] == 1
    ledger.execute('UPDATE saas_linear_notice_events SET expanded=FALSE,recipient_cursor=0 WHERE tenant_id=%s::uuid', (A,))
    ledger.commit()
    assert outbox.expand_events() == 1
    assert [row['id'] for row in center.listing(staff, 'all')['notifications']] == [item['id']]
    assert center.listing(staff)['unread_count'] == 0

    ledger.execute("""UPDATE saas_tenant_integrations SET updated_at=updated_at+interval '1 second'
      WHERE tenant_id=%s::uuid AND provider='linear'""", (A,))
    ledger.commit()
    assert not center.listing(staff, 'all')['notifications']
    assert center.listing(PROFILE)['unread_count'] == 0
    with pytest.raises(TenantLinearError) as denied:
        center.mark_read(staff, item['id'])
    assert denied.value.status == 404
