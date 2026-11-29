"""Source/tenant proofs through actual disposable PostgreSQL dialogue projections."""
import uuid

import pytest

import tenant_dialog_company_binding as store
import tenant_operator_dialogs as dialogs
import tenant_crm_native_companies as native
from tenant_crm_native_access import CRMAccessError
from tenant_beinsystems_operator import OperatorError
from test_connect_channel_multiprocess import database
from test_dialog_lifecycle_company_completion import STAFF, bindings, companies
from test_dialog_lifecycle_pglite import command, episodes
from test_tenant_support_inbox import A, B, CA, CB, PROFILE, db

OWNER_B = {'tenant_id':B,'telegram_id':22}


@pytest.fixture
def local(companies,monkeypatch):
    database,*_ = companies
    monkeypatch.setattr(store,'_connect',lambda:database)
    monkeypatch.setattr(dialogs,'_connect',lambda:database)
    # Test only. The serving handler must not provision anything.
    yield companies


def _route(provider, lead, channel, conversation):
    return dict(provider=provider,lead_id=lead,channel_id=channel,conversation_id=conversation)


def _deal(database,lead=503):
    database.execute("INSERT INTO saas_crm_deals(tenant_id,kommo_lead_id,name) VALUES(%s::uuid,%s,'Synthetic deal')",(A,lead))
    database.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,body)
      VALUES(%s::uuid,%s::uuid,%s,'synthetic-kommo','email','incoming','Synthetic message')""",(str(uuid.uuid4()),A,lead))
    database.commit()
    return _route('kommo',lead,'email','')


def test_native_direct_uses_existing_legacy_binding_and_owner_acl(local,monkeypatch):
    database, company, _, foreign, _ = local
    route = _route('connect',41,CA,'client')
    assert store.binding(PROFILE,**route)['can_manage'] is True  # waiting
    assert dialogs.history(PROFILE,'connect',41,CA,'client')['dialog']['company_binding']['can_manage'] is True
    command()
    accepted = dialogs.history(PROFILE,'connect',41,CA,'client')['dialog']['company_binding']
    assert accepted['can_manage'] is True
    assert accepted['company_id'] is None
    expected = {'company_id':company,'company_name':'Synthetic company','can_manage':True,'can_unlink':True}
    assert store.binding(PROFILE,**route,company_id=company) == expected
    assert dialogs.history(PROFILE,'connect',41,CA,'client')['dialog']['company_binding'] == expected
    assert [entry['company_id'] for entry in bindings(database)] == [company]
    visible = dialogs.listing(PROFILE, lifecycle='all')['dialogs']
    assert next(row for row in visible if row['lead_id'] == 41)['dialog_company_name'] == 'Synthetic company'
    assert all('dialog_company_name' not in row for row in dialogs.listing(OWNER_B, lifecycle='all')['dialogs'])
    for invalid in ({'lead_id':42},{'channel_id':CB},{'conversation_id':'fabricated'}):
        with pytest.raises(OperatorError) as denied:
            store.binding(PROFILE,**{**route,**invalid})
        assert denied.value.status == 404
    with pytest.raises(OperatorError) as denied:
        store.binding(PROFILE,**route,company_id=foreign)
    assert denied.value.status == 403
    with pytest.raises(OperatorError) as denied:
        store.binding(OWNER_B,**route)
    assert denied.value.status == 404
    with pytest.raises(OperatorError) as denied:
        store.binding(STAFF,**route,company_id=None)
    assert denied.value.status in {403,404}
    assert len(bindings(database))==1


def test_dialogue_staff_can_search_and_choose_only_existing_local_companies(local):
    database, company, archived, foreign, _ = local
    database.execute("UPDATE saas_crm_native_companies SET name=%s,phone=%s WHERE id=%s::uuid",
                     ('Demo % Search','5550102',company))
    database.execute("UPDATE saas_crm_native_companies SET name=%s WHERE id=%s::uuid", ('Demo % Foreign',foreign))
    database.execute("UPDATE saas_crm_native_companies SET name=%s,archived_at=now() WHERE id=%s::uuid", ('Demo % Archived',archived))
    database.commit()
    route = _route('connect',41,CA,'client')
    assert store.binding(STAFF,**route)['can_manage'] is True  # before acceptance
    assert store.binding(STAFF,**route,company_search='Demo %') == [{'id':company,'name':'Demo % Search'}]
    assert store.binding(STAFF,**route,company_search='_') == []
    assert store.binding(STAFF,**route,company_search='5550102') == []
    assert store.binding(PROFILE,**route,company_search='5550102') == [{'id':company,'name':'Demo % Search'}]
    with pytest.raises(OperatorError):
        store.binding(STAFF,**route,company_search='')
    with pytest.raises(OperatorError) as wrong_route:
        store.binding(STAFF,**{**route,'channel_id':CB},company_search='Demo')
    assert wrong_route.value.status == 404
    with pytest.raises(OperatorError) as other_tenant:
        store.binding(OWNER_B,**route,company_search='Demo')
    assert other_tenant.value.status == 404
    for invalid in (archived, foreign):
        with pytest.raises(OperatorError) as denied:
            store.binding(STAFF,**route,company_id=invalid,expected_company_id=None)
        assert denied.value.status == 403
    linked = store.binding(STAFF,**route,company_id=company,expected_company_id=None)
    assert linked == {'company_id':company,'company_name':'Demo % Search','can_manage':True,'can_unlink':False}
    with pytest.raises(OperatorError) as stale:
        store.binding(STAFF,**route,company_id=company,expected_company_id=None)
    assert stale.value.status == 409
    assert len(bindings(database)) == 1
    with pytest.raises(OperatorError) as unlink:
        store.binding(STAFF,**route,company_id=None,expected_company_id=company)
    assert unlink.value.status == 403
    assert next(row for row in dialogs.listing(STAFF,lifecycle='all')['dialogs']
                if row['lead_id']==41)['dialog_company_name']=='Demo % Search'
    command()  # Another employee accepts the route.
    assert all(row['lead_id']!=41 for row in dialogs.listing(STAFF,lifecycle='all')['dialogs'])
    for operation in ({'company_search':'Demo'},{'company_id':company,'expected_company_id':company}):
        with pytest.raises(OperatorError) as no_longer_visible:
            store.binding(STAFF,**route,**operation)
        assert no_longer_visible.value.status == 404


def test_company_delete_blocks_dialogues_cases_and_deals(local, monkeypatch):
    database, company, *_ = local
    monkeypatch.setattr(native, '_connect', lambda: database)
    monkeypatch.setattr(native, '_ensure_schema', lambda conn: None)
    command()
    store.binding(PROFILE, **_route('connect',41,CA,'client'), company_id=company)
    with pytest.raises(CRMAccessError, match='company_has_linked_dialogues'):
        native.archive_company(A, company, actor_id=11)
    database.execute("""INSERT INTO saas_support_tickets(tenant_id,id,channel_id,conversation_id,source)
        VALUES(%s::uuid,%s::uuid,%s::uuid,'client','manual')""", (A,str(uuid.uuid4()),CA))
    database.commit()
    with pytest.raises(CRMAccessError, match='company_has_linked_cases'):
        native.archive_company(A, company, actor_id=11)
    assert native.get_company(A, company, actor_id=11)
    deal_company = str(native.create_company(A, 'Linked deal company')['id'])
    database.execute("INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name) VALUES(%s::uuid,'delete-test','Test')", (A,))
    database.execute("""INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name)
        VALUES(%s::uuid,'delete-test','new','New')""", (A,))
    database.execute("""INSERT INTO saas_crm_native_deals(id,tenant_id,title,pipeline_id,stage_id,company_id)
        VALUES(%s::uuid,%s::uuid,'Test deal','delete-test','new',%s::uuid)""", (str(uuid.uuid4()),A,deal_company))
    database.commit()
    with pytest.raises(CRMAccessError, match='company_has_linked_deals'):
        native.archive_company(A, deal_company, actor_id=11)
    unlinked = native.create_company(A,'Delete only this company')['id']
    assert native.archive_company(A, unlinked, actor_id=11)
    assert native.get_company(A, unlinked, actor_id=11) is None
    assert not native.list_companies(A,'Delete only this company',actor_id=11)


def test_group_binding_targets_only_the_selected_source(local):
    database,company,*_ = local
    left,right=CA,str(uuid.uuid4())
    group='120000000000000001@g.us'
    database.execute("INSERT INTO saas_connect_channels(tenant_id,connect_channel_id,name) VALUES(%s::uuid,%s::uuid,'Synthetic second')",(A,right))
    for lead,channel in ((51,left),(52,right)):
        database.execute("""INSERT INTO saas_connect_conversations
          (tenant_id,connect_channel_id,conversation_id,conversation_kind,lead_id)
          VALUES(%s::uuid,%s::uuid,%s,'group',%s)""",(A,channel,group,lead))
    database.commit()
    from test_dialog_lifecycle_pglite import payload
    from tenant_dialog_lifecycle import mutate
    exact=_route('connect',51,left,group)
    mutate(PROFILE,{**payload(),**exact})
    assert store.binding(PROFILE,**exact,company_id=company)['company_id']==company
    assert store.binding(PROFILE,**_route('connect',52,right,group))['company_id'] is None
    assert [(r['channel_id'],r['conversation_id']) for r in bindings(database)]==[(left,group)]
    combined = dialogs.listing(PROFILE, lifecycle='all')['dialogs']
    assert next(row for row in combined if row['conversation_id'] == group)['dialog_company_name'] == 'Synthetic company'
    one_source = dialogs.listing(PROFILE, channel='connect:'+left, lifecycle='all')['dialogs']
    assert next(row for row in one_source if row['conversation_id'] == group)['dialog_company_name'] == 'Synthetic company'


def test_kommo_requires_visible_exact_source_and_explicit_schema(local):
    database,company,*_ = local
    route=_deal(database)
    # This fixture may share a migrated disposable DB only inside this test
    # module; absence here verifies that no request path creates the table.
    database.execute(f'DROP TABLE IF EXISTS {store.KOMMO}')
    database.commit()
    with pytest.raises(OperatorError) as unavailable:
        store.binding(PROFILE,**route)
    assert unavailable.value.status==503
    assert database.execute('SELECT to_regclass(%s) AS tbl',(store.KOMMO,))==[{'tbl':None}]
    database.commit()
    with database.cursor() as cur:
        store.provision_kommo(cur)
        store.provision_kommo(cur)
    database.commit()
    for bad in ({'channel_id':'whatsapp'},{'conversation_id':'fabricated'},{'lead_id':504}):
        with pytest.raises(OperatorError) as denied:
            store.binding(PROFILE,company_id=company,**{**route,**bad})
        assert denied.value.status==404
    assert store.binding(PROFILE,**route,company_id=company)['company_id']==company
    assert not bindings(database)
    assert store.binding(PROFILE,**route,company_id=None)['company_id'] is None


def test_kommo_picker_allows_visible_dialog_without_granting_company_directory(local,monkeypatch):
    database, company, _, _, hidden=local
    route=_deal(database)
    with database.cursor() as cur:
        store.provision_kommo(cur)
    database.commit()
    store.binding(PROFILE,**route,company_id=hidden)
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
    import json
    def rights(dialogs):
        row={'33':{'access_scopes':{'dialogs':{'view':dialogs,'update':'none'},'companies':{'view':'self','update':'self'}}}}
        database.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
          VALUES(%s::uuid,'members',%s::jsonb) ON CONFLICT(tenant_id,policy_key)
          DO UPDATE SET value=EXCLUDED.value""",(A,json.dumps(row)))
        database.commit()
    rights('all')
    assert store.binding(STAFF,**route)=={'company_id':hidden,'company_name':'Synthetic company',
                                         'can_manage':True,'can_unlink':False}
    listed = lambda: next(row for row in dialogs.listing(STAFF, lifecycle='all')['dialogs'] if row['lead_id'] == route['lead_id'])
    assert listed()['dialog_company_name']=='Synthetic company'
    with pytest.raises(OperatorError) as denied:
        store.binding(STAFF,**route,company_id=company)
    assert denied.value.status==409
    assert store.binding(STAFF,**route,company_id=company,expected_company_id=hidden)['company_id']==company
    assert store.binding(STAFF,**route)['company_id']==company
    assert listed()['dialog_company_name']=='Synthetic company'
    rights('self')
    with pytest.raises(OperatorError) as denied:
        store.binding(STAFF,**route)
    assert denied.value.status in {403,404}


