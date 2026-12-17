"""Real PostgreSQL constraints, tenant and customer binding without a dialog."""
from uuid import uuid4

import pytest

from test_tenant_support_inbox import db, database, A, B, PROFILE
from tenant_linear_policy import TenantLinearError
from tenant_support_customer_cases import listing as customer_cases
from tenant_support_inbox_store import create, detail, listing


def setup_customer(db):
    contact, other, primary, linked, unrelated = [str(uuid4()) for _ in range(5)]
    for company, name in ((primary, 'Primary company'), (linked, 'Secondary company'), (unrelated, 'Unrelated company')):
        db.execute("INSERT INTO saas_crm_native_companies(id,tenant_id,name) VALUES(%s,%s,%s)", (company,A,name))
    db.execute("""INSERT INTO saas_crm_native_contacts(id,tenant_id,display_name,company_id)
        VALUES(%s,%s,'Synthetic customer',%s),(%s,%s,'Different customer',%s)""",
        (contact,A,primary,other,A,primary))
    db.execute("INSERT INTO saas_crm_native_contact_company_links(tenant_id,contact_id,company_id) VALUES(%s,%s,%s)",
               (A,contact,linked))
    db.commit()
    return contact, other, primary, linked, unrelated


def command(contact, company):
    return {'request_id':str(uuid4()), 'from_customer':{'id':contact,'company_id':company},
            'title':'New support case', 'description':'Synthetic details',
            'employee_request':'Check the fixture', 'priority':'high'}


def test_customer_case_preserves_explicit_secondary_company_and_replays(db):
    contact, other, primary, linked, _ = setup_customer(db)
    payload = command(contact, linked)
    receipt = create(PROFILE, payload)
    tid = receipt['ticket']['id']
    assert receipt['create_receipt']['customer_contact_id'] == contact
    assert receipt['create_receipt']['customer_company_id'] == linked
    assert create(PROFILE, payload) == receipt
    assert db.execute("""SELECT customer_contact_id::text,customer_company_id::text,channel_id,conversation_id,deal_origin
      FROM saas_support_tickets WHERE tenant_id=%s AND id=%s""",(A,tid)) == [{
       'customer_contact_id':contact,'customer_company_id':linked,
       'channel_id':None,'conversation_id':None,'deal_origin':None}]
    actual = detail(PROFILE, tid)
    assert actual['messages'] == []
    assert actual['ticket']['dialog_unavailable'] is True
    assert actual['ticket']['related_customer'] == {'id': contact}
    assert actual['ticket']['dialog_company_name'] == 'Secondary company'
    assert [x['id'] for x in customer_cases(PROFILE,contact)['tickets']] == [tid]
    assert customer_cases(PROFILE, other)['tickets'] == []
    assert tid in {x['id'] for x in listing(PROFILE)['tickets']}
    with pytest.raises(TenantLinearError) as err:
        create(PROFILE,{**payload,'from_customer':{'id':contact,'company_id':primary}})
    assert err.value.status == 409


def test_customer_case_rejects_missing_unlinked_and_foreign_scope(db):
    contact, _, primary, _, unrelated = setup_customer(db)
    with pytest.raises(TenantLinearError) as err:
        create(PROFILE, command(contact, None))
    assert err.value.status == 400
    with pytest.raises(TenantLinearError) as err:
        create(PROFILE, command(contact, unrelated))
    assert err.value.status == 422
    with pytest.raises(TenantLinearError) as err:
        create({'tenant_id':B,'telegram_id':22}, command(contact, primary))
    assert err.value.status in (403,404)
    with pytest.raises(TenantLinearError) as err:
        customer_cases({'tenant_id':B,'telegram_id':22}, contact)
    assert err.value.status in (403,404)
    db.execute('UPDATE saas_crm_native_contacts SET archived_at=now() WHERE tenant_id=%s AND id=%s',(A,contact))
    db.commit()
    with pytest.raises(TenantLinearError) as err:
        create(PROFILE, command(contact, primary))
    assert err.value.status == 404
    assert db.execute("SELECT id FROM saas_support_tickets WHERE history_scope='customer'") == []


def test_customer_case_http_uses_current_member_expected_identity_and_contact(db):
    import asyncio
    import logging
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from tenant_support_inbox_api import handler

    contact, _, company, _, _ = setup_customer(db)

    async def run():
        origin = 'https://crm.test'
        app = web.Application()
        tickets = handler(lambda _: PROFILE, origin, logging.getLogger(__name__), 'tickets')
        app.router.add_get('/tickets', tickets)
        app.router.add_post('/tickets', tickets)
        async with TestClient(TestServer(app)) as client:
            payload = {**command(contact,company),'expected_tenant_id':A,'expected_user_id':11}
            invalid = await client.post('/tickets', headers={'Origin':origin}, json={**payload,'expected_tenant_id':B})
            assert invalid.status in (403,409)
            valid = await client.post('/tickets', headers={'Origin':origin}, json=payload)
            assert valid.status == 200
            assert (await valid.json())['result']['ticket']['customer_contact_id'] == contact
            rows = await client.get('/tickets', params={'customer_cases':'1','customer_id':contact,
                            'expected_tenant_id':A,'expected_user_id':'11'})
            assert rows.status == 200
            assert len((await rows.json())['result']['tickets']) == 1

    asyncio.run(run())


def test_existing_case_schema_adds_customer_origin_without_changing_cases(db, monkeypatch):
    import tenant_ai_agents_schema as schema
    from tenant_support_inbox_store import create_in_transaction
    from test_tenant_support_inbox import CA

    with db.cursor() as cur:
        ordinary = create_in_transaction(cur,A,CA,'client','Ordinary fixture','fixture-legacy',actor=11,source='manual')
    db.commit()
    db.execute('DROP INDEX saas_support_customer_origin_idx')
    db.execute('ALTER TABLE saas_support_tickets DROP CONSTRAINT support_origin_with_deal_check, DROP COLUMN customer_contact_id, DROP COLUMN customer_company_id')
    db.execute("""ALTER TABLE saas_support_tickets ADD CONSTRAINT support_origin_with_deal_check CHECK(
       (deal_origin IS NULL AND (
         (external_route_id IS NULL AND channel_id IS NOT NULL AND conversation_id IS NOT NULL)
         OR (external_route_id IS NOT NULL AND channel_id IS NULL AND conversation_id IS NULL)))
       OR (deal_origin IS NOT NULL AND jsonb_typeof(deal_origin)='object' AND
         external_route_id IS NULL AND channel_id IS NULL AND conversation_id IS NULL))""")
    db.commit()
    def no_full_bootstrap(_conn):
        pytest.fail('Warm customer-origin upgrade must not run full schema setup')
    monkeypatch.setattr(schema, '_ensure_platform_schema', no_full_bootstrap)
    schema.ensure_schema(db)
    schema.ensure_schema(db)
    assert detail(PROFILE,ordinary['id'])['ticket']['id'] == ordinary['id']
    contact, _, company, _, _ = setup_customer(db)
    created=create(PROFILE,command(contact,company))['ticket']
    assert created['customer_contact_id'] == contact
    # Restart after the committed columns/check step, before index completion.
    db.execute('DROP INDEX saas_support_customer_origin_idx')
    db.commit()
    schema.ensure_schema(db)
    assert detail(PROFILE,created['id'])['ticket']['related_customer'] == {'id':contact}
    assert detail(PROFILE,ordinary['id'])['ticket']['id'] == ordinary['id']
