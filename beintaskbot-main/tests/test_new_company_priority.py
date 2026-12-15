from datetime import date, timedelta
import json
import uuid

import pytest

from tenant_crm_native_companies import create_company, get_company, list_companies, update_company
from tenant_crm_native_contacts import create_contact
from tenant_new_company_priority import (
    KEY, initialize_operator_date, operator_start_date, settings, validate_settings,
)
from test_crm_native_companies import company_db
from test_tenant_support_inbox import A, B, database, db


def _configure(db, tenant, queues, days=30):
    value = {'enabled': True, 'days': days, 'queues': queues}
    db.execute('''INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value,updated_by)
      VALUES(%s::uuid,%s,%s::jsonb,11)
      ON CONFLICT(tenant_id,policy_key) DO UPDATE SET value=EXCLUDED.value''',
      (tenant, KEY, json.dumps(value)))
    db.commit()


def _today(db):
    with db.cursor() as cur:
        cur.execute("SELECT ((CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date)::text AS today")
        return date.fromisoformat(cur.fetchone()['today'])


def test_priority_configuration_and_explicit_operator_dates():
    assert settings({}) == {'enabled': False, 'days': 30, 'queues': []}
    validate_settings({'enabled': True, 'days': 30, 'queues': ['dialogs', 'hot_orders']})
    for value in (None, {'enabled': True, 'days': True, 'queues': []},
                  {'enabled': True, 'days': 30, 'queues': ['dialogs', 'dialogs']}):
        with pytest.raises(ValueError):
            validate_settings(value)
    assert operator_start_date({'last_contact': '2026-12-14'}) is None
    assert operator_start_date({'registermoment': '2025-02-10 09:40:56'}) == date(2025, 2, 10)
    assert operator_start_date({'registermoment': '2026-02-29 09:40:56'}) is None
    assert operator_start_date({'registration_date': '2026-12-14'}) is None


def test_date_manually_corrected_cannot_be_overwritten_or_repopulated(company_db):
    db = company_db
    _configure(db, A, ['companies'])
    item = create_company(A, 'Corrected date')
    original = date(2026, 12, 14)
    new = date(2027, 1, 14)
    with db.cursor() as cur:
        initialize_operator_date(cur, A, item['id'], original)
        initialize_operator_date(cur, A, item['id'], original - timedelta(days=1))
    update_company(A, item['id'], item['name'], work_started_on=new.isoformat())
    with db.cursor() as cur:
        initialize_operator_date(cur, A, item['id'], original)
    update_company(A, item['id'], item['name'], description='An ordinary edit')
    assert str(get_company(A, item['id'])['work_started_on'])[:10] == new.isoformat()
    update_company(A, item['id'], item['name'], work_started_on='')
    with db.cursor() as cur:
        initialize_operator_date(cur, A, item['id'], original)
    assert get_company(A, item['id'])['work_started_on'] is None


def test_company_queue_ranks_before_limit_and_keeps_tenant_policy_separate(company_db):
    db = company_db
    _configure(db, A, ['companies'])
    today = _today(db)
    active = create_company(A, 'Z New', work_started_on=today.isoformat())
    create_company(A, 'A Expired', work_started_on=(today - timedelta(days=30)).isoformat())
    create_company(A, 'B Future', work_started_on=(today + timedelta(days=1)).isoformat())
    create_company(A, 'C No date')
    outside = create_company(B, 'Foreign', work_started_on=today.isoformat())

    first, = list_companies(A, limit=1, actor_id=11)
    assert str(first['id']) == str(active['id'])
    assert first['new_companies'][0]['expires_on'] == (today + timedelta(days=30)).isoformat()
    rest = list_companies(A, offset=1, actor_id=11)
    assert all(not item['new_companies'] for item in rest)
    assert get_company(A, outside['id'], actor_id=11) is None

    update_company(A, active['id'], active['name'], work_started_on=(today - timedelta(days=30)).isoformat())
    assert all(not item['new_companies'] for item in list_companies(A, actor_id=11))