def test_scoped_feature_without_operator_connection(monkeypatch):
    monkeypatch.setenv('BEINSYSTEMS_OPERATOR_TENANT_ID', A)
    profile={**PROFILE,'tenant_status':'active','active':True,'role':'owner'}
    assert store.feature_for(profile)
    assert not store.feature_for({**profile,'tenant_id':B})
    assert not store.feature_for({**profile,'active':False})
    assert not store.feature_for({**profile,'role':'operator','permissions':[]})


@pytest.mark.parametrize('alter',[
    'ADD COLUMN unexpected TEXT',
    'ALTER COLUMN created_at DROP DEFAULT',
    'ENABLE ROW LEVEL SECURITY',
    'DROP CONSTRAINT beinsystems_kommo_binding_channel',
])
def test_unexpected_kommo_shape_does_not_adopt_or_write(local,alter):
    database,company,*_=local
    route=_deal(database)
    database.execute(f'DROP TABLE IF EXISTS {store.KOMMO}')
    database.commit()
    with database.cursor() as cur:
        store.provision_kommo(cur)
        cur.execute(f'ALTER TABLE {store.KOMMO} {alter}')
    database.commit()
    with database.cursor() as cur,pytest.raises(RuntimeError,match='Unexpected Kommo'):
        store.provision_kommo(cur)
    database.rollback()
    for extra in ({},{'company_id':company}):
        with pytest.raises(OperatorError) as unavailable:
            store.binding(PROFILE,**route,**extra)
        assert unavailable.value.status==503
    assert database.execute(f'SELECT count(*) AS n FROM {store.KOMMO}')==[{'n':0}]
    database.execute(f'DROP TABLE {store.KOMMO}')
    database.commit()


def test_owner_list_shows_company_on_employee_dialogue(local):
    _, company, *_ = local
    command()
    store.binding(PROFILE, **_route('connect', 41, CA, 'client'), company_id=company)
    command('transfer', 1, target_employee_id=33)
    rows = dialogs.listing(PROFILE, lifecycle='all', owner_overview=True)['dialogs']
    row = next(row for row in rows if row['lead_id'] == 41)
    assert row['owner_overview_read_only'] is True
    assert row['dialog_company_name'] == 'Synthetic company'
    assert row['lifecycle']['operator_id'] == 33
