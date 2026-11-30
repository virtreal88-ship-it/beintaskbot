"""Exact contextual company matches by the real dialogue listing SQL."""
import json
import uuid

import pytest

import tenant_dialog_company_binding as binding
import tenant_operator_dialogs as dialogs
from tenant_linear_policy import TenantLinearError
from test_dialog_lifecycle_company_completion import STAFF, companies
from test_dialog_lifecycle_pglite import command, episodes
from test_tenant_support_inbox import A, B, CA, CB, PROFILE, database, db


def _connect_scope(db, monkeypatch):
    monkeypatch.setattr(dialogs, '_connect', lambda: db)
    monkeypatch.setattr(binding, '_connect', lambda: db)
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED', 'true')
    grants = {'33': {'access_scopes': {'dialogs': {'view': 'self'}, 'companies': {'view': 'none'}}}}
    db.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
      VALUES(%s::uuid,'members',%s::jsonb) ON CONFLICT(tenant_id,policy_key)
      DO UPDATE SET value=EXCLUDED.value""", (A,json.dumps(grants)))
    db.execute("""INSERT INTO saas_dialog_source_members(tenant_id,provider,source_id,employee_id,updated_by)
      VALUES(%s::uuid,'connect',%s::uuid,33,11)""", (A,CA))
    db.commit()


def _links(db, tenant, channel, conversation, company, actor=11):
    db.execute(f"""INSERT INTO {binding.CONNECT}(tenant_id,channel_id,conversation_id,company_id,created_by,updated_by)
      VALUES(%s::uuid,%s::uuid,%s,%s::uuid,%s,%s)""", (tenant,channel,conversation,company,actor,actor))


def _search(profile, term, **options):
    return dialogs.listing(profile, search=term, lifecycle='all', **options)


def test_company_only_matches_contextual_name_but_not_passive_or_archived_rows(companies, monkeypatch):
    db, own, _, foreign, _ = companies
    for company, name in ((own,'Synthetic Aurora %_ Studio'),(foreign,'Foreign Galaxy Studio')):
        db.execute("UPDATE saas_crm_native_companies SET name=%s WHERE id=%s::uuid", (name,company))
    _links(db,A,CA,'client',own)
    _links(db,B,CB,'client',foreign,actor=22)
    _connect_scope(db, monkeypatch)

    for profile in (PROFILE,STAFF):
        found = _search(profile,'aURORA %_')
        assert found['total_count'] == 1
        card, = found['dialogs']
        assert card['lead_id'] == 41 and card['dialog_company_name'] == 'Synthetic Aurora %_ Studio'
        assert 'aurora' not in card['customer_name'].casefold()
        assert own not in str(card)  # names only; no directory IDs.
        assert _search(profile,'Foreign Galaxy')['dialogs'] == []
        assert _search(profile,'Aurora __')['dialogs'] == []
    assert _search({'tenant_id':B,'telegram_id':22},'Foreign Galaxy')['dialogs'] == []

    command()  # Accepted by someone other than STAFF.
    existing = _search(STAFF,'Client',search_overview=True)['dialogs']
    assert any(row['lead_id']==41 and row['search_overview_read_only'] for row in existing)
    assert _search(STAFF,'Aurora',search_overview=True)['dialogs'] == []
    assert [row['lead_id'] for row in _search(PROFILE,'Aurora')['dialogs']] == [41]
    command('close',1)
    closed = _search(STAFF,'Client',search_overview=True)['dialogs']
    assert any(row['lead_id']==41 and row['archive_read_only'] and 'dialog_company_name' not in row for row in closed)
    assert _search(STAFF,'Aurora',search_overview=True)['dialogs'] == []
    db.execute("UPDATE saas_crm_native_companies SET archived_at=now() WHERE id=%s::uuid", (own,))
    db.commit()
    assert _search(PROFILE,'Aurora')['dialogs'] == []
    assert [row['lead_id'] for row in _search(PROFILE,'Client')['dialogs']] == [41]


def test_group_company_match_never_uses_an_inaccessible_sibling_source(companies, monkeypatch):
    db, first, second, *_ = companies
    _connect_scope(db, monkeypatch)
    hidden = str(uuid.uuid4())
    group = '120000000000000041@g.us'
    db.execute("""INSERT INTO saas_connect_channels(tenant_id,connect_channel_id,name)
      VALUES(%s::uuid,%s::uuid,'Synthetic private source')""", (A,hidden))
    for lead, channel, company, title in (
            (51,CA,first,'Synthetic Marble Workshop'),(52,hidden,second,'Synthetic Slate Studio')):
        db.execute("""INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,
          conversation_kind,lead_id,display_name) VALUES(%s::uuid,%s::uuid,%s,'group',%s,'Synthetic chat')""",
          (A,channel,group,lead))
        db.execute("UPDATE saas_crm_native_companies SET name=%s WHERE id=%s::uuid", (title,company))
        _links(db,A,channel,group,company)
    db.commit()

    staff_hit, = _search(STAFF,'Marble Workshop')['dialogs']
    assert staff_hit['lead_id'] == 51
    assert staff_hit['dialog_company_name'] == 'Synthetic Marble Workshop'
    assert [route['lead_id'] for route in staff_hit['group_sources']] == [51]
    assert _search(STAFF,'Slate Studio')['dialogs'] == []
    owner_hit, = _search(PROFILE,'Slate Studio')['dialogs']
    assert owner_hit['lead_id'] == 52 and owner_hit['dialog_company_name'] == 'Synthetic Slate Studio'
    assert [route['lead_id'] for route in owner_hit['group_sources']] == [52]


def test_employee_archive_shows_exact_operator_label_with_read_grant(companies, monkeypatch):
    db, own, *_ = companies
    _connect_scope(db, monkeypatch)
    _links(db,A,CA,'client',own)
    db.commit()
    command()
    command('close',1)
    monkeypatch.setenv('BEINSYSTEMS_DIALOG_OPERATOR_CHOOSER_ENABLED','true')
    for lead, account in ((41,'synthetic-real'),(42,'wrong-route')):
        db.execute("""INSERT INTO saas_operator_dialog_accounts
          (tenant_id,provider,lead_id,channel_id,conversation_id,id,account,generation,instance_id,updated_by)
          VALUES(%s::uuid,'connect',%s,%s,'client',%s::uuid,%s,'fixture',%s::uuid,11)""",
          (A,lead,CA,str(uuid.uuid4()),account,str(uuid.uuid4())))
    db.commit()

    def archive(mode):
        row, = dialogs.listing(STAFF,lifecycle=mode,channel='connect:'+CA)['dialogs']
        assert row['lead_id']==41 and row['archive_read_only'] and not row['can_send']
        assert row['last_message_at']
        return row

    assert 'dialog_company_name' not in archive('all')
    assert not _search(STAFF,'synthetic-real',search_overview=True)['dialogs']
    db.execute("""UPDATE saas_tenant_members SET permissions=permissions||'["operator_data:view"]'::jsonb
      WHERE tenant_id=%s::uuid AND telegram_id=33""",(A,))
    db.commit()
    for mode in ('all','completed'):
        row=archive(mode)
        assert row['dialog_company_name']=='synthetic-real'
        assert 'company_binding' not in row and 'last_message_text' not in row
    match, = _search(STAFF,'SYnthetic-real',search_overview=True)['dialogs']
    assert match['lead_id']==41 and match['archive_read_only'] and not match['can_send']
    assert match['dialog_company_name']=='synthetic-real'
    assert 'company_binding' not in match and 'last_message_text' not in match
    assert not _search(STAFF,'wrong-route',search_overview=True)['dialogs']
    assert not dialogs.listing(STAFF,lifecycle='active')['dialogs']

    # Opening the matching shared archive may expose the exact name only.
    def history():
        return dialogs.history(STAFF,'connect',41,CA,'client')['dialog']

    detail = history()
    assert detail['archive_read_only'] and not detail['can_send']
    assert detail['dialog_company_name'] == 'synthetic-real'
    assert 'company_binding' not in detail
    assert 'wrong-route' not in str(detail)
    with pytest.raises(TenantLinearError) as denied:
        dialogs.history(STAFF,'connect',41,CA,'client',support_case_only=True)
    assert denied.value.status == 404

    # The list result can outlive the grant. Always authorize the open again.
    db.execute('''UPDATE saas_tenant_members SET permissions=permissions-'operator_data:view'
      WHERE tenant_id=%s::uuid AND telegram_id=33''',(A,))
    db.commit()
    assert 'dialog_company_name' not in history()
    db.execute("DELETE FROM saas_dialog_source_members WHERE tenant_id=%s::uuid AND employee_id=33",(A,))
    db.commit()
    assert not dialogs.listing(STAFF,lifecycle='all')['dialogs']
    assert not _search(STAFF,'synthetic-real',search_overview=True)['dialogs']


def test_kommo_company_lookup_requires_the_full_visible_route_tuple(companies, monkeypatch):
    db, own, misplaced, *_ = companies
    _connect_scope(db, monkeypatch)
    with db.cursor() as cur:
        binding.provision_kommo(cur)
    for company, name in ((own,'Synthetic Quartz Clinic'),(misplaced,'Wrong Route Company')):
        db.execute("UPDATE saas_crm_native_companies SET name=%s WHERE id=%s::uuid", (name,company))
    db.execute("""INSERT INTO saas_crm_deals(tenant_id,kommo_lead_id,name)
      VALUES(%s::uuid,503,'Synthetic deal')""", (A,))
    db.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,body)
      VALUES(%s::uuid,%s::uuid,503,'synthetic-inbound','email','incoming','Synthetic text')""",
      (str(uuid.uuid4()),A))
    db.commit()
    binding.binding(PROFILE,provider='kommo',lead_id=503,channel_id='email',conversation_id='',company_id=own)
    db.execute(f"""INSERT INTO {binding.KOMMO}(tenant_id,lead_id,channel_id,conversation_id,company_id,created_by,updated_by)
      VALUES(%s::uuid,503,'email','fabricated',%s::uuid,11,11)""", (A,misplaced))
    db.commit()
    hit, = _search(PROFILE,'Quartz Clinic')['dialogs']
    assert (hit['provider'],hit['lead_id'],hit['channel_id'],hit['conversation_id']) == ('kommo',503,'email','')
    assert hit['dialog_company_name'] == 'Synthetic Quartz Clinic'
    assert _search(PROFILE,'Wrong Route')['dialogs'] == []
    assert _search(STAFF,'Quartz Clinic')['dialogs'] == []  # Staff have only their Connect source.