def test_exact_company_takes_precedence_over_contact_and_unlink_removes_fallback(company_db):
    from tenant_crm_native_companies import link_entity, unlink_entity
    from tenant_crm_native_contacts import get_contact
    from tenant_crm_native_deals import get_deal

    db = company_db
    _configure(db, A, ['customers', 'deals'])
    today = _today(db)
    old = create_company(A, 'Old', work_started_on=(today - timedelta(days=30)).isoformat())
    new = create_company(A, 'New', work_started_on=today.isoformat())
    contact = create_contact(A, 'Customer')
    link_entity(A, new['id'], 'contact', contact['id'])
    db.execute("INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name) VALUES(%s,'p1','Sales')", (A,))
    db.execute("INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name) VALUES(%s,'p1','s1','New')", (A,))
    with db.cursor() as cur:
        cur.execute('''INSERT INTO saas_crm_native_deals(id,tenant_id,title,pipeline_id,stage_id,contact_id)
          VALUES(%s,%s,'Deal','p1','s1',%s) RETURNING id::text''', (str(uuid.uuid4()), A, contact['id']))
        deal = cur.fetchone()['id']

    assert get_contact(A, contact['id'], actor_id=11)['new_companies'][0]['name'] == 'New'
    assert get_deal(A, deal, actor_id=11)['new_companies'][0]['name'] == 'New'
    link_entity(A, old['id'], 'deal', deal)
    assert get_deal(A, deal, actor_id=11)['new_companies'] == []
    unlink_entity(A, old['id'], 'deal', deal)
    unlink_entity(A, new['id'], 'contact', contact['id'])
    assert get_deal(A, deal, actor_id=11)['new_companies'] == []


def test_dialog_and_case_use_live_company_memberships(company_db, monkeypatch):
    from tenant_crm_native_contacts import get_contact
    from tenant_dialog_company_binding import attach_new_company_badges
    from tenant_dialog_company_identity import route_subject
    from tenant_dialog_company_set import migrate
    from tenant_hot_orders import list_orders
    from tenant_hot_order_schema import ensure_hot_order_schema
    from tenant_operator_access import access
    from tenant_support_inbox_store import create_in_transaction, listing
    from test_tenant_support_inbox import CA

    db = company_db
    monkeypatch.delenv('BEINSYSTEMS_OPERATOR_TENANT_ID', raising=False)
    today = _today(db)
    old = create_company(A, 'Long-standing company', work_started_on=(today - timedelta(days=31)).isoformat())
    new = create_company(A, 'Recently launched company', work_started_on=today.isoformat())
    foreign = create_company(B, 'Other workspace company', work_started_on=today.isoformat())
    customer = create_contact(A, 'Customer for dialog and case')
    route = ('connect', 41, CA, 'client')
    db.execute("""INSERT INTO saas_crm_native_contact_conversations
      (tenant_id,provider,channel_id,conversation_id,contact_id)
      VALUES(%s,'connect',%s,'client',%s)""", (A, CA, customer['id']))
    subject = route_subject(route)
    _configure(db, A, ['dialogs', 'support', 'hot_orders'])
    ensure_hot_order_schema(db)
    from tenant_scoped_access_store import read_access_profile
    import tenant_hot_orders
    monkeypatch.setattr(tenant_hot_orders, '_connect', lambda: db)
    with db.cursor() as cur:
        order_profile = read_access_profile(cur, A, 11)
    ordinary, priority = str(uuid.uuid4()), str(uuid.uuid4())
    for ident, company, age in ((ordinary, old['id'], 0), (priority, None, 1)):
        db.execute("""INSERT INTO saas_hot_orders
          (id,tenant_id,request_id,fingerprint,status,service_id,client_name,description,created_by,contact_id,company_id,created_at)
          VALUES(%s,%s,%s,'test','open','service','Customer','Order',11,%s,%s,now()-make_interval(days=>%s))""",
          (ident, A, str(uuid.uuid4()), customer['id'], company, age))
    profile = {'tenant_id': A, 'telegram_id': 11}
    with db.cursor() as cur:
        migrate(cur)
        for company in (old, new, foreign):
            cur.execute('''INSERT INTO saas_dialog_company_memberships
              (tenant_id,subject,company_id,origin,linked,revision,updated_by)
              VALUES(%s,%s,%s,%s,TRUE,%s,11)''', (A, subject, company['id'], subject, str(uuid.uuid4())))
        create_in_transaction(cur, A, CA, 'client', 'test', 'test:company-priority',
                              actor=11, lead_id=41, title='Case with two companies')
        _, _, policy = access(cur, profile)
        card = dict(zip(('provider','lead_id','channel_id','conversation_id'), route))
        attach_new_company_badges(cur, A, [card], policy=policy)
        assert [company['name'] for company in card['new_companies']] == [new['name']]
        from tenant_dialog_company_set import classify_connect_company_routes
        hidden = ('connect', 99, str(uuid.uuid4()), 'other-channel')
        assert classify_connect_company_routes(cur, A, {route, hidden}, policy=policy) == {route: 'new'}
        assert classify_connect_company_routes(cur, B, {route}, policy=policy) == {}
        import tenant_crm_native_access as permissions
        with monkeypatch.context() as restricted:
            original_scope = permissions.related_scope_sql
            restricted.setattr(permissions, 'related_scope_sql', lambda profile, module, alias:
                               ('FALSE', []) if module == 'companies' else original_scope(profile, module, alias))
            card.pop('new_companies')
            attach_new_company_badges(cur, A, [card], policy=policy)
            fallback, = card['new_companies']
            assert fallback == {'id': 'new-company-status', 'name': '',
                                'expires_on': (today + timedelta(days=30)).isoformat()}
    db.commit()

    assert [company['name'] for company in get_contact(A, customer['id'], actor_id=11)['new_companies']] == [new['name']]
    orders = list_orders(order_profile)['orders']
    assert [order['id'] for order in orders] == [priority, ordinary]
    assert [company['name'] for company in orders[0]['new_companies']] == [new['name']]
    assert not orders[1]['new_companies']
    ticket, = listing(profile)['tickets']
    assert [company['name'] for company in ticket['new_companies']] == [new['name']]
    db.execute("UPDATE saas_dialog_company_memberships SET linked=FALSE WHERE tenant_id=%s AND subject=%s AND company_id=%s",
               (A, subject, new['id']))
    db.commit()
    ticket, = listing(profile)['tickets']
    assert not ticket.get('new_companies')
    assert not get_contact(A, customer['id'], actor_id=11)['new_companies']
    with db.cursor() as cur:
        _, _, policy = access(cur, profile)
        assert classify_connect_company_routes(cur, A, {route}, policy=policy) == {route: 'old'}



