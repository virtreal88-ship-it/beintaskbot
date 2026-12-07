"""PostgreSQL coverage for lazy dialogue/deal CRM relationship reads.

When BEINTASKBOT_TEST_POSTGRES_DSN points to a disposable localhost PostgreSQL 17+,
the imported fixture creates and drops an isolated database. Otherwise these cases
run against the isolated PGlite fixture. Providers are not called.
"""
import json
import os
import uuid

import pytest

from test_connect_channel_multiprocess import database
from test_tenant_support_inbox import A, PROFILE
from tenant_deal_dialogs import linked_dialogs
from tenant_linear_policy import TenantLinearError


@pytest.fixture(scope='module')
def pglite_database():
    from test_tenant_support_inbox import Database, schema, platform_schema, chat_schema, dialog_consultations
    db=Database()
    platform_schema._schema_ready=False
    schema._ready=False
    chat_schema._ready=False
    schema.ensure_schema(db)
    chat_schema.ensure_schema(db)
    dialog_consultations.schema(db)
    yield db
    db.process.stdin.close()
    db.process.wait(timeout=10)
    platform_schema._schema_ready=False
    schema._ready=False
    chat_schema._ready=False


def _id():
    return str(uuid.uuid4())


@pytest.fixture
def crm_db(request, monkeypatch):
    import tenant_ai_agents_schema
    import tenant_chat_ai_schema
    import tenant_connect_transport
    import tenant_dialog_lifecycle
    import tenant_platform_schema
    import tenant_beinsystems_operator_schema
    import tenant_operator_dialogs
    import tenant_platform_core
    import tenant_crm_native_deals
    import tenant_deal_dialogs
    import tenant_dialog_crm_relations as crm

    db = request.getfixturevalue('database' if os.environ.get('BEINTASKBOT_TEST_POSTGRES_DSN') else 'pglite_database')
    tenant_platform_schema._schema_ready = False
    tenant_ai_agents_schema._ready = False
    tenant_chat_ai_schema._ready = False
    tenant_platform_schema._ensure_schema(db)
    tenant_ai_agents_schema.ensure_schema(db)
    tenant_chat_ai_schema.ensure_schema(db)
    tenant_connect_transport._schema(db)
    with db.cursor() as cur:
        tenant_dialog_lifecycle.migrate(cur)
        tenant_beinsystems_operator_schema.migrate_operator_identity_links(cur)
    db.commit()

    tenant = _id()
    channel = _id()
    actor = 810011
    db.execute("""INSERT INTO saas_tenants(id,slug,name,status,owner_telegram_id)
        VALUES(%s::uuid,%s,'CRM relations test','active',%s)""", (tenant, 'crm-rel-' + uuid.uuid4().hex, actor))
    db.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
        VALUES(%s::uuid,%s,'owner','CRM Test Owner','[]'::jsonb)""", (tenant, actor))
    db.execute("""INSERT INTO saas_connect_channels(tenant_id,connect_channel_id,name)
        VALUES(%s::uuid,%s::uuid,'WhatsApp')""", (tenant, channel))
    db.commit()

    monkeypatch.setenv('BEINSYSTEMS_OPERATOR_TENANT_ID', tenant)
    monkeypatch.setattr(crm, '_connect', lambda: db)
    monkeypatch.setattr(tenant_operator_dialogs, '_connect', lambda: db)
    monkeypatch.setattr(tenant_platform_core, '_connect', lambda: db)
    monkeypatch.setattr(tenant_crm_native_deals, '_connect', lambda: db)
    monkeypatch.setattr(tenant_deal_dialogs, '_connect', lambda: db)
    profile = {'tenant_id': tenant, 'telegram_id': actor}
    yield {'db': db, 'tenant': tenant, 'channel': channel, 'actor': actor,
           'profile': profile, 'crm': crm}
    db.rollback()


def _dialog(f, conversation, lead, *, kind='contact', phone='', identity=''):
    db, tenant, channel = f['db'], f['tenant'], f['channel']
    db.execute("""INSERT INTO saas_connect_conversations
        (tenant_id,connect_channel_id,conversation_id,lead_id,contact_name,phone,conversation_kind,last_message_at)
        VALUES(%s::uuid,%s::uuid,%s,%s,'Synthetic client',%s,%s,now())""",
        (tenant, channel, conversation, lead, phone, kind))
    if identity:
        db.execute("""INSERT INTO saas_connect_direct_identities
            (tenant_id,connect_channel_id,identity_key,canonical_conversation_id)
            VALUES(%s::uuid,%s::uuid,%s,%s)""", (tenant, channel, identity, conversation))
    db.commit()
    return {'provider': 'connect', 'lead_id': lead, 'channel_id': channel,
            'conversation_id': conversation}


def _company(f, name, phone=''):
    ident = _id()
    f['db'].execute("""INSERT INTO saas_crm_native_companies
        (id,tenant_id,name,phone,responsible_id,access_responsible_id)
        VALUES(%s::uuid,%s::uuid,%s,%s,%s,%s)""",
        (ident, f['tenant'], name, phone, f['actor'], f['actor']))
    f['db'].commit()
    return ident


def _contact(f, name, phone, company=None):
    ident = _id()
    f['db'].execute("""INSERT INTO saas_crm_native_contacts
        (id,tenant_id,display_name,phone,company_id,access_responsible_id)
        VALUES(%s::uuid,%s::uuid,%s,%s,%s::uuid,%s)""",
        (ident, f['tenant'], name, phone, company, f['actor']))
    f['db'].commit()
    return ident


def _pipeline(f):
    db, tenant = f['db'], f['tenant']
    pipeline = 'crm-relations'
    db.execute("INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name) VALUES(%s::uuid,%s,'CRM relations')", (tenant, pipeline))
    db.execute("""INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name)
        VALUES(%s::uuid,%s,'new','New')""", (tenant, pipeline))
    db.commit()
    return pipeline


def _deal(f, title, contact=None, company=None, phone=''):
    ident, pipeline = _id(), _pipeline(f)
    f['db'].execute("""INSERT INTO saas_crm_native_deals
        (id,tenant_id,title,pipeline_id,stage_id,contact_id,company_id,responsible_id,
         access_responsible_id,dialog_phone)
        VALUES(%s::uuid,%s::uuid,%s,%s,'new',%s::uuid,%s::uuid,%s,%s,%s)""",
        (ident, f['tenant'], title, pipeline, contact, company, f['actor'], f['actor'], phone))
    f['db'].commit()
    return ident


def _task(f, deal_id, contact, title):
    ident = _id()
    f['db'].execute("""INSERT INTO saas_crm_native_tasks
        (id,tenant_id,deal_id,contact_id,text,responsible_id,created_by,access_responsible_id)
        VALUES(%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,%s,%s,%s)""",
        (ident, f['tenant'], deal_id, contact, title, f['actor'], f['actor'], f['actor']))
    f['db'].commit()
    return ident


def _bind_company(f, route, company):
    f['db'].execute("""INSERT INTO saas_beinsystems_operator_dialog_company_bindings
        (tenant_id,channel_id,conversation_id,company_id,created_by,updated_by)
        VALUES(%s::uuid,%s::uuid,%s,%s::uuid,%s,%s)""",
        (f['tenant'], route['channel_id'], route['conversation_id'], company, f['actor'], f['actor']))
    f['db'].commit()


def test_postgres_group_number_then_later_deal_and_task_link_both_ways(crm_db):
    f = crm_db
    route = _dialog(f, '12025550123@g.us', 9001, kind='group')
    saved = f['crm'].save_contact(f['profile'], {**route, 'phone': '+12025550123', 'name': 'Group customer'})
    assert saved['created'] is True
    assert f['db'].execute("SELECT conversation_id FROM saas_connect_conversations WHERE tenant_id=%s::uuid AND lead_id=9001", (f['tenant'],))[0]['conversation_id'] == route['conversation_id']
    contact = saved['contact_id']
    deal = _deal(f, 'Later deal', contact=contact)
    task = _task(f, deal, contact, 'Later internal task')

    result = f['crm'].read(f['profile'], route)
    assert [row['id'] for row in result['deals']] == [deal], {k: result.get(k) for k in ('company','source_errors','deals','tasks')}
    assert not result['source_errors'], result['source_errors']
    assert [row['id'] for row in result['tasks']] == [task], {k: result.get(k) for k in ('company','source_errors','deals','tasks')}
    assert result['contacts'][0]['id'] == contact

    related = linked_dialogs(f['profile'], 'native', deal)['dialogs']
    assert [(row['conversation_id'], row['relation']) for row in related] == [(route['conversation_id'], 'contact')]


def test_postgres_exact_verified_phone_links_unbound_whatsapp_and_deal_both_ways(crm_db):
    f = crm_db
    number = "+12025550127"
    route = _dialog(f, "12025550127@s.whatsapp.net", 9005,
                    phone=number[1:], identity="12025550127@s.whatsapp.net")
    deal = _deal(f, 'Exact-phone deal', phone=number)
    task = _task(f, deal, None, 'Exact-phone task')

    result = f['crm'].read(f['profile'], route)
    assert result['company']['id'] == ''
    assert [row['id'] for row in result['deals']] == [deal]
    assert [row['id'] for row in result['tasks']] == [task]
    # From the deal card, a legacy source number is not a client link.
    assert linked_dialogs(f['profile'], 'native', deal)['dialogs'] == []
    contact = _contact(f, 'Explicitly linked client', number)
    other = '+12025550128'
    _dialog(f, '12025550128@s.whatsapp.net', 9098,
            phone=other[1:], identity='12025550128@s.whatsapp.net')
    f['db'].execute('UPDATE saas_crm_native_deals SET contact_id=%s::uuid,dialog_phone=%s WHERE tenant_id=%s::uuid AND id=%s::uuid',
                    (contact, other, f['tenant'], deal))
    f['db'].commit()
    related = linked_dialogs(f['profile'], 'native', deal)['dialogs']
    assert [(row['conversation_id'], row['customer_phone'], row['relation'])
            for row in related] == [(route['conversation_id'], number, 'contact')]


def test_postgres_owner_can_read_deals_in_another_operators_accepted_dialog(crm_db):
    from tenant_dialog_rollout import transition

    f = crm_db
    operator = 810012
    employee = 810013
    number = '+12025550133'
    route = _dialog(f, '12025550133@s.whatsapp.net', 9091,
                    phone=number[1:], identity='12025550133@s.whatsapp.net')
    deal = _deal(f, 'Deal in the accepted dialogue', phone=number)
    with f['db'].cursor() as cur:
        cur.execute("""INSERT INTO saas_tenant_members
            (tenant_id,telegram_id,role,display_name,permissions)
            VALUES(%s::uuid,%s,'manager','Operator','["dialogs","deals"]'::jsonb),
                  (%s::uuid,%s,'manager','Other employee','["dialogs","deals"]'::jsonb)""",
            (f['tenant'], operator, f['tenant'], employee))
        transition(cur, f['tenant'], mode='active', admission_enabled=True, expected_generation=0)
        cur.execute("""INSERT INTO saas_dialog_workflows
            (tenant_id,channel_id,conversation_id,id,state,operator_id,revision)
            VALUES(%s::uuid,%s::uuid,%s,%s::uuid,'accepted',%s,1)""",
            (f['tenant'], f['channel'], route['conversation_id'], _id(), operator))
    f['db'].commit()

    result = f['crm'].read(f['profile'], route)
    assert [row['id'] for row in result['deals']] == [deal]
    assert result['contact_can_edit'] is False
    with pytest.raises(TenantLinearError):
        f['crm'].read(f['profile'], {**route, 'lead_id': 9092})
    with pytest.raises(TenantLinearError):
        f['crm'].read(f['profile'], {**route, 'lookup_phone': number})
    with pytest.raises(TenantLinearError) as denied:
        f['crm'].save_contact(f['profile'], {**route, 'phone': number, 'name': 'Unchanged contact'})
    assert denied.value.status == 404
    with pytest.raises(TenantLinearError):
        f['crm'].read({'tenant_id': f['tenant'], 'telegram_id': employee}, route)


def test_postgres_explicit_company_choice_persists_contact_company_link(crm_db):
    f = crm_db
    number = "+12025550128"
    company = _company(f, 'Exact-phone company', number)
    route = _dialog(f, '12025550128@g.us', 9006, kind='group')
    choices = f['crm'].read(f['profile'], {**route, 'lookup_phone': number})
    assert choices['company_candidates'] == [{'id': company, 'name': 'Exact-phone company'}]

    saved = f['crm'].save_contact(f['profile'], {**route, 'phone': number,
        'name': 'Chosen company contact', 'company_id': company})
    linked = f['db'].execute("SELECT company_id::text AS company_id FROM saas_crm_native_contacts WHERE tenant_id=%s::uuid AND id=%s::uuid",
        (f['tenant'], saved['contact_id']))[0]
    assert linked['company_id'] == company
    assert f['crm'].read(f['profile'], route)['company']['id'] == company
    assert f['db'].execute("SELECT count(*) AS n FROM saas_beinsystems_operator_dialog_company_bindings WHERE tenant_id=%s::uuid AND channel_id=%s::uuid AND conversation_id=%s",
        (f['tenant'], route['channel_id'], route['conversation_id']))[0]['n'] == 0


def test_postgres_conflicting_company_numbers_require_explicit_choice(crm_db):
    f = crm_db
    number = '+12025550130'
    one = _company(f, 'Conflicting company one', number)
    two = _company(f, 'Conflicting company two', number)
    route = _dialog(f, '12025550130@g.us', 9008, kind='group')
    choices = f['crm'].read(f['profile'], {**route, 'lookup_phone': number})
    assert choices['company_conflict'] is True
    assert {row['id'] for row in choices['company_candidates']} == {one, two}

    saved = f['crm'].save_contact(f['profile'], {**route, 'phone': number, 'name': 'Unassigned customer'})
    result = f['crm'].read(f['profile'], route)
    assert result['company_conflict'] is True
    assert result['company']['id'] == ''
    contact = f['db'].execute("SELECT company_id::text AS company_id FROM saas_crm_native_contacts WHERE tenant_id=%s::uuid AND id=%s::uuid",
        (f['tenant'], saved['contact_id']))[0]
    assert contact['company_id'] is None


def test_postgres_company_binding_shows_other_exact_whatsapp_numbers(crm_db):
    f = crm_db
    company = _company(f, 'Two-number company')
    one, two, three = '+12025550124', '+12025550125', '+12025550129'
    first = _contact(f, 'Contact one', one, company)
    second = _contact(f, 'Contact two', two, company)
    route_one = _dialog(f, '12025550124@s.whatsapp.net', 9002, phone=one[1:], identity='12025550124@s.whatsapp.net')
    route_two = _dialog(f, '12025550125@s.whatsapp.net', 9003, phone=two[1:], identity='12025550125@s.whatsapp.net')
    route_three = _dialog(f, '12025550129@s.whatsapp.net', 9007, phone=three[1:], identity='12025550129@s.whatsapp.net')
    _bind_company(f, route_one, company)
    deal = _deal(f, 'Company deal', contact=first, company=company, phone=three)
    _task(f, deal, first, 'Company task')

    result = f['crm'].read(f['profile'], route_one)
    assert not result['source_errors'], {k: result.get(k) for k in ('company','source_errors','dialogs')}
    observed = {(row['conversation_id'], row['customer_phone']) for row in result['dialogs']}
    assert observed == {(route_one['conversation_id'], one), (route_two['conversation_id'], two),
                        (route_three['conversation_id'], three)}, result
    assert {row['relation'] for row in result['dialogs']} == {'company'}
    assert {row['id'] for row in result['deals']} == {deal}


def test_postgres_exact_phone_conflict_and_restricted_record_permissions(crm_db, monkeypatch):
    f = crm_db
    route = _dialog(f, '12025550126@g.us', 9004, kind='group')
    contact_one = _contact(f, 'Duplicate one', '+12025550126')
    contact_two = _contact(f, 'Duplicate two', '+12025550126')
    choices = f['crm'].read(f['profile'], {**route, 'lookup_phone': '+12025550126'})
    assert choices['contact_conflict'] is True
    assert {row['id'] for row in choices['matching_contacts']} == {contact_one, contact_two}

    deal = _deal(f, 'Owner-only deal', contact=contact_one)
    _task(f, deal, contact_one, 'Owner-only task')
    f['db'].execute("""INSERT INTO saas_tenant_members
        (tenant_id,telegram_id,role,display_name,permissions)
        VALUES(%s::uuid,810012,'manager','Restricted employee','[\"dialogs\",\"deals\",\"tasks\"]'::jsonb)""", (f['tenant'],))
    scopes = {'810012': {'access_scopes': {'dialogs': {'view': 'all', 'update': 'none'},
        'deals': {'view': 'self'}, 'tasks': {'view': 'self'}, 'customers': {'view': 'all'}}}}
    f['db'].execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
        VALUES(%s::uuid,'members',%s::jsonb)""", (f['tenant'], json.dumps(scopes)))
    f['db'].execute("UPDATE saas_crm_native_deals SET access_responsible_id=%s WHERE id=%s::uuid", (f['actor'], deal))
    f['db'].execute("UPDATE saas_crm_native_tasks SET access_responsible_id=%s WHERE deal_id=%s::uuid", (f['actor'], deal))
    f['db'].commit()
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED', 'true')
    restricted = f['crm'].read({'tenant_id': f['tenant'], 'telegram_id': 810012}, route)
    assert restricted['deals'] == []
    assert restricted['tasks'] == []
    assert restricted.get('source_errors', {}).get('Beintaskbot') is None
    assert restricted['phone'] == ''  # No auto-phone association was saved for the group.


