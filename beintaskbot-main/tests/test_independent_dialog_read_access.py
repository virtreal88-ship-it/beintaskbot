"""Exact read proof shares normal authorization without projecting a chat."""
import asyncio
import uuid
from unittest.mock import AsyncMock

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

import tenant_dialog_read_access as access
import tenant_operator_dialogs as dialogs
import tenant_platform_core as platform
from tenant_linear_policy import TenantLinearError
from test_dialog_contact_display_name_pglite import EMPLOYEE, JID, scoped
from test_dialog_lifecycle_pglite import episodes
from test_tenant_support_inbox import A, B, CA, CB, database, db

ORIGIN = 'https://crm.example.test'
ROUTE = dict(provider='connect', channel_id=CA, conversation_id=JID, lead_id=251)
PROFILE = dict(EMPLOYEE, active=True)


def enable(monkeypatch):
    monkeypatch.setenv('DIALOG_READ_ACCESS_TENANTS', A)
    monkeypatch.setenv('DIALOG_READ_ACCESS_PROVIDERS', 'connect,tiktok')


def test_current_employee_authorization_matches_history_but_does_not_project_it(scoped, monkeypatch):
    enable(monkeypatch)
    monkeypatch.setattr(platform, '_connect', lambda: scoped)
    scope = access.connect_confirmation(PROFILE, ROUTE)
    assert len(scope) == 64
    result = dialogs.history(PROFILE, 'connect', 251, CA, JID)
    assert result['independent_read_scope'] == scope
    monkeypatch.setattr(dialogs, 'history', lambda *a, **k: pytest.fail('proof must not call history'))
    for other in (dict(ROUTE, lead_id=252), dict(ROUTE, channel_id=CB, lead_id=252)):
        with pytest.raises(TenantLinearError) as denied:
            access.connect_confirmation(PROFILE, other)
        assert denied.value.status in (403, 404)
    scoped.execute("DELETE FROM saas_dialog_source_members WHERE tenant_id=%s::uuid AND employee_id=33", (A,))
    scoped.commit()
    with pytest.raises(TenantLinearError) as revoked:
        access.connect_confirmation(PROFILE, ROUTE)
    assert revoked.value.status in (403, 404)


def test_group_history_scope_tracks_authorized_sources(scoped, monkeypatch):
    """A group preview from two numbers cannot survive revoking either number."""
    enable(monkeypatch)
    monkeypatch.setenv('DIALOG_READ_ACCESS_GROUP_TENANTS', A)
    monkeypatch.setattr(platform, '_connect', lambda: scoped)
    group = '1234567890-123456@g.us'
    route = dict(ROUTE, conversation_id=group)
    for channel, lead in ((CA, 251), (CB, 252)):
        scoped.execute("UPDATE saas_connect_conversations SET conversation_id=%s, conversation_kind='group' WHERE tenant_id=%s::uuid AND connect_channel_id=%s::uuid AND lead_id=%s", (group, A, channel, lead))
        scoped.execute("INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,body) VALUES(%s::uuid,%s::uuid,%s,%s,%s,'incoming',%s)", (str(uuid.uuid4()), A, lead, 'test-'+str(lead), 'connect:'+channel, 'source-'+str(lead)))
    scoped.execute("UPDATE saas_connect_conversations SET conversation_id=%s, conversation_kind='group' WHERE tenant_id=%s::uuid AND connect_channel_id=%s::uuid AND lead_id=253", (group, B, CB))
    scoped.execute("INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,body) VALUES(%s::uuid,%s::uuid,253,'other-tenant',%s,'incoming','other-tenant-secret')", (str(uuid.uuid4()), B, 'connect:'+CB))
    scoped.execute("INSERT INTO saas_dialog_source_members(tenant_id,source_id,employee_id,updated_by) VALUES(%s::uuid,%s::uuid,33,11)", (A, CB))
    scoped.commit()
    both = access.connect_confirmation(PROFILE, route)
    page = dialogs.history(PROFILE, 'connect', 251, CA, group)
    assert page['independent_read_scope'] == both
    assert {m['body'] for m in page['messages']} == {'source-251','source-252'}
    scoped.execute("DELETE FROM saas_dialog_source_members WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND employee_id=33", (A, CB))
    scoped.commit()
    one = access.connect_confirmation(PROFILE, route)
    assert one != both
    page = dialogs.history(PROFILE, 'connect', 251, CA, group)
    assert page['independent_read_scope'] == one
    assert {m['body'] for m in page['messages']} == {'source-251'}
    with pytest.raises(TenantLinearError):
        access.connect_confirmation(PROFILE, dict(route, channel_id=CB, lead_id=252))
    monkeypatch.delenv('DIALOG_READ_ACCESS_GROUP_TENANTS')
    with pytest.raises(TenantLinearError) as disabled:
        access.connect_confirmation(PROFILE, route)
    assert disabled.value.status == 409
    assert 'independent_read_scope' not in dialogs.history(PROFILE, 'connect', 251, CA, group)