def test_cached_kommo_company_needs_exact_identity_and_source_proof(company_db):
    from tenant_crm_repository import CRMRepository
    from tenant_kommo_board_provenance import digest
    from tenant_kommo_company_priority import deal_badges, task_badges
    from tenant_scoped_access_store import read_access_profile

    db = company_db
    _configure(db, A, ['deals', 'tasks'])
    company = create_company(A, 'Same company name', work_started_on=_today(db).isoformat())
    generation = 'kommo:2026-04-28T00:00:00+00:00'
    account = 'verified.kommo.com'

    def cached(ident, raw, *, observed_in=account, proof=True):
        db.execute("""INSERT INTO saas_crm_deals(tenant_id,kommo_lead_id,name,raw)
          VALUES(%s,%s,'Same company name',%s::jsonb)""", (A, ident, json.dumps(raw)))
        if proof:
            db.execute("""INSERT INTO saas_crm_board_provenance
              (tenant_id,resource,external_id,account_id,connection_generation,raw_digest,source_revision)
              VALUES(%s,'leads',%s,%s,%s,%s,'test')""", (A, ident, observed_in, generation, digest(raw)))

    db.execute("""INSERT INTO saas_crm_relation_identities
      (tenant_id,provider,account_id,connection_generation,entity_type,internal_id,external_id,provenance,evidence_id)
      VALUES(%s,'kommo',%s,%s,'company',%s,'901','imported','test')""",
      (A, account, generation, company['id']))
    cached(1, {'id': 1, '_embedded': {'companies': [{'id': 901}]}})
    cached(2, {'id': 2, 'company_id': 902, 'company_name': company['name']})
    cached(3, {'id': 3, 'company_id': 901}, observed_in='another.kommo.com')
    cached(4, {'id': 4, 'company_id': 901}, proof=False)
    cached(5, {'id': 5, 'company_id': 901, '_embedded': {'companies': [{'id': 902}]}})
    cached(6, {'id': 6, 'company_id': 901})
    db.execute("""UPDATE saas_crm_deals SET raw=raw||'{"changed":true}'::jsonb
      WHERE tenant_id=%s AND kommo_lead_id=6""", (A,))
    for task_id, lead_id, observed_in in ((11, 1, account), (12, 1, 'another.kommo.com'), (13, 2, account)):
        raw = {'id': task_id, 'entity_id': lead_id}
        db.execute("""INSERT INTO saas_crm_tasks(tenant_id,kommo_task_id,kommo_lead_id,raw)
          VALUES(%s,%s,%s,%s::jsonb)""", (A, task_id, lead_id, json.dumps(raw)))
        db.execute("""INSERT INTO saas_crm_board_provenance
          (tenant_id,resource,external_id,account_id,connection_generation,raw_digest,source_revision)
          VALUES(%s,'tasks',%s,%s,%s,%s,'test')""", (A, task_id, observed_in, generation, digest(raw)))
    db.commit()

    with db.cursor() as cur:
        profile = read_access_profile(cur, A, 11)
        badge, = deal_badges(cur, profile)['1']
        assert badge['name'] == company['name']
        assert set(deal_badges(cur, profile)) == {'1'}
        assert set(task_badges(cur, profile, None)) == {'11'}
        assert deal_badges(cur, profile, lead_ids=[1], expected_origins={'1': ('another.kommo.com', generation)}) == {}
        assert deal_badges(cur, read_access_profile(cur, B, 22)) == {}
    repo = CRMRepository(lambda: db, lambda _conn: None, payload=dict)
    first, total = repo.list_deals(tenant_id=A, limit=1, priority_actor_id=11)
    assert total == 6
    assert first[0]['kommo_lead_id'] == 1
    assert first[0]['new_companies'] == [badge]

    db.execute("""INSERT INTO saas_tenant_integrations(tenant_id,provider,status,account_domain,connected_at)
      VALUES(%s,'kommo','connected','another.kommo.com','2026-04-28T00:00:00Z')""", (A,))
    db.commit()
    with db.cursor() as cur:
        assert deal_badges(cur, profile) == {}


