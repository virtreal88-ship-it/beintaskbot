"""Company selection on disposable PostgreSQL with simulated Operator transport."""
import asyncio
import json
import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import psycopg
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from cryptography.fernet import Fernet
from psycopg.errors import LockNotAvailable
from psycopg.rows import dict_row

import tenant_beinsystems_operator as operator
import tenant_dialog_company_actions as actions
import tenant_dialog_company_binding as binding
import tenant_dialog_company_operator as chooser
import tenant_dialog_company_public_link as links
import tenant_dialog_company_set as company_sets
from tenant_beinsystems_operator_api import (dialog_company_action_handler, dialog_company_handler,
                                          dialog_company_public_link_handler)
from tenant_dialog_company_identity import route_subject
from tenant_dialog_company_set import endpoint, operator_company
from tenant_dialog_operator_account import row, save
from test_connect_channel_multiprocess import database


PHONE = '12025550123'
OWNER, EMPLOYEE, VIEWER = 910051, 910052, 910053
GENERATION = 'synthetic-generation'
PATH = '/api/platform/operator/dialog-company'
ORIGIN = 'https://dialog-companies.test'


def new_id():
    return str(uuid.uuid4())


def route_key(route):
    return binding._key(**route)


def connect_chat(cur, tenant, peer, *, alias=None, kind='contact'):
    channel = new_id()
    cur.execute("""INSERT INTO saas_connect_channels(tenant_id,connect_channel_id,name)
      VALUES(%s,%s,'Test WhatsApp')""", (tenant, channel))
    cur.execute("""INSERT INTO saas_connect_conversations
      (tenant_id,connect_channel_id,conversation_id,contact_name,phone,conversation_kind)
      VALUES(%s,%s,%s,'Same display name',%s,%s) RETURNING lead_id""",
                (tenant, channel, peer, PHONE, kind))
    lead = cur.fetchone()['lead_id']
    if alias:
        cur.execute("""INSERT INTO saas_connect_direct_identities
          (tenant_id,connect_channel_id,identity_key,canonical_conversation_id)
          VALUES(%s,%s,%s,%s)""", (tenant, channel, alias, peer))
    cur.execute("""INSERT INTO saas_crm_messages
      (id,tenant_id,kommo_lead_id,external_id,channel,direction,body)
      VALUES(%s,%s,%s,%s,%s,'incoming','Retain this history')""",
                (new_id(), tenant, lead, 'fixture:' + channel, 'connect:' + channel))
    return dict(provider='connect', lead_id=lead, channel_id=channel, conversation_id=peer)


def confirm_phone(cur, tenant, route, phone=PHONE):
    contact = new_id()
    cur.execute("""INSERT INTO saas_crm_native_contacts(id,tenant_id,display_name,phone)
      VALUES(%s,%s,'Confirmed customer',%s)""", (contact, tenant, '+' + phone))
    cur.execute("""INSERT INTO saas_crm_native_dialog_contacts
      (tenant_id,provider,lead_id,channel_id,conversation_id,contact_id,customer_phone,created_by)
      VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""", (tenant, *route_key(route), contact, '+' + phone, OWNER))


@pytest.fixture
def fixture(database, monkeypatch):
    from tenant_connect_transport import _schema
    _schema(database)
    tenant, foreign, instance = new_id(), new_id(), new_id()
    monkeypatch.setenv('DATABASE_URL', database.dsn)
    monkeypatch.setenv('BEINSYSTEMS_OPERATOR_TENANT_ID', tenant)
    monkeypatch.setenv('BEINSYSTEMS_DIALOG_OPERATOR_CHOOSER_ENABLED', 'true')
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED', 'true')
    cipher = Fernet(Fernet.generate_key())
    monkeypatch.setattr(operator, '_fernet', lambda: cipher)
    monkeypatch.setattr(operator, '_ensure_schema', lambda *_: None)
    monkeypatch.setattr(operator, '_record_operator_read', lambda *_: None)

    def connect():
        return psycopg.connect(database.dsn, row_factory=dict_row)

    monkeypatch.setattr(binding, '_connect', connect)
    monkeypatch.setattr(operator, '_connect', connect)
    with connect() as conn, conn.cursor() as cur:
        for workspace in (tenant, foreign):
            cur.execute("""INSERT INTO saas_tenants(id,slug,name,status,owner_telegram_id)
              VALUES(%s,%s,'Disposable test workspace','active',%s)""", (workspace, workspace, OWNER))
            cur.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
              VALUES(%s,%s,'owner','Owner','[]'),(%s,%s,'operator','Operator','["dialogs","operator_api"]'),
                    (%s,%s,'operator','Viewer','["dialogs","operator_data"]')""",
                        (workspace, OWNER, workspace, EMPLOYEE, workspace, VIEWER))
            policy = {str(VIEWER): {'access_scopes': {'dialogs': {'view': 'all', 'update': 'none'}}}}
            cur.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
              VALUES(%s,'members',%s::jsonb),(%s,'modules','{"operator_data":true}')""",
                        (workspace, json.dumps(policy), workspace))
            secret = cipher.encrypt(json.dumps({'tenant_id': workspace, 'provider': operator.PROVIDER,
                'connection_instance_id': instance, 'token': 'synthetic-only'}).encode())
            metadata = {'connection_instance_id': instance, 'generation': GENERATION}
            cur.execute("""INSERT INTO saas_tenant_integrations(tenant_id,provider,status,metadata,secrets)
              VALUES(%s,%s,'connected',%s::jsonb,%s)""",
                        (workspace, operator.PROVIDER, json.dumps(metadata), secret))
        routes = {
            'first': connect_chat(cur, tenant, PHONE+'@s.whatsapp.net'),
            'second': connect_chat(cur, tenant, '12345678001@lid', alias=PHONE+'@c.us'),
            'new': connect_chat(cur, tenant, PHONE+'@c.us'),
            'unknown': connect_chat(cur, tenant, PHONE+'@lid'),
            'other': connect_chat(cur, tenant, '44205550123@s.whatsapp.net'),
            'group': connect_chat(cur, tenant, '12025550123@g.us', kind='group'),
            'foreign': connect_chat(cur, foreign, PHONE+'@s.whatsapp.net'),
        }
        confirm_phone(cur, tenant, routes['group'])
        for name, account in {'first': 'Akul', 'second': 'Zooplaza', 'unknown': 'Local',
                              'other': 'Other', 'group': 'Group', 'foreign': 'Foreign'}.items():
            save(cur, foreign if name == 'foreign' else tenant, OWNER, route_key(routes[name]),
                 None, account, GENERATION, instance)
        routes['kommo'] = dict(provider='kommo', lead_id=991061, channel_id='fixture-kommo', conversation_id='')
        cur.execute("""INSERT INTO saas_crm_deals(tenant_id,kommo_lead_id,name,phone)
          VALUES(%s,%s,'Cached deal',%s)""", (tenant, routes['kommo']['lead_id'], PHONE))
        cur.execute("""INSERT INTO saas_crm_messages
          (id,tenant_id,kommo_lead_id,external_id,channel,direction,body)
          VALUES(%s,%s,%s,'test-kommo','fixture-kommo','incoming','Kommo history')""",
                    (new_id(), tenant, routes['kommo']['lead_id']))
        save(cur, tenant, OWNER, route_key(routes['kommo']), None, 'Kommo company', GENERATION, instance)

    calls = []

    def request(endpoint_name, data, **credentials):
        assert credentials['token'] == 'synthetic-only'
        calls.append((endpoint_name, data))
        if endpoint_name == 'me':
            return {'status': 'success', 'data': {'identifier': 'synthetic-owner', 'role': 'owner'}}
        if endpoint_name == 'accounts':
            row = {'account': data['search']}
            if row['account'] == 'New catalogue account':
                row['registermoment'] = '2025-02-10 09:40:56'
            return {'status': 'success', 'data': [row]}
        assert endpoint_name == 'account_info'
        account = data['account']
        return {'status': 'success', 'data': {'account': account, 'partner_name': account + ' partner',
                'balance': {'Akul': 11, 'Zooplaza': 22}[account]}}

    def lookup_link(account, **credentials):
        assert credentials['token'] == 'synthetic-only'
        calls.append(('public_link', {'account': account}))
        return 'https://1000.az/' + {'Akul': 'Akul01', 'Zooplaza': 'Zoo002'}[account]

    def issue_link(account, credentials):
        assert credentials['token'] == 'synthetic-only'
        calls.append(('issue_link', {'account': account}))
        return 'https://1000.az/Zoo002'

    def section(section_name):
        def lookup(account, **credentials):
            assert credentials['token'] == 'synthetic-only'
            calls.append((section_name, {'account': account}))
            return {'rows': [[account]]}
        return lookup

    def send(kind, data, credentials):
        assert credentials['token'] == 'synthetic-only'
        calls.append((kind, data))
        return 'done'

    monkeypatch.setattr(operator, '_request_operator', request)
    monkeypatch.setattr(links, '_lookup_public_link', lookup_link)
    monkeypatch.setattr(links, '_issue', issue_link)
    monkeypatch.setattr(links, 'section_reader', section)
    monkeypatch.setattr(actions, '_send', send)
    return {'connect': connect, 'tenant': tenant, 'foreign': foreign, 'instance': instance,
            'routes': routes, 'calls': calls}