def test_malformed_group_jid_never_gets_direct_chat_proof(scoped, monkeypatch):
    enable(monkeypatch)
    monkeypatch.setenv('DIALOG_READ_ACCESS_GROUP_TENANTS', A)
    monkeypatch.setattr(platform, '_connect', lambda: scoped)
    malformed='invalid@g.us'
    scoped.execute("UPDATE saas_connect_conversations SET conversation_id=%s WHERE tenant_id=%s::uuid AND connect_channel_id=%s::uuid AND lead_id=251", (malformed,A,CA))
    scoped.commit()
    with pytest.raises(TenantLinearError) as refused:
        access.connect_confirmation(PROFILE, dict(ROUTE, conversation_id=malformed))
    assert refused.value.status == 409


def test_group_proof_matches_history_with_active_lifecycle(episodes, monkeypatch):
    enable(monkeypatch)
    monkeypatch.setenv('DIALOG_READ_ACCESS_GROUP_TENANTS', A)
    monkeypatch.setattr(platform, '_connect', lambda: episodes)
    monkeypatch.setattr(dialogs, '_connect', lambda: episodes)
    group='120363000000700000@g.us'
    episodes.execute("UPDATE saas_connect_conversations SET conversation_id=%s, conversation_kind='group' WHERE tenant_id=%s::uuid AND connect_channel_id=%s::uuid AND lead_id=41", (group, A, CA))
    episodes.commit()
    profile={'tenant_id':A,'telegram_id':11}
    route=dict(ROUTE, conversation_id=group, lead_id=41)
    assert access.connect_confirmation(profile, route) == dialogs.history(profile, 'connect', 41, CA, group)['independent_read_scope']