def test_operator_catalogue_creates_regular_link_and_reuses_company_date(company_db, monkeypatch):
    from tenant_dialog_company_operator import _ensure_catalogue_company

    db = company_db
    monkeypatch.setenv('BEINSYSTEMS_OPERATOR_TENANT_ID', A)
    monkeypatch.setenv('BEINSYSTEMS_DIALOG_OPERATOR_CHOOSER_ENABLED', 'true')
    credentials = {'generation': 'current', 'connection_instance_id': str(uuid.uuid4()),
                   'company_start_date': operator_start_date({'registermoment': '2025-02-10 09:40:56'})}
    with db.cursor() as cur:
        assert _ensure_catalogue_company(cur, A, 11, 'test-company', credentials, confirm_link=True) == 'create'
        cur.execute("""SELECT l.local_entity_id::text AS company_id,l.verification_basis,c.work_started_on::text
          FROM saas_beinsystems_operator_links l
          JOIN saas_crm_native_companies c ON c.tenant_id=l.tenant_id AND c.id=l.local_entity_id
          WHERE l.tenant_id=%s AND l.external_id='test-company' AND l.revoked_at IS NULL""", (A,))
        first = cur.fetchone()
        assert first['work_started_on'] == '2025-02-10'
        assert first['verification_basis'] == 'operator_dialogue_exact_account'
    db.commit()
    ident = first['company_id']
    assert get_company(A, ident)['operator_account'] == 'test-company'
    with db.cursor() as cur:
        assert _ensure_catalogue_company(cur, A, 11, 'test-company', credentials, confirm_link=True) == 'reuse'
    db.commit()
    assert len(list_companies(A, 'test-company')) == 1

    for value in ('2025-03-14', ''):
        update_company(A, ident, 'test-company', work_started_on=value)
        with db.cursor() as cur:
            _ensure_catalogue_company(cur, A, 11, 'test-company', credentials, confirm_link=True)
            cur.execute("SELECT work_started_on::text AS started FROM saas_crm_native_companies WHERE id=%s", (ident,))
            assert cur.fetchone()['started'] == (value or None)
        db.commit()

    ordinary = create_company(A, 'Existing name')
    with db.cursor() as cur:
        assert _ensure_catalogue_company(cur, A, 11, 'Existing name', credentials, confirm_link=True) == 'manual_review'
        cur.execute("SELECT count(*) AS n FROM saas_beinsystems_operator_links WHERE tenant_id=%s", (A,))
        assert cur.fetchone()['n'] == 1
    assert get_company(A, ordinary['id'])['work_started_on'] is None