def actor(f, user=OWNER, tenant=None):
    return {'tenant_id': tenant or f['tenant'], 'telegram_id': user, 'active': True,
            'role': 'owner' if user == OWNER else 'operator'}


def companies(f, name, user=OWNER, **change):
    return endpoint(actor(f, user), **f['routes'][name], **change)['company_set']


def ids(data):
    return {company['name']: company['id'] for company in data['companies']}


def test_tiktok_company_is_saved_to_verified_account_and_thread(fixture, monkeypatch):
    from tenant_tiktok_source import policy_key

    f = fixture
    account = new_id()
    monkeypatch.setenv('TIKTOK_PILOT_ENABLED', '1')
    monkeypatch.setenv('TIKTOK_PILOT_TENANT_ID', f['tenant'])
    monkeypatch.setenv('TIKTOK_PILOT_ACCOUNT_ID', account)
    monkeypatch.setenv('TIKTOK_GATEWAY_TOKEN', 'x' * 32)
    monkeypatch.setenv('TIKTOK_STAFF_ENABLED', '1')
    with f['connect']() as conn:
        conn.execute("INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value) VALUES(%s,%s,%s::jsonb)",
                     (f['tenant'], policy_key(account), json.dumps({'employee_ids': [EMPLOYEE]})))
    route = dict(provider='tiktok', lead_id='0', channel_id=account, conversation_id='test-thread')
    with pytest.raises(operator.OperatorError):
        endpoint(actor(f), **route)

    async def scenario():
        gateway = web.Application()

        async def known(request):
            assert request.headers.get('Authorization') == 'Bearer ' + 'x' * 32
            assert request.headers.get('X-Account-Id') == account
            if request.query.get('known') != 'test-thread':
                return web.json_response({'error': 'unavailable'}, status=404)
            return web.json_response({'thread': 'test-thread'})

        gateway.router.add_get('/v1/dialogs', known)
        app = web.Application()
        def member(request):
            profile = actor(f, int(request.headers.get('X-Test-Actor', OWNER)))
            profile.update(permissions=['dialogs','operator_api'], tenant_status='active',
                workflow={'policies': {policy_key(account): {'employee_ids': [EMPLOYEE]}}})
            return profile

        app.router.add_route('*', PATH, dialog_company_handler(member, ORIGIN, logging.getLogger('tiktok-company-test')))
        async with TestClient(TestServer(gateway)) as upstream, TestClient(TestServer(app)) as client:
            monkeypatch.setenv('TIKTOK_GATEWAY_URL', str(upstream.make_url('/')))

            async def read(user=OWNER, **override):
                return await client.get(PATH, params={**route, **override, 'company_set': '1',
                    'expected_tenant_id': f['tenant'], 'expected_user_id': user},
                    headers={'X-Test-Actor': str(user)})

            async def post(fields):
                response = await client.post(PATH, headers={'Origin': ORIGIN}, json={**route, **fields,
                    'company_set': True, 'expected_tenant_id': f['tenant'], 'expected_user_id': OWNER})
                assert response.status == 200, await response.json()
                return await response.json()

            assert (await read()).status == 200
            assert (await read(VIEWER)).status == 404
            assert (await read(conversation_id='made-up')).status == 404
            assert (await read(channel_id=new_id())).status == 404
            for name in ('Akul', 'Zooplaza'):
                result = await post({'operator_account': name, 'selection_search': name})
            companies_by_name = ids(result['company_set'])
            await post({'action':'select_company', 'company_id':companies_by_name['Zooplaza']})
            response = await read(EMPLOYEE)
            assert response.status == 200, await response.json()
            assert (await response.json())['company_set']['active_company_id'] == companies_by_name['Zooplaza']
            assert ids(companies(f, 'other')).keys() == {'Other'}

    asyncio.run(scenario())


def remove(f, route, name):
    selected = next(company for company in companies(f, route)['companies'] if company['name'] == name)
    return companies(f, route, action='remove_company', company_id=selected['id'], revision=selected['revision'])


def test_first_added_company_remains_active_until_explicit_selection(fixture):
    f = fixture
    route = f['routes']['group']
    initial = companies(f, 'group')
    for name in list(ids(initial)):
        remove(f, 'group', name)
    chooser.chooser(actor(f), **route, term='First new company', choice=True, company_set=True)
    first = companies(f, 'group')
    first_id = ids(first)['First new company']
    assert first['active_company_id'] == first_id
    chooser.chooser(actor(f), **route, term='Second new company', choice=True, company_set=True)
    second = companies(f, 'group')
    assert second['active_company_id'] == first_id
    second_id = ids(second)['Second new company']
    companies(f, 'group', action='select_company', company_id=second_id)
    chooser.chooser(actor(f), **route, term='Third new company', choice=True, company_set=True)
    assert companies(f, 'group')['active_company_id'] == second_id