def owner_group(episodes, monkeypatch, *, participant=True):
    """Stored shared episode: the owner joins a group led by an employee."""
    enable(monkeypatch)
    monkeypatch.setenv('DIALOG_READ_ACCESS_GROUP_TENANTS', A)
    monkeypatch.setattr(platform, '_connect', lambda: episodes)
    monkeypatch.setattr(dialogs, '_connect', lambda: episodes)
    group = '120363000000700000@g.us'
    episode = str(uuid.uuid4())
    episodes.execute("UPDATE saas_connect_conversations SET conversation_id=%s, conversation_kind='group' WHERE tenant_id=%s::uuid AND connect_channel_id=%s::uuid AND lead_id=41", (group, A, CA))
    episodes.execute("INSERT INTO saas_connect_channels(tenant_id,connect_channel_id,name) VALUES(%s::uuid,%s::uuid,'Second group source')", (A, CB))
    episodes.execute("INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,conversation_kind,lead_id) VALUES(%s::uuid,%s::uuid,%s,'group',43)", (A, CB, group))
    episodes.execute("INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,body) VALUES(%s::uuid,%s::uuid,43,'group-source-b',%s,'incoming','Second source message')", (str(uuid.uuid4()), A, 'connect:'+CB))
    episodes.execute("""INSERT INTO saas_dialog_episodes
      (tenant_id,id,channel_id,conversation_id,lead_id,accepted_by,operator_id,group_leader_channel_id)
      VALUES(%s::uuid,%s::uuid,%s::uuid,%s,43,33,33,%s::uuid)""", (A, episode, CB, group, CB))
    for channel in (CA, CB):
        episodes.execute("""INSERT INTO saas_dialog_workflows
          (tenant_id,channel_id,conversation_id,id,state,operator_id,revision)
          VALUES(%s::uuid,%s::uuid,%s,%s::uuid,'accepted',33,1)""", (A, channel, group, episode))
    for actor, channel in ((33, CB), (11, CA)) if participant else ((33, CB),):
        episodes.execute("""INSERT INTO saas_dialog_group_participants
          (tenant_id,id,episode_id,channel_id,conversation_id,actor_id,account_jid,generation,gateway_id)
          VALUES(%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,%s,%s,'synthetic-group',%s::uuid)""",
          (A, str(uuid.uuid4()), episode, channel, group, actor, '9945000001'+str(actor)+'@s.whatsapp.net', str(uuid.uuid4())))
    episodes.commit()
    return {'tenant_id': A, 'telegram_id': 11}, dict(ROUTE, conversation_id=group, lead_id=41), episode


def test_owner_overview_group_participant_uses_same_exact_proof(episodes, monkeypatch):
    profile, route, _ = owner_group(episodes, monkeypatch)
    both = access.connect_confirmation(profile, route)
    page = dialogs.history(profile, 'connect', 41, CA, route['conversation_id'], owner_overview=True)
    assert not page['dialog'].get('owner_overview_read_only')
    assert page['dialog']['lifecycle']['group_work']['role'] == 'participant'
    assert page['independent_read_scope'] == both == access.group_scope_key(A, route, [CA, CB])
    assert {message['body'] for message in page['messages']} == {'Internet is down', 'Second source message'}

    # The other physical source closes under its employee. Both the ordinary
    # proof and owner overview history must drop it before group deduplication.
    episodes.execute("UPDATE saas_dialog_workflows SET state='closed', closed_at=clock_timestamp() WHERE tenant_id=%s::uuid AND channel_id=%s::uuid", (A, CB))
    episodes.commit()
    one = access.connect_confirmation(profile, route)
    page = dialogs.history(profile, 'connect', 41, CA, route['conversation_id'], owner_overview=True)
    assert one != both
    assert page['independent_read_scope'] == one == access.group_scope_key(A, route, [CA])
    assert {message['body'] for message in page['messages']} == {'Internet is down'}
    with pytest.raises(TenantLinearError) as denied:
        access.connect_confirmation(profile, dict(route, channel_id=CB, lead_id=43))
    assert denied.value.status in (403, 404)


@pytest.mark.parametrize('archived', [False, True])
def test_owner_overview_observer_and_archive_keep_legacy_scope(episodes, monkeypatch, archived):
    profile, route, episode = owner_group(episodes, monkeypatch, participant=False)
    if archived:
        episodes.execute("UPDATE saas_dialog_episodes SET closed_at=clock_timestamp() WHERE tenant_id=%s::uuid AND id=%s::uuid", (A, episode))
        episodes.execute("UPDATE saas_dialog_workflows SET state='closed', closed_at=clock_timestamp() WHERE tenant_id=%s::uuid", (A,))
        episodes.commit()
    page = dialogs.history(profile, 'connect', 41, CA, route['conversation_id'], owner_overview=True)
    assert page['dialog'].get('archive_read_only' if archived else 'owner_overview_read_only') is True
    assert 'independent_read_scope' not in page
    assert {message['body'] for message in page['messages']} == {'Internet is down'}