def test_date_backfill_preview_apply_and_retry_use_current_exact_links(company_db):
    from tenant_beinsystems_operator import OperatorError
    from tenant_operator_company_date_backfill import apply, preview

    db = company_db
    instance = str(uuid.uuid4())
    credentials = {'generation': 'current', 'connection_instance_id': instance}
    def company(name, *, linked=True, generation='current'):
        result = create_company(A, name)
        if linked:
            db.execute("""INSERT INTO saas_beinsystems_operator_links
              (id,tenant_id,connection_instance_id,connection_generation,local_entity_type,local_entity_id,
               external_entity_type,external_id,verification_basis,evidence_summary,verified_by)
              VALUES(%s,%s,%s,%s,'company',%s,'account',%s,'test','Confirmed fixture account',11)""",
              (str(uuid.uuid4()), A, instance, generation, result['id'], name))
        return result

    first = company('eligible')
    corrected = company('corrected')
    cleared = company('cleared')
    company('invalid')
    company('missing')
    company('ambiguous')
    unlinked = company('unlinked', linked=False)
    stale = company('stale', generation='previous')
    db.commit()
    update_company(A, corrected['id'], corrected['name'], work_started_on='2025-03-14')
    update_company(A, cleared['id'], cleared['name'], work_started_on='')
    listed = {'status': 'success', 'data': [
        {'account': name, 'registermoment': '2025-02-10 09:40:56'}
        for name in ('eligible', 'corrected', 'cleared', 'ambiguous', 'AMBIGUOUS', 'unlinked', 'stale')
    ] + [{'account': 'invalid', 'registermoment': 'invalid'}]}
    with db.cursor() as cur:
        summary, changes = preview(cur, A, credentials, listed)
        assert (summary['confirmed_companies'], summary['eligible'], summary['already_set'],
                summary['already_cleared'], summary['no_reliable_date']) == (6, 1, 1, 1, 3)
        assert (summary['ambiguous'], summary['invalid_date'], summary['not_in_list']) == (1, 1, 1)
        assert changes == [(str(first['id']), 'eligible', '2025-02-10')]
    assert get_company(A, first['id'])['work_started_on'] is None
    with db.cursor() as cur:
        assert apply(cur, A, credentials, listed, summary['preview_id'])['written'] == 1
    db.commit()
    with db.cursor() as cur:
        with pytest.raises(OperatorError, match='План заполнения изменился'):
            apply(cur, A, credentials, listed, summary['preview_id'])
        again, _ = preview(cur, A, credentials, listed)
        assert apply(cur, A, credentials, listed, again['preview_id'])['written'] == 0
    assert str(get_company(A, corrected['id'])['work_started_on'])[:10] == '2025-03-14'
    for row in (cleared, unlinked, stale):
        assert get_company(A, row['id'])['work_started_on'] is None