def test_group_companies_share_the_visible_sources(fixture):
    f = fixture
    primary = f['routes']['group']
    with f['connect']() as conn, conn.cursor() as cur:
        sibling = connect_chat(cur, f['tenant'], primary['conversation_id'], kind='group')
        other_group = connect_chat(cur, f['tenant'], '12025550199@g.us', kind='group')
        foreign = connect_chat(cur, f['foreign'], primary['conversation_id'], kind='group')
        for tenant, route, account in (
            (f['tenant'], sibling, 'Zooplaza'),
            (f['tenant'], other_group, 'Unrelated'),
            (f['foreign'], foreign, 'Foreign group'),
        ):
            save(cur, tenant, OWNER, route_key(route), None, account, GENERATION, f['instance'])
        cur.execute("""UPDATE saas_tenant_workflow_policies
          SET value=jsonb_set(value,ARRAY[%s,'access_scopes','dialogs','view'],'"self"')
          WHERE tenant_id=%s AND policy_key='members'""", (str(VIEWER), f['tenant']))
        cur.execute("""INSERT INTO saas_dialog_source_members(tenant_id,source_id,employee_id,updated_by)
          VALUES(%s,%s,%s,%s)""", (f['tenant'], primary['channel_id'], VIEWER, OWNER))
    f['routes']['sibling'] = sibling
    added = chooser.chooser(actor(f, EMPLOYEE), **sibling, term='Third company',
                            choice=True, company_set=True)['company_set']
    assert ids(added).keys() == {'Group', 'Zooplaza', 'Third company'}
    zoo = ids(added)['Zooplaza']
    companies(f, 'sibling', EMPLOYEE, action='select_company', company_id=zoo)

    admin = companies(f, 'group')
    assert ids(admin) == ids(companies(f, 'sibling', EMPLOYEE))
    assert admin['active_company_id'] == zoo
    entry = next(company for company in admin['companies'] if company['id'] == zoo)
    assert entry['linked_on_source'] is False
    restricted = companies(f, 'group', VIEWER)
    assert ids(restricted).keys() == {'Group'}
    assert restricted['active_company_id'] == ids(restricted)['Group']
    assert not restricted['can_manage']
    with pytest.raises(operator.OperatorError) as denied:
        companies(f, 'sibling', VIEWER)
    assert denied.value.status in {403, 404}
    with f['connect']() as conn, conn.cursor() as cur:
        cur.execute("""UPDATE saas_tenant_workflow_policies
          SET value=jsonb_set(value,ARRAY[%s,'access_scopes','dialogs','update'],'"self"')
          WHERE tenant_id=%s AND policy_key='members'""", (str(VIEWER), f['tenant']))
    assert companies(f, 'group', VIEWER)['can_manage']
    with pytest.raises(operator.OperatorError) as denied:
        companies(f, 'group', VIEWER, action='select_company', company_id=zoo)
    assert denied.value.status == 409
    with pytest.raises(operator.OperatorError) as denied:
        remove(f, 'group', 'Zooplaza')
    assert denied.value.status == 403
    profile = links.lookup_profile(actor(f), **primary, expected_company_id=zoo, company_set=True)
    assert profile['balance'] == 22
    assert not any(profile['actions'].values())
    with pytest.raises(operator.OperatorError) as denied:
        links.copy_link(actor(f), **primary, expected_company_id=zoo, company_set=True)
    assert denied.value.status == 403
    assert ids(remove(f, 'sibling', 'Third company')).keys() == {'Group', 'Zooplaza'}
    assert ids(companies(f, 'group')).keys() == {'Group', 'Zooplaza'}


def test_support_list_labels_only_dialogues_visible_on_the_ticket_source(fixture):
    import tenant_support_inbox_store as support

    f = fixture
    primary = f['routes']['group']
    with f['connect']() as conn, conn.cursor() as cur:
        sibling = connect_chat(cur, f['tenant'], primary['conversation_id'], kind='group')
        save(cur, f['tenant'], OWNER, route_key(sibling), None, 'Restricted company', GENERATION, f['instance'])
        cur.execute("UPDATE saas_tenant_members SET permissions=permissions || '[\"support\"]'::jsonb "
                    'WHERE tenant_id=%s AND telegram_id=%s', (f['tenant'], VIEWER))
        grants = {'support': {'view': 'all', 'update': 'none'}, 'dialogs': {'view': 'self', 'update': 'none'}}
        cur.execute("""UPDATE saas_tenant_workflow_policies
          SET value=jsonb_set(value,ARRAY[%s,'access_scopes'],%s::jsonb)
          WHERE tenant_id=%s AND policy_key='members'""", (str(VIEWER), json.dumps(grants), f['tenant']))
        cur.execute("""INSERT INTO saas_dialog_source_members(tenant_id,source_id,employee_id,updated_by)
          VALUES(%s,%s,%s,%s)""", (f['tenant'], primary['channel_id'], VIEWER, OWNER))

        unlinked_route = connect_chat(cur, f['tenant'], '447700900111@s.whatsapp.net')
        stored = []
        for tenant, route in ((f['tenant'], primary), (f['tenant'], sibling),
                              (f['tenant'], unlinked_route), (f['foreign'], f['routes']['foreign'])):
            ticket = new_id()
            stored.append(ticket)
            cur.execute("""INSERT INTO saas_support_tickets(tenant_id,id,channel_id,conversation_id,source)
              VALUES(%s,%s,%s,%s,'manual')""", (tenant, ticket, route['channel_id'], route['conversation_id']))

    def labels(user=OWNER):
        return {result['id']: (result.get('dialog_company_name'), result.get('dialog_companies', []))
                for result in support.listing(actor(f, user))['tickets']}

    first, restricted, unlinked, _ = stored
    names = [{'name': 'Group', 'active': False}, {'name': 'Restricted company', 'active': False}]
    assert labels() == {first: (None, names), restricted: (None, names), unlinked: (None, [])}
    f['routes']['sibling'] = sibling
    selected = ids(companies(f, 'sibling'))['Restricted company']
    companies(f, 'sibling', action='select_company', company_id=selected)
    names = [{'name': 'Restricted company', 'active': True}, {'name': 'Group', 'active': False}]
    assert labels() == {first: ('Restricted company', names), restricted: ('Restricted company', names),
                        unlinked: (None, [])}
    assert labels(VIEWER) == {first: ('Group', [{'name': 'Group', 'active': True}]),
                              restricted: (None, []), unlinked: (None, [])}

    with f['connect']() as conn, conn.cursor() as cur:
        cur.execute("""UPDATE saas_tenant_workflow_policies
          SET value=jsonb_set(value,ARRAY[%s,'access_scopes','dialogs','view'],'"none"')
          WHERE tenant_id=%s AND policy_key='members'""", (str(VIEWER), f['tenant']))
    assert labels(VIEWER) == {first: (None, []), restricted: (None, []), unlinked: (None, [])}
    assert not f['calls']