def test_allowed_viewers_see_current_operator_not_original_acceptor(companies, monkeypatch):
    db, *_ = companies
    _connect_scope(db, monkeypatch)
    db.execute("UPDATE saas_tenant_members SET display_name='Original Operator' WHERE tenant_id=%s::uuid AND telegram_id=11", (A,))
    db.commit()
    command()

    def employee_view():
        return dialogs.history(STAFF, 'connect', 41, CA, 'client', search_overview=True, search='Client')['dialog']

    detail = employee_view()
    assert detail['search_overview_read_only'] and not detail['can_send']
    assert detail['lifecycle']['current_operator_name'] == 'Original Operator'
    assert not detail['lifecycle']['can_close'] and not detail['lifecycle']['can_transfer']

    # Model a completed transfer on this exact source, retaining the original
    # acceptor. The card must use the workflow operator, not the episode author.
    db.execute("""UPDATE saas_dialog_workflows SET operator_id=33, revision=revision+1
      WHERE tenant_id=%s::uuid AND channel_id=%s::uuid AND conversation_id='client'""", (A, CA))
    db.commit()
    detail = employee_view()['lifecycle']
    assert detail['current_operator_name'] == 'Employee'
    assert detail['accepted_by_name'] == 'Original Operator'

    db.execute("""UPDATE saas_dialog_workflows SET state='closed', closed_at=now(), revision=revision+1
      WHERE tenant_id=%s::uuid AND channel_id=%s::uuid AND conversation_id='client'""", (A, CA))
    db.commit()
    detail = employee_view()['lifecycle']
    assert detail['accepted_by_name'] == 'Original Operator'
    assert 'current_operator_name' not in detail

    db.execute("DELETE FROM saas_dialog_source_members WHERE tenant_id=%s::uuid AND employee_id=33", (A,))
    db.commit()
    with pytest.raises(TenantLinearError):
        employee_view()