def test_endpoint_origin_session_route_and_flags(monkeypatch):
    class Inline:
        async def run(self, fn, *args):
            return fn(*args)
    monkeypatch.setattr(access, 'dialog_access_io', Inline())
    checked = []
    monkeypatch.setattr(access, 'connect_confirmation', lambda profile, route: checked.append(route) or access.scope_key(A, route))

    async def exercise():
        def member(request):
            return PROFILE if request.headers.get('Cookie') else None
        app = web.Application()
        app.router.add_post('/proof', access.handler(member, ORIGIN, None))
        data = dict(route=ROUTE, expected_user_id='33', expected_tenant_id=A)
        headers = {'Origin': ORIGIN, 'Cookie': 'session=test'}
        async with TestClient(TestServer(app)) as client:
            for changed, sent, status in [
                (data, {'Origin': 'https://foreign.test', 'Cookie': 'session=test'}, 403),
                (data, {'Origin': ORIGIN}, 401),
                (dict(data, route=dict(ROUTE, lead_id=True)), headers, 400),
                (dict(data, expected_user_id='35'), headers, 409),
                (data, headers, 409),
            ]:
                response = await client.post('/proof', json=changed, headers=sent)
                assert response.status == status
                assert response.headers['Cache-Control'] == 'private, no-store'
            assert checked == []
            enable(monkeypatch)
            response = await client.post('/proof', json=data, headers=headers)
            assert response.status == 200
            assert await response.json() == {'scope': access.scope_key(A, ROUTE), 'read_window_ms': 15000}
            assert checked == [ROUTE]
    monkeypatch.delenv('DIALOG_READ_ACCESS_TENANTS', raising=False)
    asyncio.run(exercise())


def test_tiktok_proof_is_generation_specific(monkeypatch):
    import tenant_external_dialog_route as remote
    route = dict(ROUTE, provider='tiktok', lead_id=0)
    old, new = 'd'*64, 'e'*64
    verify = AsyncMock(side_effect=[{'source_revision':old}, {'source_revision':new}])
    monkeypatch.setattr(remote, 'verify', verify)

    async def exercise():
        old_scope = await access.tiktok_confirmation(PROFILE, route)
        new_scope, revision = await access.tiktok_confirmation(PROFILE, route, include_revision=True)
        assert revision == new
        assert old_scope == access.scope_key(A, route, old)
        assert new_scope == access.scope_key(A, route, new) != old_scope
    asyncio.run(exercise())
    assert all(call.kwargs == {'timeout':1.5} for call in verify.await_args_list)



def test_tiktok_endpoint_revision_requires_current_exact_source(monkeypatch):
    import tenant_external_dialog_route as remote
    import tenant_tiktok_source as source

    route=dict(ROUTE, provider='tiktok', lead_id=0)
    revision='d'*64
    class Inline:
        async def run(self, fn, *args):
            return fn(*args)
    monkeypatch.setattr(access, 'dialog_access_io', Inline())
    monkeypatch.setattr(source, 'source_for', lambda tenant:route['channel_id'])
    monkeypatch.setattr(source, 'source_access', lambda profile:profile['telegram_id']==33)
    monkeypatch.setattr(remote, 'verify', AsyncMock(return_value={'source_revision':revision}))
    enable(monkeypatch)
    async def exercise():
        active=PROFILE
        app=web.Application()
        def member(request):return active
        app.router.add_post('/proof',access.handler(member,ORIGIN,None))
        data=dict(route=route,expected_user_id='33',expected_tenant_id=A)
        async with TestClient(TestServer(app)) as client:
            valid=await client.post('/proof',json=data,headers={'Origin':ORIGIN})
            assert valid.status==200
            assert await valid.json()=={'scope':access.scope_key(A,route,revision),'route_revision':revision,'read_window_ms':15000}
            active=dict(PROFILE,active=False)
            denied=await client.post('/proof',json=data,headers={'Origin':ORIGIN})
            assert denied.status==401
            assert 'route_revision' not in await denied.json()
    asyncio.run(exercise())