def test_status_only_projection_keeps_company_identity_private(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock
    import tenant_dialog_company_set as subject
    import tenant_new_company_priority as config

    route = ('connect', 41, 'channel', 'visible')
    forbidden = ('connect', 42, 'channel', 'hidden')
    company = ('10c57653-4e03-4555-811a-c855a8829738', 'Private company')
    from collections import namedtuple
    key = namedtuple('Company', 'id name account instance generation')
    entry = SimpleNamespace(company=key(*company, None, None, None))
    monkeypatch.setattr(config, 'settings', lambda _: {'enabled': True, 'days': 30})
    monkeypatch.setattr(subject, 'dialogue_chooser_enabled', lambda _: True)
    monkeypatch.setattr(subject, '_visible_connect_company_routes', lambda _, tenant, policy, routes: routes & {route})

    def listed(cur, tenant, routes, **kwargs):
        assert routes == {route}
        yield route, SimpleNamespace(companies={'only': entry})

    monkeypatch.setattr(subject, '_listed_sets', listed)
    cur = Mock()
    cur.fetchall.return_value = [
        {'account': None, 'instance': None, 'generation': None, 'id': company[0],
         'badge': {'id': company[0], 'name': company[1], 'expires_on': '2027-01-01'},
         'can_show_company': False},
    ]
    policy = SimpleNamespace(profile={'tenant_id': A, 'role': 'employee'},
                             allows_action=lambda *_: False)
    assert subject.new_company_badges(cur, A, {route}, policy=policy) == {}
    assert subject.new_company_badges(cur, B, {route}, policy=policy, status_only_fallback=True) == {}
    assert subject.new_company_badges(cur, A, {route, forbidden}, policy=policy, status_only_fallback=True) == {
        route: [{'id': 'new-company-status', 'name': '', 'expires_on': '2027-01-01'}],
    }
    assert 'FALSE AS can_show_company' in cur.execute.call_args.args[0].replace('(FALSE)', 'FALSE')


def test_phone_identity_is_unique_inside_workspace_but_not_across_workspaces(company_db):
    from tenant_crm_native_access import CRMAccessError
    from tenant_crm_native_contacts import update_contact

    first = create_contact(A, 'Original', '+994505550123')
    other = create_contact(A, 'Different contact', '+994515550123')
    with pytest.raises(CRMAccessError, match='duplicate_contact_phone'):
        create_contact(A, 'Duplicate', '(050) 555-01-23')
    with pytest.raises(CRMAccessError, match='duplicate_contact_phone'):
        update_contact(A, other['id'], 'Different contact', '00994505550123')
    updated = update_contact(A, first['id'], 'Original display', '050 555 01 23')
    assert str(updated['id']) == str(first['id'])
    company_db.execute('''INSERT INTO saas_crm_native_contact_identities
        (tenant_id,identity_type,identity_value,contact_id) VALUES(%s,'whatsapp_phone','994505550123',%s)''',
        (A, first['id']))
    company_db.commit()
    update_contact(A, first['id'], 'New display number', '+994557770123')
    with pytest.raises(CRMAccessError, match='duplicate_contact_phone'):
        create_contact(A, 'Cannot take the verified WhatsApp identity', '50 555 01 23')
    independent = create_contact(B, 'Other workspace', '994505550123')
    assert independent['id'] != first['id']


def test_customer_badge_sees_secondary_company_without_opening_dialog(company_db, monkeypatch):
    import tenant_crm_contact_listing
    monkeypatch.setattr(tenant_crm_contact_listing, "_connect", lambda: company_db)
    from tenant_crm_contact_listing import directory
    from tenant_crm_native_contacts import change_contact_company_membership, get_contact

    today = _today(company_db)
    _configure(company_db, A, [])
    older = create_company(A, 'First older company', work_started_on=(today-timedelta(days=45)).isoformat())
    recent = create_company(A, 'Second newer company', work_started_on=today.isoformat())
    person = create_contact(A, 'Linked to two companies, no chats')
    for company in (older, recent):
        change_contact_company_membership(A, person['id'], company['id'], unlink=False, actor_id=11)
    detail = get_contact(A, person['id'], actor_id=11)
    result = directory({'tenant_id': A, 'telegram_id': 11}, source='native', search=person['display_name'])
    assert str(detail['company_id']) == str(older['id'])
    assert [item['name'] for item in detail['new_companies']] == [recent['name']]
    assert [item['name'] for item in result['data'][0]['new_companies']] == [recent['name']]