def test_owner_work_filter_is_exact_source_and_does_not_change_access(companies, monkeypatch):
    db, selected_company, *_ = companies
    _connect_scope(db, monkeypatch)
    _links(db,A,CA,'client',selected_company)
    other = str(uuid.uuid4())
    db.execute("INSERT INTO saas_connect_channels(tenant_id,connect_channel_id,name) VALUES(%s::uuid,%s::uuid,'Other line')", (A, other))
    db.execute("""INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id,display_name)
      VALUES(%s::uuid,%s::uuid,'client',71,'Same client')""", (A, other))
    db.commit()
    assert not dialogs.listing(PROFILE, lifecycle='all', own_work=True)['dialogs']
    command()
    result = dialogs.listing(PROFILE, lifecycle='all', owner_overview=True, own_work=True)
    assert [(row['channel_id'], row['lead_id']) for row in result['dialogs']] == [(CA, 41)]
    assert result['dialogs'][0]['lifecycle']['can_close']
    assert not dialogs.listing(PROFILE, channel='connect:'+other, lifecycle='all', own_work=True)['dialogs']
    assert not dialogs.listing(PROFILE, lifecycle='completed', own_work=True)['dialogs']
    with pytest.raises(TenantLinearError) as denied:
        dialogs.listing(STAFF, lifecycle='all', own_work=True)
    assert denied.value.status == 403
    command('close',1)
    assert not dialogs.listing(PROFILE, lifecycle='all', own_work=True)['dialogs']


def test_owner_can_filter_by_active_team_member(companies, monkeypatch):
    db, *_ = companies
    _connect_scope(db, monkeypatch)
    db.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,active)
      VALUES(%s::uuid,44,'manager','No assigned dialogs',TRUE),
            (%s::uuid,55,'operator','Inactive employee',FALSE)""", (A,A))
    db.commit()

    assert dialogs.colleague_options(PROFILE)['operators'] == [
        {'id':'33','name':'Employee'}, {'id':'44','name':'No assigned dialogs'},
    ]
    assert dialogs.listing(PROFILE, lifecycle='active', work_operator_id=44)['dialogs'] == []
    command(actor=33)
    card, = dialogs.listing(PROFILE, lifecycle='active', work_operator_id=33)['dialogs']
    assert card['lead_id'] == 41
    assert card['owner_overview_read_only'] and not card['can_send']
    for actor in (22,55):
        with pytest.raises(TenantLinearError) as missing:
            dialogs.listing(PROFILE, work_operator_id=actor)
        assert missing.value.status == 404
    with pytest.raises(TenantLinearError) as denied:
        dialogs.listing(STAFF, work_operator_id=33)
    assert denied.value.status == 403