def test_support_list_does_not_inherit_company_badges_from_hidden_phone_routes(fixture):
    import tenant_support_inbox_store as support

    f = fixture
    first, second = (f['routes'][name] for name in ('first', 'second'))
    with f['connect']() as conn, conn.cursor() as cur:
        cur.execute("UPDATE saas_tenant_members SET permissions=permissions || '[\"support\"]'::jsonb "
                    'WHERE tenant_id=%s AND telegram_id=%s', (f['tenant'], VIEWER))
        grants = {'support': {'view': 'all', 'update': 'none'}, 'dialogs': {'view': 'self', 'update': 'none'}}
        cur.execute('''UPDATE saas_tenant_workflow_policies
          SET value=jsonb_set(value,ARRAY[%s,'access_scopes'],%s::jsonb)
          WHERE tenant_id=%s AND policy_key='members' ''', (str(VIEWER), json.dumps(grants), f['tenant']))
        cur.execute('''INSERT INTO saas_dialog_source_members(tenant_id,source_id,employee_id,updated_by)
          VALUES(%s,%s,%s,%s)''', (f['tenant'], first['channel_id'], VIEWER, OWNER))
        cur.execute('''INSERT INTO saas_support_tickets(tenant_id,id,channel_id,conversation_id,source)
          VALUES(%s,%s,%s,%s,'manual')''', (f['tenant'], new_id(), first['channel_id'], first['conversation_id']))

    chooser.chooser(actor(f), **second, term='Added on hidden source', choice=True, company_set=True)
    calls_before_reads = list(f['calls'])
    owner_ticket, = support.listing(actor(f))['tickets']
    assert {company['name'] for company in owner_ticket['dialog_companies']} == {
        'Akul', 'Zooplaza', 'Added on hidden source',
    }
    viewer_ticket, = support.listing(actor(f, VIEWER))['tickets']
    assert viewer_ticket['dialog_companies'] == [{'name': 'Akul', 'active': True}]
    assert f['calls'] == calls_before_reads


def test_all_support_and_operator_api_show_companies_without_dialog_access(fixture):
    import tenant_support_inbox_store as support
    from tenant_linear_policy import TenantLinearError
    from tenant_operator_access import access, assert_route

    f = fixture
    route = f['routes']['group']
    with f['connect']() as conn, conn.cursor() as cur:
        cur.execute("UPDATE saas_tenant_members SET permissions=permissions || '[\"support\",\"operator_api\"]'::jsonb "
                    'WHERE tenant_id=%s AND telegram_id=%s', (f['tenant'], VIEWER))
        grants = {'support': {'view': 'all', 'update': 'none'}, 'dialogs': {'view': 'self', 'update': 'none'}}
        cur.execute("""UPDATE saas_tenant_workflow_policies
          SET value=jsonb_set(value,ARRAY[%s,'access_scopes'],%s::jsonb)
          WHERE tenant_id=%s AND policy_key='members'""", (str(VIEWER), json.dumps(grants), f['tenant']))
        cur.execute("""INSERT INTO saas_support_tickets(tenant_id,id,channel_id,conversation_id,source)
          VALUES(%s,%s,%s,%s,'manual')""", (f['tenant'], new_id(), route['channel_id'], route['conversation_id']))

    ticket, = support.listing(actor(f, VIEWER))['tickets']
    assert ticket['dialog_companies'] == [{'name': 'Group', 'active': True}]
    with f['connect']() as conn, conn.cursor() as cur:
        tenant, _, policy = access(cur, actor(f, VIEWER), 'dialogs')
        with pytest.raises(TenantLinearError):
            assert_route(cur, tenant, policy, 'connect', route['conversation_id'],
                         route['channel_id'], route['lead_id'])
    with f['connect']() as conn, conn.cursor() as cur:
        cur.execute("UPDATE saas_tenant_members SET permissions=permissions - 'operator_api' "
                    'WHERE tenant_id=%s AND telegram_id=%s', (f['tenant'], VIEWER))
    ticket, = support.listing(actor(f, VIEWER))['tickets']
    assert ticket.get('dialog_companies', []) == []
    assert not f['calls']


def test_case_company_details_require_both_grants_and_exact_case(fixture, monkeypatch):
    f = fixture
    route, other = f['routes']['first'], f['routes']['other']
    case_id, other_id = new_id(), new_id()
    with f['connect']() as conn, conn.cursor() as cur:
        cur.execute("UPDATE saas_tenant_members SET permissions=permissions || '[\"support\",\"operator_api\"]'::jsonb "
                    'WHERE tenant_id=%s AND telegram_id=%s', (f['tenant'], VIEWER))
        grants = {'support': {'view': 'all', 'update': 'none'}, 'dialogs': {'view': 'self', 'update': 'none'}}
        cur.execute("""UPDATE saas_tenant_workflow_policies
          SET value=jsonb_set(value,ARRAY[%s,'access_scopes'],%s::jsonb)
          WHERE tenant_id=%s AND policy_key='members'""", (str(VIEWER), json.dumps(grants), f['tenant']))
        for ident, chat in ((case_id, route), (other_id, other)):
            cur.execute("""INSERT INTO saas_support_tickets(tenant_id,id,channel_id,conversation_id,source)
              VALUES(%s,%s,%s,%s,'manual')""", (f['tenant'], ident, chat['channel_id'], chat['conversation_id']))
    profile = actor(f, VIEWER)
    data = company_sets.case_endpoint(profile, **route, case_id=case_id)['company_set']
    assert data['can_manage'] is False
    company = ids(data)['Akul']
    result = links.lookup_profile(profile, **route, case_id=case_id, company_set=True, expected_company_id=company)
    assert result['state'] == 'available' and result['balance'] == 11
    assert not any(result['actions'].values())
    second = ids(data)['Zooplaza']
    second_result = links.lookup_profile(profile, **route, case_id=case_id, company_set=True, expected_company_id=second)
    assert second_result['balance'] == 22 and not any(second_result['actions'].values())
    section = links.lookup_section(profile, **route, case_id=case_id, company_set=True,
                                   expected_company_id=company, section='company_tasks')
    assert section['rows'] == [['Akul']]
    with pytest.raises(operator.OperatorError):
        company_sets.case_endpoint(profile, **route, case_id=other_id)
    with pytest.raises(operator.OperatorError):
        links.lookup_profile(profile, **route, case_id=other_id, company_set=True, expected_company_id=company)
    async def http_checks():
        app = web.Application()
        app.router.add_route('*', PATH, dialog_company_handler(lambda _: profile, ORIGIN, logging.getLogger(__name__)))
        async with TestClient(TestServer(app)) as client:
            identity = {'expected_tenant_id': f['tenant'], 'expected_user_id': str(VIEWER)}
            response = await client.get(PATH, params={**route, **identity, 'company_set': '1', 'case_id': case_id})
            assert response.status == 200, await response.text()
            payload = {**route, **identity, 'company_set': True, 'case_id': case_id,
                       'action': 'company_profile', 'expected_company_id': company}
            response = await client.post(PATH, json=payload, headers={'Origin': ORIGIN})
            assert response.status == 200, await response.text()
            assert not any((await response.json())['company_profile']['actions'].values())
            payload['action'] = 'select_company'
            response = await client.post(PATH, json=payload, headers={'Origin': ORIGIN})
            assert response.status in (400, 403), await response.text()
    asyncio.run(http_checks())
    with f['connect']() as conn, conn.cursor() as cur:
        cur.execute("""UPDATE saas_tenant_workflow_policies
          SET value=jsonb_set(value,ARRAY[%s,'access_scopes','support','view'],'\"self\"')
          WHERE tenant_id=%s AND policy_key='members'""", (str(VIEWER), f['tenant']))
    with pytest.raises(operator.OperatorError):
        company_sets.case_endpoint(profile, **route, case_id=case_id)
    with f['connect']() as conn, conn.cursor() as cur:
        cur.execute("""UPDATE saas_tenant_workflow_policies
          SET value=jsonb_set(value,ARRAY[%s,'access_scopes','support','view'],'\"all\"')
          WHERE tenant_id=%s AND policy_key='members'""", (str(VIEWER), f['tenant']))
    original_request = operator._request_operator
    def revoke_during_read(*args, **kwargs):
        with f['connect']() as conn, conn.cursor() as cur:
            cur.execute("UPDATE saas_tenant_members SET permissions=permissions - 'operator_api' "
                        'WHERE tenant_id=%s AND telegram_id=%s', (f['tenant'], VIEWER))
        return original_request(*args, **kwargs)
    monkeypatch.setattr(operator, '_request_operator', revoke_during_read)
    with pytest.raises(operator.OperatorError):
        links.lookup_profile(profile, **route, case_id=case_id, company_set=True, expected_company_id=company)
    with f['connect']() as conn, conn.cursor() as cur:
        cur.execute("UPDATE saas_tenant_members SET permissions=permissions - 'operator_api' "
                    'WHERE tenant_id=%s AND telegram_id=%s', (f['tenant'], VIEWER))
    with pytest.raises(operator.OperatorError):
        company_sets.case_endpoint(profile, **route, case_id=case_id)
    with pytest.raises(operator.OperatorError):
        links.lookup_profile(profile, **route, case_id=case_id, company_set=True, expected_company_id=company)