def test_instagram_proof_opt_in_exact_assignment_and_source(db,monkeypatch):
    import json
    from tenant_instagram_work import provision_schema, source_revision

    route=dict(provider='instagram',channel_id=CA,conversation_id='instagram-native',lead_id=0)
    proof=dict(peer='555',generation='a'*32)
    enable(monkeypatch)
    monkeypatch.setenv('DIALOG_READ_ACCESS_PROVIDERS','connect,tiktok,instagram')
    monkeypatch.setenv('INSTAGRAM_TENANT_ID',A)
    monkeypatch.setenv('INSTAGRAM_SOURCE_ID',CA)
    monkeypatch.setenv('INSTAGRAM_INBOX_ENABLED','1')
    monkeypatch.setattr(platform,'_connect',lambda:db)
    assert access.normalize(route)==route
    assert 'instagram' in access.enabled_providers(PROFILE)
    assert 'instagram' not in access.enabled_providers(dict(PROFILE,tenant_id=B))
    with db.cursor() as cur:provision_schema(cur)
    db.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
        VALUES(%s,33,'operator','Staff','["dialogs:view"]') ON CONFLICT DO NOTHING""",(A,))
    db.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value) VALUES(%s,%s,%s::jsonb)""",
        (A,'instagram_dialog_source_'+CA,json.dumps({'employee_ids':[33]})))
    db.commit()
    assert access.instagram_work_confirmation(PROFILE,route,proof)==access.scope_key(A,route,source_revision(CA,proof['generation'],proof['peer']))
    with pytest.raises(TenantLinearError,match='dialog_unavailable'):
        access.instagram_work_confirmation(PROFILE,dict(route,channel_id=CB),proof)
    db.execute("""INSERT INTO saas_instagram_dialog_work(tenant_id,source_id,thread,source_revision,state,operator_id,revision)
        VALUES(%s,%s,%s,%s,'accepted',11,1)""",(A,CA,route['conversation_id'],source_revision(CA,proof['generation'],proof['peer'])))
    db.commit()
    with pytest.raises(TenantLinearError,match='dialog_unavailable'):
        access.instagram_work_confirmation(PROFILE,route,proof)
    db.execute("UPDATE saas_instagram_dialog_work SET state='closed' WHERE tenant_id=%s AND thread=%s",(A,route['conversation_id']))
    db.commit()
    assert access.instagram_work_confirmation(PROFILE,route,proof)
    db.execute("DELETE FROM saas_tenant_workflow_policies WHERE tenant_id=%s AND policy_key=%s",(A,'instagram_dialog_source_'+CA))
    db.commit()
    with pytest.raises(TenantLinearError,match='dialog_unavailable'):
        access.instagram_work_confirmation(PROFILE,route,proof)


def test_social_pilot_flags_do_not_expand_shared_tenant_scope(monkeypatch):
    monkeypatch.setenv("DIALOG_READ_ACCESS_TENANTS", A)
    monkeypatch.setenv("DIALOG_READ_ACCESS_PROVIDERS", "connect")
    monkeypatch.setenv("DIALOG_READ_ACCESS_INSTAGRAM_TENANTS", A)
    monkeypatch.setenv("DIALOG_READ_ACCESS_TIKTOK_TENANTS", B)
    assert access.enabled_providers(PROFILE) == ["connect", "instagram"]
    assert access.enabled_providers(dict(PROFILE, tenant_id=B)) == ["tiktok"]
    assert access.enabled_providers({}) == []
    monkeypatch.delenv("DIALOG_READ_ACCESS_INSTAGRAM_TENANTS")
    assert access.enabled_providers(PROFILE) == ["connect"]