def _scoped_employee(f, monkeypatch, *, view, update):
    actor = 810013
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED', 'true')
    f['db'].execute("""INSERT INTO saas_tenant_members
        (tenant_id,telegram_id,role,display_name,permissions)
        VALUES(%s::uuid,%s,'manager','Scoped employee','["dialogs","customers","deals"]'::jsonb)""",
        (f['tenant'], actor))
    scopes = {str(actor): {'access_scopes': {
        'dialogs': {'view': 'all', 'update': 'all'}, 'deals': {'view': 'all'},
        'customers': {'view': view, 'update': update}, 'companies': {'view': 'all'}}}}
    f['db'].execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
        VALUES(%s::uuid,'members',%s::jsonb)""", (f['tenant'], json.dumps(scopes)))
    f['db'].commit()
    return {'tenant_id': f['tenant'], 'telegram_id': actor}


def _assign_contact(f, contact, employee):
    f['db'].execute("""UPDATE saas_crm_native_contacts SET access_responsible_id=%s
        WHERE tenant_id=%s::uuid AND id=%s::uuid""",
        (employee['telegram_id'], f['tenant'], contact))
    f['db'].commit()


@pytest.mark.parametrize('legacy', [False, True], ids=['dialog-link', 'legacy-link'])
def test_postgres_saved_contact_view_self(crm_db, monkeypatch, legacy):
    f = crm_db
    phone = '+12025550131'
    route = _dialog(f, '12025550131@g.us', 9012 if legacy else 9010, kind='group')
    company = _company(f, 'Company derived from the contact')
    contact = _contact(f, 'Saved customer', phone, company)
    if legacy:
        f['db'].execute("""INSERT INTO saas_crm_native_contact_conversations
            (tenant_id,provider,channel_id,conversation_id,contact_id)
            VALUES(%s::uuid,'connect',%s::uuid,%s,%s::uuid)""",
            (f['tenant'], f['channel'], route['conversation_id'], contact))
        f['db'].commit()
    else:
        f['crm'].save_contact(f['profile'], {**route, 'contact_id': contact, 'phone': phone})
    deal = _deal(f, 'Deal for the saved contact', contact=contact)
    employee = _scoped_employee(f, monkeypatch, view='self', update='all')

    result = f['crm'].read(employee, route)
    assert result['contacts'] == result['matching_contacts'] == result['deals'] == []
    assert result['phone'] == result['company']['id'] == ''
    assert result['contact_binding'] is result['contact_can_edit'] is False
    lookup = f['crm'].read(employee, {**route, 'lookup_phone': phone})
    assert lookup['contacts'] == lookup['matching_contacts'] == []
    assert lookup['contact_binding'] is False
    assert linked_dialogs(employee, 'native', deal)['dialogs'] == []
    with pytest.raises(TenantLinearError) as denied:
        f['crm'].save_contact(employee, {**route, 'contact_id': contact, 'phone': phone})
    assert denied.value.status == 403

    _bind_company(f, route, company)
    f['db'].execute("UPDATE saas_crm_native_deals SET company_id=%s::uuid WHERE id=%s::uuid",
                    (company, deal))
    f['db'].commit()
    result = f['crm'].read(employee, route)
    assert result['deals'][0]['contact_id'] is None
    assert result['dialogs'][0]['customer_phone'] == ''
    related = linked_dialogs(employee, 'native', deal)['dialogs']
    assert [(row['conversation_id'], row['customer_phone'], row['relation']) for row in related] == [
        (route['conversation_id'], '', 'company')]

    _assign_contact(f, contact, employee)
    result = f['crm'].read(employee, route)
    assert result['contact_binding'] is True
    assert [(row['id'], row['phone'], row['selected']) for row in result['contacts']] == [
        (contact, phone, True)]
    assert result['company']['id'] == company
    assert [row['id'] for row in result['deals']] == [deal]
    related = linked_dialogs(employee, 'native', deal)['dialogs']
    assert [(row['conversation_id'], row['customer_phone']) for row in related] == [
        (route['conversation_id'], phone)]


def test_postgres_saved_contact_update_self(crm_db, monkeypatch):
    f = crm_db
    phone = '+12025550132'
    route = _dialog(f, '12025550132@g.us', 9011, kind='group')
    contact = _contact(f, 'Contact with no company', phone)
    company = _company(f, 'Selected company')
    f['crm'].save_contact(f['profile'], {**route, 'contact_id': contact, 'phone': phone})
    employee = _scoped_employee(f, monkeypatch, view='all', update='self')
    change = {**route, 'contact_id': contact, 'phone': phone, 'company_id': company}

    assert f['crm'].read(employee, route)['contacts'][0]['id'] == contact
    with pytest.raises(TenantLinearError) as denied:
        f['crm'].save_contact(employee, change)
    assert denied.value.status == 403
    assert f['crm'].read(employee, route)['contacts'][0]['company_id'] is None

    _assign_contact(f, contact, employee)
    saved = f['crm'].save_contact(employee, change)
    assert saved['already_linked'] is True
    assert saved['company_id'] == company
    assert f['crm'].read(employee, route)['contacts'][0]['company_id'] == company


@pytest.mark.parametrize('scoped',[False,True])
def test_native_tasks_inherit_exact_case_and_create_linked_deal(crm_db,monkeypatch,scoped):
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true' if scoped else 'false')
    import tenant_crm_native_tasks as tasks
    import tenant_crm_native_deals as deals
    from contextlib import nullcontext
    from types import SimpleNamespace
    from tenant_support_case_activity import project
    import tenant_native_task_links as links

    f=crm_db
    db,tenant,actor=f['db'],f['tenant'],f['actor']
    monkeypatch.setattr(tasks,'_connect',lambda:db)
    monkeypatch.setattr(links,'_connect',lambda:db)
    route=_dialog(f,'12025550921@s.whatsapp.net',8021+int(scoped))
    company=_company(f,'Task account')
    _bind_company(f,route,company)
    contact=f['crm'].save_contact(f['profile'],{**route,'phone':'+12025550921','name':'Task contact'})['contact_id']
    case_a,case_b=_id(),_id()
    for ident in (case_a,case_b):
        db.execute("""INSERT INTO saas_support_tickets
          (id,tenant_id,channel_id,conversation_id,source,title,created_by,manual_input_hash)
          VALUES(%s,%s,%s,%s,'manual','Synthetic case',%s,%s)""",
          (ident,tenant,f['channel'],route['conversation_id'],actor,ident))
    db.commit()
    request=_id()
    def create(origin=None,request_id=None):
        return tasks.create_task(tenant,None,'Follow up',actor,created_by=actor,
            idempotency_key=request_id or _id(),origin=origin,creation_reason='Customer asked',priority='high')
    standalone=create()
    assert standalone['deal_id'] is None and standalone['origin']['kind']=='standalone'
    origin={'kind':'case','id':case_a}
    linked=create(origin,request)
    assert create(origin,request)['id']==linked['id']
    with pytest.raises(tasks.NativeTaskAccessError,match='task_request_conflict'):
        create({'kind':'case','id':case_b},request)
    assert str(linked['company_id'])==company and str(linked['contact_id'])==contact
    assert not db.execute('SELECT id FROM saas_crm_native_deals WHERE tenant_id=%s',(tenant,))
    assert str(tasks.list_tasks(tenant,search='Follow up',actor_id=actor)[0]['id']) in {str(standalone['id']),str(linked['id'])}
    dialog_task=create({'kind':'dialog',**route})
    assert str(dialog_task['contact_id'])==contact
    crm=f['crm'].read
    assert {r['id'] for r in crm(f['profile'],{**route,'case_id':case_a})['tasks']}=={str(linked['id'])}
    assert not crm(f['profile'],{**route,'case_id':case_b})['tasks']
    with db.cursor() as cur:
        conn=getattr(db,'conn',SimpleNamespace(transaction=nullcontext))
        events=project(conn,cur,tenant,{**route,'id':case_a})
        assert [event['kind'] for event in events['events']]==['task_created']
        assert not project(conn,cur,tenant,{**route,'id':case_b})['events']
    db.commit()
    pipeline=_pipeline(f)
    deal_id=_id()
    def create_deal():
        return deals.create_deal(tenant,'Follow-up deal',pipeline,'new',
            deal_id=deal_id,source_task_id=str(linked['id']),actor_id=actor)
    assert str(create_deal()['id'])==deal_id
    assert str(create_deal()['id'])==deal_id
    task=tasks.get_task(tenant,linked['id'],actor_id=actor)
    assert task['related_case_id']==case_a and task['related_deal_id']==deal_id
    assert task['related_dialog']['conversation_id']==route['conversation_id']
    assert str(deals.get_deal(tenant,deal_id,actor_id=actor)['company_id'])==company
    from tenant_native_task_context import related_tasks
    from tenant_scoped_access_store import read_access_profile
    with db.cursor() as cur:
        profile=read_access_profile(cur,tenant,actor)
        assert str(linked['id']) in {row['id'] for row in related_tasks(cur,profile,contact_id=contact)}
        assert str(linked['id']) in {row['id'] for row in related_tasks(cur,profile,company_id=company)}
    db.commit()
    # Creating from an existing deal retains the supported assignment/lifecycle path.
    from_deal=tasks.create_task(tenant,deal_id,'Deal task',actor,created_by=actor,idempotency_key=_id())
    assert str(from_deal['company_id'])==company and str(from_deal['contact_id'])==contact
    closed=tasks.set_task_state(tenant,linked['id'],'completed',actor_id=actor,resolution='Confirmed by client')
    assert closed['priority']=='high' and closed['resolution']=='Confirmed by client'
    worker=actor+1
    db.execute("""INSERT INTO saas_tenant_members
      (tenant_id,telegram_id,role,display_name,permissions)
      VALUES(%s,%s,'worker','Task only','["tasks"]'::jsonb)""",(tenant,worker))
    db.commit()
    from tenant_scoped_access import scoped_access_enabled
    if scoped_access_enabled():
        restricted=create(origin)
        db.execute("UPDATE saas_crm_native_tasks SET responsible_id=%s WHERE tenant_id=%s AND id=%s",
                   (worker,tenant,restricted['id']))
        db.commit()
        visible=tasks.get_task(tenant,restricted['id'],actor_id=worker)
        assert visible['related_case_id']==case_a and visible['related_dialog']['channel_id']==f['channel']
        assert not visible['ordinary_case_read'] and not visible['ordinary_dialog_read']
        viewer={'tenant_id':tenant,'telegram_id':worker}
        assert links.read_target(viewer,restricted['id'],'case')['id']==case_a
        assert links.read_target(viewer,restricted['id'],'dialog')['messages']==[]
        with pytest.raises(TenantLinearError):
            links.read_target(viewer,restricted['id'],'deal')
        with pytest.raises(TenantLinearError):
            links.linked_tasks(viewer,{'kind':'case','id':case_a},target_id=restricted['id'])
        projected=links.linked_tasks(f['profile'],{'kind':'case','id':case_a},target_id=restricted['id'])
        assert projected['id']==str(restricted['id']) and 'related_dialog' not in projected
        with pytest.raises(TenantLinearError):
            links.linked_tasks(f['profile'],{'kind':'case','id':case_b},target_id=restricted['id'])
        assert links.linked_tasks(f['profile'],{'kind':'deal','id':deal_id},target_id=linked['id'])['id']==str(linked['id'])
    with pytest.raises((TenantLinearError,tasks.NativeTaskAccessError)):
        tasks.create_task(tenant,None,'Unauthorized case origin',worker,created_by=worker,
                          actor_id=worker,idempotency_key=_id(),origin=origin)
    assert [entry['action'] for entry in db.execute("""SELECT action FROM saas_tenant_audit_events
      WHERE tenant_id=%s AND entity_type='native_task' AND entity_id=%s AND payload->>'case_id'=%s
      ORDER BY created_at,id""",(tenant,str(linked['id']),case_a))]==['task_created','task_deal_created','task_completed']


def test_linked_attachment_and_manager_deal_without_dialog_permission(crm_db,monkeypatch):
    import tenant_crm_native_tasks as tasks
    import tenant_crm_native_deals as deals
    import tenant_native_task_links as links
    import tenant_chat_attachment_store as attachments
    import tenant_connect_transport
    f=crm_db
    db,tenant,owner=f['db'],f['tenant'],f['actor']
    for module in (tasks,links,attachments):
        monkeypatch.setattr(module,'_connect',lambda:db)
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
    manager=owner+5
    db.execute("""INSERT INTO saas_tenant_members
      (tenant_id,telegram_id,display_name,role,permissions)
      VALUES(%s,%s,'Task manager','manager','["tasks:view","tasks:update","deals:create"]'::jsonb)""",(tenant,manager))
    db.commit()
    route=_dialog(f,'12025550923@s.whatsapp.net',8025)
    source={'kind':'dialog',**route}
    task=tasks.create_task(tenant,None,'Manager follow-up',owner,created_by=owner,
        idempotency_key=_id(),origin=source)
    db.execute("UPDATE saas_crm_native_tasks SET responsible_id=%s,access_responsible_id=%s WHERE tenant_id=%s AND id=%s",
               (manager,manager,tenant,task['id']))
    media='connect:'+_id()
    db.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,direction,channel,body,message_type)
      VALUES(%s,%s,%s,%s,'incoming',%s,'','document')""",
      (_id(),tenant,route['lead_id'],media,'connect:'+f['channel']))
    db.commit()
    profile={'tenant_id':tenant,'telegram_id':manager}
    monkeypatch.setattr(tenant_connect_transport,'connect_route',lambda *_a,**_k:
        {'channel_id':f['channel'],'conversation_id':route['conversation_id'],'api_key':'synthetic'})
    params={'channel_id':f['channel'],'conversation_id':route['conversation_id']}
    with pytest.raises(TenantLinearError):
        attachments.load(profile,route['lead_id'],media,**params)
    result=links.read_target(profile,task['id'],'dialog')
    assert 'linked_task_id=' in result['messages'][0]['attachment_url']
    assert attachments.load(profile,route['lead_id'],media,linked_task_id=str(task['id']),**params)['row']['external_id']==media
    with pytest.raises(TenantLinearError):
        attachments.load(profile,route['lead_id'],media,linked_task_id=str(task['id']),
                         **{**params,'conversation_id':'different'})
    task_info=tasks.get_task(tenant,task['id'],actor_id=manager)
    assert task_info['can_create_deal'] and not task_info['ordinary_dialog_read']
    ident=_id()
    saved=deals.create_deal(tenant,'Manager deal',_pipeline(f),'new',deal_id=ident,
                           source_task_id=str(task['id']),actor_id=manager)
    assert str(saved['id'])==ident and str(saved['channel_id'])==f['channel']