def test_list_uses_the_panel_choice_and_batches_the_page(fixture):
    from tenant_operator_dialogs import listing

    f = fixture
    with f['connect']() as conn, conn.cursor() as cur:
        overlay = connect_chat(cur, f['tenant'], '994500000121@s.whatsapp.net')
        second_group = connect_chat(cur, f['tenant'], f['routes']['group']['conversation_id'], kind='group')
        fanu = connect_chat(cur, f['tenant'], '994500000122@s.whatsapp.net')
        save(cur, f['tenant'], OWNER, route_key(fanu), None, 'fanu', GENERATION, f['instance'])
        save(cur, f['tenant'], OWNER, route_key(second_group), None, 'Other group', GENERATION, f['instance'])
    f['routes']['overlay'] = overlay

    def labels(user=OWNER, **options):
        return {row['lead_id']: row.get('dialog_company_name')
                for row in listing(actor(f, user), lifecycle='all', **options)['dialogs']}

    first = f['routes']['first']['lead_id']
    related = f['routes']['new']['lead_id']
    other = fanu['lead_id']
    group = f['routes']['group']['lead_id']
    assert labels()[first] == 'Akul'
    assert labels()[related] is None
    assert labels()[other] == 'fanu'
    group_labels = labels()
    assert group_labels.get(group) is None and group_labels.get(second_group['lead_id']) is None
    assert labels(channel='connect:'+f['routes']['group']['channel_id'])[group] is None
    group_company = ids(companies(f, 'group'))['Group']
    companies(f, 'group', action='select_company', company_id=group_company)
    assert labels(channel='connect:'+second_group['channel_id'])[second_group['lead_id']] == 'Group'

    available = ids(companies(f, 'first'))
    companies(f, 'first', action='select_company', company_id=available['Zooplaza'])
    assert labels(VIEWER)[first] == 'Zooplaza'
    assert labels()[related] == 'Zooplaza'
    with pytest.raises(operator.OperatorError) as forbidden:
        companies(f, 'new', VIEWER, action='select_company', company_id=available['Akul'])
    assert forbidden.value.status == 403
    assert labels()[first] == labels(VIEWER)[first] == labels()[related] == 'Zooplaza'
    companies(f, 'new', EMPLOYEE, action='select_company', company_id=available['Akul'])
    assert labels()[first] == labels(VIEWER)[first] == labels()[related] == 'Akul'

    chooser.chooser(actor(f), **overlay, term='glamourcosmetics', choice=True, company_set=True)
    assert labels()[overlay['lead_id']] == 'glamourcosmetics'
    with f['connect']() as conn, conn.cursor() as cur:
        class CountingCursor:
            count = 0

            def execute(self, statement, params):
                self.count += 1
                cur.execute(statement, params)

            def __getattr__(self, name):
                return getattr(cur, name)

        cursor = CountingCursor()
        routes = {route_key(f['routes'][key]) for key in ('first', 'second', 'new', 'other', 'overlay', 'group')}
        company_sets.active_list_companies(cursor, f['tenant'], {route_key(overlay)}, chooser=True)
        single = cursor.count
        cursor.count = 0
        company_sets.active_list_companies(cursor, f['tenant'], routes, chooser=True)
        assert cursor.count == single

    api_calls = list(f['calls'])
    assert remove(f, 'overlay', 'glamourcosmetics')['active_company_id'] is None
    assert labels()[overlay['lead_id']] is None
    assert labels()[other] == 'fanu'
    assert f['calls'] == api_calls


def test_company_switch_wakes_colleague_with_unchanged_message_revision(fixture, monkeypatch):
    from tenant_dialog_message_revision import read_revision
    import tenant_dialog_message_revision as revisions
    from tenant_operator_api import GroupWorkUpdates, handler as operator_handler
    from tenant_operator_dialogs import listing

    f = fixture
    monkeypatch.setattr(revisions, '_connect', f['connect'])
    initial = listing(actor(f), lifecycle='all', include_message_revision=True)
    assert initial['company_revision'] == '0'
    route = f['routes']['first']
    new_choice = ids(companies(f, 'first'))['Zooplaza']

    async def scenario():
        sleeping = asyncio.Event()

        class ObservedUpdates(GroupWorkUpdates):
            async def read(self, profile, conversation, known_revision, fetch, **kwargs):
                async def read_and_signal():
                    result = await fetch()
                    sleeping.set()
                    return result
                return await super().read(profile, conversation, known_revision, read_and_signal, **kwargs)

        updates = ObservedUpdates(timeout=12)
        app = web.Application()
        def member(request):
            return actor(f, int(request.headers.get('X-Test-Actor', OWNER)))
        logger = logging.getLogger(__name__)
        app.router.add_get('/updates', operator_handler(member, ORIGIN, logger, 'message_updates',
                                                         message_updates=updates))
        app.router.add_post(PATH, dialog_company_handler(member, ORIGIN, logger, message_updates=updates))
        async with TestClient(TestServer(app)) as client:
            query = {'expected_tenant_id': f['tenant'], 'expected_user_id': str(OWNER),
                     'revision': initial['message_revision'], 'company_revision': initial['company_revision']}
            pending = asyncio.create_task(client.get('/updates', params=query))
            await asyncio.wait_for(sleeping.wait(), 6)
            assert not pending.done(), 'the owner already has an open update wait'
            payload = {**route, 'expected_tenant_id': f['tenant'], 'expected_user_id': str(EMPLOYEE),
                       'company_set': True, 'action': 'select_company', 'company_id': new_choice}
            response = await client.post(PATH, json=payload,
                headers={'Origin': ORIGIN, 'X-Test-Actor': str(EMPLOYEE)})
            assert response.status == 200, await response.text()
            response = await asyncio.wait_for(pending, 5)
            assert response.status == 200
            update = (await response.json())['result']
            assert update['revision'] == initial['message_revision']
            assert update['company_revision'] != initial['company_revision']
            assert update == read_revision(actor(f), include_company=True)
            assert companies(f, 'first')['active_company_id'] == new_choice

    asyncio.run(scenario())


