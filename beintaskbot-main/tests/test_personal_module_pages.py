from copy import deepcopy
import pytest

from tenant_member_access import action_capabilities, page_capabilities, validate_hidden_module_pages
from tenant_member_settings import settings_snapshot, apply_settings_patch
from tenant_member_store import MemberCardError
from tenant_policy import TenantPolicy
from test_tenant_member_access import profile


def test_hidden_customers_page_keeps_create_and_cannot_grant_list_read(monkeypatch):
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED', '1')
    person = profile(role='manager')
    settings = person['workflow']['policies']['members']['20']
    settings['access_scopes'] = {'customers': {'view': 'none', 'create': 'all'}}
    assert page_capabilities(person)['customers'] is True
    before = action_capabilities(person)
    settings['hidden_module_pages'] = ['customers']
    shown = TenantPolicy(person).public_capabilities()
    assert shown['pages']['customers'] is False
    assert shown['hidden_module_pages'] == ['customers']
    assert shown['actions'] == before
    assert before['customers']['create'] is True and before['customers']['view'] is False
    assert page_capabilities(person)['customers'] is True
    assert TenantPolicy({**person, 'role': 'owner'}).public_capabilities()['pages']['customers']


@pytest.mark.parametrize('invalid', [['profile'], ['settings'], ['customers', 'customers'], [['tasks']], 'customers'])
def test_only_known_hideable_pages_are_accepted(invalid):
    with pytest.raises(ValueError):
        validate_hidden_module_pages(invalid)


def test_work_settings_visibility_patch_keeps_grants_and_has_version_check(monkeypatch):
    person = profile(role='manager')
    workflow = person['workflow']
    stored = workflow['policies']['members']['20']
    stored.update(ai_enabled=True, access_scopes={'customers': {'create': 'all', 'view': 'none'}})
    version = settings_snapshot(workflow, person)['version']
    writes=[]
    class Cursor:
        def execute(self, _sql, params): writes.append(params)
    monkeypatch.setattr('tenant_platform_core._json', deepcopy)
    patch = dict(expected_version=version, changes={'hidden_module_pages': ['deals','customers']})
    args = dict(cur=Cursor(), tenant_id='company-a', owner_id=1, target=person, workflow=workflow)
    apply_settings_patch(**args, patch=patch)
    assert writes[0][0]=='20'
    assert writes[0][1] == {**stored, 'hidden_module_pages': ['customers','deals']}
    assert 'hidden_module_pages' not in stored
    stored['hidden_module_pages']=['deals']
    with pytest.raises(MemberCardError):
        apply_settings_patch(**args, patch=patch)
    assert len(writes)==1


def test_create_only_get_checks_actions_without_loading_contacts(monkeypatch):
    import asyncio
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    import tenant_crm_native_api as native
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED', '1')
    actor = profile(role='manager', tenant_id='2d7d3972-9e32-4c2d-97a0-d5aac5cc9c76')
    actor['workflow']['policies']['members']['20']['access_scopes'] = {'customers': {'view': 'none', 'create': 'all'}}
    monkeypatch.setattr(native, 'native_policy_profile', lambda member: member)
    def forbidden_directory(*_args, **_kwargs):
        pytest.fail('The create-only capability must not read the contact directory')
    monkeypatch.setattr(native, 'directory', forbidden_directory)
    writes=[]
    def create(tenant_id, name, phone, email, *, actor_id, contact_id):
        writes.append((tenant_id, name, actor_id))
        return {'id': '780a631d-f7fc-4ae8-b815-6979d38478d4'}
    monkeypatch.setattr(native, 'create_contact', create)
    queued=[]
    monkeypatch.setattr('tenant_crm_sync_outbox.enqueue_change', lambda *value: queued.append(value))
    monkeypatch.setattr(native, 'require_json_post', lambda *_: None)
    actor['workflow']['policies']['members']['20']['hidden_module_pages'] = ['customers']
    site=web.Application()
    site.router.add_route('*','/contacts',native.handler(lambda _: actor, None, None))
    async def run():
        async with TestClient(TestServer(site)) as browser:
            path='/contacts?expected_tenant_id='+actor['tenant_id']+'&expected_user_id=20'
            response=await browser.get(path+'&operation_rights=1')
            assert response.status==200, await response.text()
            body=await response.json()
            assert set(body)=={'success','actions'}
            assert body['actions']['create'] is True and body['actions']['view'] is False
            assert (await browser.get(path.replace('=20','=21')+'&operation_rights=1')).status in {403,409}
            assert (await browser.get(path+'&operation_rights=1&limit=1')).status==400
            assert (await browser.get(path)).status==403
            assert (await browser.post(path.replace(actor['tenant_id'],'04a98ebc-c27a-4ac6-b9f5-eab395ba3d7d'),
                                       json={'name':'Wrong tenant'})).status in {403,409}
            created = await browser.post(path,json={'name':'Synthetic inline create'})
            assert created.status==200, await created.text()
            assert writes == [(actor['tenant_id'],'Synthetic inline create',20)]
            assert queued == [(actor['tenant_id'],'contact','780a631d-f7fc-4ae8-b815-6979d38478d4')]
    asyncio.run(run())


def test_old_workflow_forms_cannot_erase_or_change_personal_visibility():
    from tenant_scoped_access import preserve_workflow_access_scopes
    old={'20': {'hidden_module_pages': ['customers'], 'ai_enabled': True}}
    assert preserve_workflow_access_scopes(old, {'20': {'ai_enabled': False}}) == {
        '20': {'hidden_module_pages': ['customers'], 'ai_enabled': False}}
    with pytest.raises(ValueError, match='employee_editor'):
        preserve_workflow_access_scopes(old, {'20': {'hidden_module_pages': []}})


def test_without_override_existing_pages_and_grants_are_unchanged(monkeypatch):
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED', '1')
    person = profile(role='admin', permissions=['tasks:view', 'ai_agents'])
    person['workflow']['policies']['members']['20']['ai_agents_manage'] = True
    policy = TenantPolicy(person)
    before = {action: policy.allows_action('ai_agents', action) for action in ('view','create','update','delete')}
    # A legacy explicitly broad grant already has this matrix capability;
    # visibility must neither re-interpret it nor bypass endpoint ownership.
    assert before == {'view': True, 'create': True, 'update': True, 'delete': True}
    flag_only = profile(role='admin')
    flag_only['workflow']['policies']['members']['20']['ai_agents_manage'] = True
    assert not TenantPolicy(flag_only).allows_action('ai_agents', 'delete')
    assert policy.public_capabilities()['pages'] == page_capabilities(person)
    person['workflow']['policies']['members']['20']['hidden_module_pages'] = ['ai_agents']
    settings = TenantPolicy(person).public_capabilities()
    assert not settings['pages']['ai_agents']
    assert {action: TenantPolicy(person).allows_action('ai_agents', action) for action in before} == before
    unmanaged = profile(role='admin')
    assert not TenantPolicy(unmanaged).allows_action('ai_agents','update')
    assert not TenantPolicy(unmanaged).allows_action('ai_agents','delete')