def test_exact_phone_union_is_lazy_and_choice_is_shared(fixture, monkeypatch):
    f = fixture
    first, second, third = (companies(f, name) for name in ('first', 'second', 'new'))
    available = ids(first)
    assert available.keys() == {'Akul', 'Zooplaza'}
    assert ids(second) == ids(third) == available
    assert [first['active_company_id'], second['active_company_id'], third['active_company_id']] == [
        available['Akul'], available['Zooplaza'], None]
    with f['connect']() as conn, conn.cursor() as cur:
        cur.execute('SELECT count(*) AS count FROM saas_dialog_company_active WHERE tenant_id=%s', (f['tenant'],))
        assert cur.fetchone()['count'] == 0
    assert f['calls'] == []

    assert companies(f, 'first', action='select_company', company_id=available['Zooplaza'])[
        'active_company_id'] == available['Zooplaza']
    assert companies(f, 'first', EMPLOYEE)['active_company_id'] == available['Zooplaza']
    companies(f, 'new', EMPLOYEE, action='select_company', company_id=available['Akul'])
    assert companies(f, 'first')['active_company_id'] == available['Akul']
    assert companies(f, 'new', EMPLOYEE)['active_company_id'] == available['Akul']
    assert companies(f, 'new')['active_company_id'] == available['Akul']
    viewer = companies(f, 'first', VIEWER)
    assert ids(viewer) == available and not viewer['can_manage']
    with pytest.raises(operator.OperatorError) as denied:
        companies(f, 'first', VIEWER, action='remove_company', company_id=available['Akul'],
                  revision=first['companies'][0]['revision'])
    assert denied.value.status == 403

    for name, expected in [('unknown', 'Local'), ('group', 'Group'), ('other', 'Other')]:
        assert list(ids(companies(f, name))) == [expected]
    assert set(ids(companies(f, 'kommo'))) == {'Kommo company'}
    with pytest.raises(operator.OperatorError):
        endpoint(actor(f), **f['routes']['foreign'])
    monkeypatch.setenv('BEINSYSTEMS_OPERATOR_TENANT_ID', f['foreign'])
    foreign = endpoint(actor(f, tenant=f['foreign']), **f['routes']['foreign'])['company_set']
    assert list(ids(foreign)) == ['Foreign']
    monkeypatch.setenv('BEINSYSTEMS_OPERATOR_TENANT_ID', f['tenant'])

    chooser.chooser(actor(f), **f['routes']['unknown'], term='Before confirmation', choice=True, company_set=True)
    chooser.chooser(actor(f), **f['routes']['group'], term='Group only', choice=True, company_set=True)
    assert set(ids(companies(f, 'unknown'))) == {'Local', 'Before confirmation'}
    assert set(ids(companies(f, 'group'))) == {'Group', 'Group only'}
    assert set(ids(companies(f, 'first'))) == {'Akul', 'Zooplaza'}
    # The exact route's latest choice only takes over once its phone is proved.
    selected = ids(companies(f, 'unknown'))['Before confirmation']
    companies(f, 'unknown', action='select_company', company_id=selected)
    assert companies(f, 'first')['active_company_id'] == available['Akul']
    with f['connect']() as conn, conn.cursor() as cur:
        confirm_phone(cur, f['tenant'], f['routes']['unknown'])
    newly_proved = companies(f, 'unknown')
    assert set(ids(newly_proved)) == {'Akul', 'Zooplaza', 'Local', 'Before confirmation'}
    assert newly_proved['active_company_id'] == companies(f, 'first')['active_company_id'] == selected
    assert set(ids(remove(f, 'group', 'Group only'))) == {'Group'}
    assert ids(companies(f, 'first')) == ids(newly_proved)
    with f['connect']() as conn, conn.cursor() as cur:
        confirm_phone(cur, f['tenant'], f['routes']['kommo'])
        confirm_phone(cur, f['tenant'], f['routes']['second'], phone='44205550124')
    # The manually confirmed Kommo route joins. Contradictory evidence keeps
    # the second WhatsApp route independent until its identity is resolved.
    assert ids(companies(f, 'first')).keys() == {'Akul', 'Local', 'Before confirmation', 'Kommo company'}
    assert ids(companies(f, 'kommo')) == ids(companies(f, 'first'))
    assert ids(companies(f, 'second')).keys() == {'Zooplaza'}


def test_source_default_does_not_turn_into_a_shared_selection_when_links_change(fixture):
    f = fixture
    second = companies(f, 'second')
    zooplaza = ids(second)['Zooplaza']
    assert second['active_company_id'] == zooplaza

    added = chooser.chooser(actor(f), **f['routes']['first'], term='Another company',
                            choice=True, company_set=True)['company_set']
    assert set(ids(added)) == {'Akul', 'Zooplaza', 'Another company'}
    assert added['active_company_id'] is None
    assert companies(f, 'second')['active_company_id'] == zooplaza

    assert remove(f, 'second', 'Zooplaza')['active_company_id'] is None
    with f['connect']() as conn, conn.cursor() as cur:
        cur.execute('SELECT count(*) AS count FROM saas_dialog_company_active WHERE tenant_id=%s', (f['tenant'],))
        assert cur.fetchone()['count'] == 0


def test_legacy_choices_without_timestamps_require_agreement(fixture):
    f = fixture
    known = ids(companies(f, 'first'))
    key = route_subject(route_key(f['routes']['first']))
    with f['connect']() as conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO saas_dialog_company_choices(tenant_id, actor_id, route, company_id)
          VALUES(%s,%s,%s,%s)""", (f['tenant'], OWNER, key, known['Akul']))
    assert companies(f, 'second', EMPLOYEE)['active_company_id'] == known['Akul']
    with f['connect']() as conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO saas_dialog_company_choices(tenant_id, actor_id, route, company_id)
          VALUES(%s,%s,%s,%s)""", (f['tenant'], EMPLOYEE, key, known['Zooplaza']))
    assert companies(f, 'first')['active_company_id'] is None
    assert companies(f, 'second', EMPLOYEE)['active_company_id'] is None
    companies(f, 'first', EMPLOYEE, action='select_company', company_id=known['Zooplaza'])
    assert companies(f, 'second')['active_company_id'] == known['Zooplaza']
    assert remove(f, 'first', 'Zooplaza')['active_company_id'] == known['Akul']
    assert remove(f, 'second', 'Akul')['active_company_id'] is None



def test_concurrent_add_and_remove_preserve_other_actor_changes(fixture):
    f = fixture
    barrier = Barrier(2, timeout=10)

    def add(route, account, user):
        barrier.wait()
        return chooser.chooser(actor(f, user), **f['routes'][route], term=account,
                               choice=True, company_set=True)

    with ThreadPoolExecutor(2) as workers:
        left = workers.submit(add, 'first', 'Company C', OWNER)
        right = workers.submit(add, 'second', 'Company D', EMPLOYEE)
        assert left.result(15)['company_set'] and right.result(15)['company_set']
    before = companies(f, 'first')
    available = ids(before)
    assert set(available) == {'Akul', 'Zooplaza', 'Company C', 'Company D'}
    saved = next(c for c in before['companies'] if c['name'] == 'Akul')
    with f['connect']() as conn, conn.cursor() as cur:
        original = row(cur, f['tenant'], route_key(f['routes']['first']))
        cur.execute("SELECT id,body FROM saas_crm_messages WHERE tenant_id=%s ORDER BY id", (f['tenant'],))
        history = cur.fetchall()
        cur.execute("""SELECT id FROM saas_crm_native_companies WHERE tenant_id=%s ORDER BY id""", (f['tenant'],))
        catalogue = cur.fetchall()

    def detach():
        barrier.wait()
        return remove(f, 'first', 'Akul')

    with ThreadPoolExecutor(2) as workers:
        removing = workers.submit(detach)
        adding = workers.submit(add, 'second', 'Company E', EMPLOYEE)
        assert removing.result(15) and adding.result(15)
    assert ids(companies(f, 'first')) == ids(companies(f, 'second'))
    assert set(ids(companies(f, 'second'))) == {'Zooplaza', 'Company C', 'Company D', 'Company E'}
    with f['connect']() as conn, conn.cursor() as cur:
        route = route_key(f['routes']['first'])
        assert row(cur, f['tenant'], route) is None
        cur.execute("SELECT id,body FROM saas_crm_messages WHERE tenant_id=%s ORDER BY id", (f['tenant'],))
        assert history == cur.fetchall()
        cur.execute("""SELECT id FROM saas_crm_native_companies WHERE tenant_id=%s AND name<>'Company E'
          ORDER BY id""", (f['tenant'],))
        assert catalogue == cur.fetchall()
        # Simulate a legacy sync restoring a previously confirmed exact row.
        save(cur, f['tenant'], OWNER, route, None, original['account'], GENERATION, f['instance'])
        resynced = row(cur, f['tenant'], route)
    assert 'Akul' not in ids(companies(f, 'first'))
    assert 'Akul' not in ids(companies(f, 'second'))
    with pytest.raises(operator.OperatorError) as removed:
        links._snapshot(actor(f), route, resynced['id'], owner_read=True)
    assert removed.value.status == 409
    chooser.chooser(actor(f), **f['routes']['second'], term='Akul', choice=True, company_set=True)
    with pytest.raises(operator.OperatorError) as stale:
        companies(f, 'first', action='remove_company', company_id=saved['id'], revision=saved['revision'])
    assert stale.value.status == 409
    assert ids(companies(f, 'first'))['Akul'] == saved['id']


def test_native_company_path_uses_the_saved_uuid_and_tombstone(fixture, monkeypatch):
    f = fixture
    monkeypatch.delenv('BEINSYSTEMS_DIALOG_OPERATOR_CHOOSER_ENABLED')
    ident = new_id()
    with f['connect']() as conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO saas_crm_native_companies(id,tenant_id,name)
          VALUES(%s,%s,'Native Company')""", (ident, f['tenant']))
    assert endpoint(actor(f), **f['routes']['first'], action='search_companies', search='native') == {
        'companies': [{'id': ident, 'name': 'Native Company'}]}
    companies(f, 'first', action='add_crm_company', company_id=ident)
    assert companies(f, 'second')['active_company_id'] == ident
    assert remove(f, 'second', 'Native Company')['companies'] == []
    with f['connect']() as conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO saas_beinsystems_operator_dialog_company_bindings
          (tenant_id,channel_id,conversation_id,company_id,created_by,updated_by)
          VALUES(%s,%s,%s,%s,%s,%s)""", (f['tenant'], f['routes']['first']['channel_id'],
                                       f['routes']['first']['conversation_id'], ident, OWNER, OWNER))
    assert companies(f, 'first')['companies'] == []
    assert companies(f, 'second')['companies'] == []


@pytest.mark.parametrize('release_on_timeout', [True, False], ids=['transient_lock', 'held_lock'])
def test_http_company_list_retries_lock_with_a_limit(fixture, monkeypatch, release_on_timeout):
    f = fixture
    route = f['routes']['group']
    chooser.chooser(actor(f), **route, term='Group only', choice=True, company_set=True)
    selected = ids(companies(f, 'group'))['Group only']
    companies(f, 'group', action='select_company', company_id=selected)
    attempts = []
    params = {**route, 'expected_tenant_id': f['tenant'], 'expected_user_id': str(OWNER), 'company_set': '1'}

    async def scenario():
        app = web.Application()
        app.router.add_get(PATH, dialog_company_handler(lambda _: actor(f), ORIGIN, logging.getLogger(__name__)))
        with f['connect']() as blocker:
            async with TestClient(TestServer(app)) as client:
                def read(*args, **kwargs):
                    try:
                        result = endpoint(*args, **kwargs)
                    except LockNotAvailable:
                        attempts.append('locked')
                        if release_on_timeout:
                            blocker.rollback()
                        raise
                    attempts.append('read')
                    return result

                monkeypatch.setattr(company_sets, 'endpoint', read)
                with blocker.cursor() as cur:
                    company_sets._lock(cur, f['tenant'], route_subject(route_key(route)), write=True)
                response = await client.get(PATH, params=params)
                result = await response.json()
                if not release_on_timeout:
                    assert response.status == 409, result
                    assert attempts == ['locked'] * 3
                    assert 'company_set' not in result
                    return
                assert response.status == 200, result
                assert attempts == ['locked', 'read']
                assert result['company_set']['active_company_id'] == selected
                assert set(ids(result['company_set'])) == {'Group', 'Group only'}

    asyncio.run(scenario())


def test_http_profile_sections_and_writes_stay_with_exact_active_company(fixture):
    f = fixture

    async def scenario():
        member = lambda request: actor(f, int(request.headers.get('X-Test-Member', OWNER)))
        logger = logging.getLogger(__name__)
        app = web.Application()
        app.router.add_get(PATH, dialog_company_handler(member, ORIGIN, logger))
        app.router.add_post(PATH, dialog_company_handler(member, ORIGIN, logger))
        app.router.add_post(PATH+'/action', dialog_company_action_handler(member, ORIGIN, logger))
        app.router.add_post(PATH+'/public-link', dialog_company_public_link_handler(member, ORIGIN, logger))
        async with TestClient(TestServer(app)) as client:
            route = f['routes']['first']

            async def post(data, *, status=200, path=PATH, user=OWNER, exact=route):
                headers = {'Origin': ORIGIN, 'X-Test-Member': str(user)}
                payload = {**exact, 'expected_tenant_id': f['tenant'], 'expected_user_id': str(user),
                           'company_set': True, **data}
                response = await client.post(path, json=payload, headers=headers)
                result = await response.json()
                assert response.status == status, result
                return result

            response = await client.get(PATH, params={**route, 'expected_tenant_id': f['tenant'],
                'expected_user_id': str(OWNER), 'company_set': '1'})
            assert response.status == 200
            available = ids((await response.json())['company_set'])
            akul, zoo = available['Akul'], available['Zooplaza']
            assert akul == operator_company(f['tenant'], 'Akul', GENERATION, f['instance']).id
            credit = {'amount': '1.20', 'info': 'Test amount'}
            task = {'title': 'Test task', 'description': 'Synthetic only', 'project': 'Akul Admin', 'priority': 3}
            await post({'action': 'select_company', 'company_id': akul})
            initial = (await post({'action': 'company_profile', 'expected_company_id': akul}))['company_profile']
            assert initial['balance'] == 11
            await post({'action': 'select_company', 'company_id': zoo}, user=EMPLOYEE)
            result = (await post({'action': 'company_profile', 'expected_company_id': zoo}))['company_profile']
            assert result['balance'] == 22 and result['task_options']['account'] == 'Zooplaza'
            for key in ('tasks', 'history', 'modules'):
                data = await post({'action': 'company_'+key, 'expected_company_id': zoo})
                assert data['company_section'] == {'state': 'available', 'rows': [['Zooplaza']]}
            assert (await post({'expected_company_id': zoo}, path=PATH+'/public-link'))['public_link'] == {
                'state': 'available', 'url': 'https://1000.az/Zoo002'}
            assert (await post({'expected_company_id': zoo, 'action': 'copy_customer_link'},
                               path=PATH+'/public-link'))['public_link']['url'] == 'https://1000.az/Zoo002'
            assert ('issue_link', {'account': 'Zooplaza'}) in f['calls']

            async def write(kind, fields, *, company=zoo, token=result['action_binding'], status=200, user=OWNER):
                return await post({'kind': kind, 'fields': fields, 'expected_company_id': company,
                    'expected_binding': token, 'request_id': new_id()}, status=status, path=PATH+'/action', user=user)

            await write('credit', credit, company=akul, token=initial['action_binding'], status=409)
            for kind, fields in [('credit', credit), ('task', task)]:
                assert (await write(kind, fields))['state'] == 'done'
            writes = [(name, payload['account']) for name, payload in f['calls'] if name in {'task', 'credit'}]
            assert writes == [('credit', 'Zooplaza'), ('task', 'Zooplaza')]
            await post({'action': 'company_profile', 'expected_company_id': akul}, status=409)
            await post({'action': 'select_company', 'company_id': zoo}, user=EMPLOYEE)
            employee = (await post({'action': 'company_profile', 'expected_company_id': zoo},
                                   user=EMPLOYEE))['company_profile']
            with f['connect']() as conn, conn.cursor() as cur:
                # Grant read-only Operator details while revoking write capability.
                cur.execute("""UPDATE saas_tenant_members SET permissions='["dialogs","operator_data"]'
                  WHERE tenant_id=%s AND telegram_id=%s""", (f['tenant'], EMPLOYEE))
            await write('task', task, token=employee['action_binding'], status=403, user=EMPLOYEE)
            after_revoke = (await post({'action': 'company_profile', 'expected_company_id': zoo},
                                   user=EMPLOYEE))['company_profile']
            assert after_revoke['actions'] == {'task': False, 'credit': False}
            assert 'action_binding' not in after_revoke
            assert (await asyncio.to_thread(remove, f, 'second', 'Zooplaza'))['active_company_id'] == akul
            await write('credit', credit, status=409)
            await asyncio.to_thread(chooser.chooser, actor(f), **route, term='Zooplaza',
                                    choice=True, company_set=True)
            await post({'action': 'select_company', 'company_id': zoo})
            await write('credit', credit, status=409)
            assert [(name, payload['account']) for name, payload in f['calls'] if name in {'task', 'credit'}] == writes
    asyncio.run(scenario())


def test_dialog_case_progress_is_exact_and_read_only(fixture, monkeypatch):
    from tenant_support_dialog_progress import read_progress
    from tenant_support_inbox_store import ensure_schema
    import tenant_support_inbox_store as store
    from tenant_linear_policy import TenantLinearError

    f=fixture
    monkeypatch.setattr(store,'_connect',f['connect'])
    route=f['routes']['first']
    ticket,other=new_id(),new_id()
    with f['connect']() as conn, conn.cursor() as cur:
        ensure_schema(conn)
        for case_id,status in ((ticket,'in_progress'),(other,'resolved')):
            cur.execute("""INSERT INTO saas_support_tickets
              (tenant_id,id,channel_id,conversation_id,status,source,reason,description)
              VALUES(%s,%s,%s,%s,%s,'manual','fixture','Never included in progress')""",
              (f['tenant'],case_id,route['channel_id'],route['conversation_id'],status))
        store._audit(cur,f['tenant'],OWNER,'support_update','support_ticket',ticket,
                     {'status':'in_progress','case_progress_take':True,'description':'Private audit data'})
    def progress(case_id,key='first',user=OWNER):
        row=f['routes'][key]
        return read_progress(actor(f,user),case_id,row['channel_id'],row['conversation_id'],row['lead_id'])
    result=progress(ticket)
    assert result['status']=='in_progress'
    assert [event['kind'] for event in result['events']]==['created','taken']
    assert result['events'][1]['actor']=='Owner'
    assert 'Private' not in repr(result) and 'Never included' not in repr(result)
    assert [event['kind'] for event in progress(other)['events']]==['created']
    with pytest.raises(TenantLinearError):
        progress(ticket,'new')
    with pytest.raises(TenantLinearError):
        progress(ticket,user=VIEWER)


def test_active_operator_pick_commits_canonical_link_and_rolls_back_conflict(fixture):
    f = fixture
    account = 'New catalogue account'
    for name in ('first', 'second'):
        result = chooser.chooser(actor(f), **f['routes'][name], term=account,
                                 choice=True, company_set=True)
        assert account in ids(result['company_set'])
    with f['connect']() as conn, conn.cursor() as cur:
        cur.execute("""SELECT c.id,c.work_started_on::text AS started
          FROM saas_crm_native_companies c JOIN saas_beinsystems_operator_links l
            ON c.tenant_id=l.tenant_id AND c.id=l.local_entity_id
          WHERE l.tenant_id=%s AND l.connection_instance_id=%s AND l.connection_generation=%s
            AND l.external_id=%s AND l.revoked_at IS NULL""", (f['tenant'],f['instance'],GENERATION,account))
        company, = cur.fetchall()
        assert company['started'] == '2025-02-10'
        cur.execute("SELECT count(*) AS n FROM saas_crm_native_companies WHERE tenant_id=%s AND name=%s",
                    (f['tenant'],account))
        assert cur.fetchone()['n'] == 1
        cur.execute("""INSERT INTO saas_crm_native_companies(id,tenant_id,name) VALUES(%s,%s,'Existing name')""",
                    (new_id(), f['tenant']))
    for route in ('first', 'second'):
        assert account in ids(companies(f, route))
    before = companies(f, 'first')
    with pytest.raises(operator.OperatorError, match='Нужна ручная проверка') as conflict:
        chooser.chooser(actor(f), **f['routes']['first'], term='Existing name', choice=True, company_set=True)
    assert conflict.value.status == 409
    assert companies(f, 'first') == before


def test_operator_start_date_preview_reads_credentials_in_read_only_transaction(fixture, monkeypatch):
    from tenant_operator_company_date_backfill import run

    f = fixture
    account = 'Preview Operator start date'
    chooser.chooser(actor(f), **f['routes']['first'], term=account, choice=True, company_set=True)
    catalogue_calls = []

    def account_list(endpoint_name, data, **credentials):
        assert endpoint_name == 'accounts'
        catalogue_calls.append(data)
        assert credentials['first_batch_accounts'] is True
        return {'status': 'success', 'data': [{'account': account, 'registermoment': '2025-02-10 09:40:56'}]}

    monkeypatch.setattr(operator, '_request_operator', account_list)
    report = run(f['tenant'], OWNER)
    assert catalogue_calls == [{'search': '', 'limit': operator.ACCOUNTS_REQUEST_LIMIT}]
    assert report['confirmed_companies'] == 1
    assert report['eligible'] == 1

    with f['connect']() as conn, conn.cursor() as cur:
        cur.execute("""SELECT work_started_on,work_started_on_set FROM saas_crm_native_companies
          WHERE tenant_id=%s AND name=%s""", (f['tenant'], account))
        assert cur.fetchone() == {'work_started_on': None, 'work_started_on_set': False}
