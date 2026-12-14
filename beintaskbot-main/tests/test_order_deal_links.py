from uuid import uuid4

import pytest

import tenant_finance_schema as finance_schema
import tenant_hot_orders as orders
import tenant_hot_order_schema as schema
import tenant_order_deal_links as links
from test_tenant_support_inbox import A, B, PROFILE, database, db
from tenant_scoped_access_store import read_access_profile


@pytest.fixture
def deal_workspace(db, monkeypatch):
    monkeypatch.setattr(orders, '_connect', lambda: db)
    monkeypatch.setattr(links, '_connect', lambda: db)
    monkeypatch.setattr(schema, '_ready', False)
    monkeypatch.setattr(finance_schema, '_ready', False)
    schema.ensure_hot_order_schema(db)
    for tenant, owner in ((A,11),(B,22)):
        db.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value,updated_by)
            VALUES(%s,'hot_orders','{"services":[{"id":"repair","name":"Repair","active":true}]}',%s)""",
            (tenant, owner))
    db.execute("""UPDATE saas_tenants SET modules='{"hot_orders":true}' WHERE id=%s""",(A,))
    db.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
        VALUES(%s,33,'manager','Viewer','["hot_orders","deals:view"]')""",(A,))
    db.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
        VALUES(%s,'members','{"33":{"native_crm_actions":{"hot_orders":{"view":true}}}}')""",(A,))
    db.execute("""INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name) VALUES(%s,'p','Pipeline')""",(A,))
    db.execute("""INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name)
        VALUES(%s,'p','s','Stage')""",(A,))
    deal_ids = [str(uuid4()), str(uuid4())]
    for ident in deal_ids:
        db.execute("""INSERT INTO saas_crm_native_deals(id,tenant_id,title,pipeline_id,stage_id,responsible_id)
            VALUES(%s,%s,'Deal','p','s',11)""",(ident,A))
    db.commit()
    return [{'id': value,'source':'native'} for value in deal_ids]


def command(**extra):
    return {'request_id':str(uuid4()),'service_id':'repair','client_name':'Customer',
            'description':'Synthetic order',**extra}


def read_deal(profile, deal, **extra):
    return links.read_relation(profile,{'relation':'deal','source':deal['source'],'deal_id':deal['id'],**extra})


def test_order_crud_rechecks_current_postgres_grants(deal_workspace, db, monkeypatch):
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED', '1')
    db.execute("""UPDATE saas_tenant_workflow_policies
        SET value=jsonb_set(value,'{33,access_scopes}',
          '{"hot_orders":{"view":"all","create":"all","update":"all","delete":"none"}}')
        WHERE tenant_id=%s AND policy_key='members'""", (A,))
    db.commit()
    with db.cursor() as cur:
        employee = read_access_profile(cur, A, 33)
    order = orders.create_order(employee, command(responsible_id=33))
    assert orders.list_orders(employee)['orders'][0]['id'] == order['id']
    assert orders.change_order(employee, order_id=order['id'], action='claim')['claimed_by'] == 33
    with pytest.raises(orders.TenantHotOrderError) as denied:
        orders.change_order(employee, order_id=order['id'], action='delete')
    assert denied.value.status == 403

    db.execute("""UPDATE saas_tenant_workflow_policies
        SET value=jsonb_set(value,'{33,access_scopes,hot_orders}',
          '{"view":"all","create":"all","update":"none","delete":"all"}')
        WHERE tenant_id=%s AND policy_key='members'""", (A,))
    db.commit()
    with pytest.raises(orders.TenantHotOrderError) as revoked:
        orders.change_order(employee, order_id=order['id'], action='release')
    assert revoked.value.status == 403
    assert orders.change_order(employee, order_id=order['id'], action='delete')['deleted']


def test_create_and_replay_follow_exact_deal(deal_workspace, db):
    deal, other = deal_workspace
    with db.cursor() as cur:
        owner = read_access_profile(cur, A, 11)
    data = command(deal=deal)
    first = orders.create_order(owner,data)
    assert orders.create_order(owner,data)['id'] == first['id']
    assert [r['id'] for r in read_deal(PROFILE,deal)['orders']] == [first['id']]
    relation = {'relation':'order','order_id':first['id']}
    assert links.read_relation(PROFILE,relation)['deal'] == deal
    another = orders.create_order(owner,command())
    db.execute("UPDATE saas_hot_orders SET status='claimed',claimed_by=11 WHERE tenant_id=%s AND id=%s",
               (A, another['id']))
    db.commit()
    page = orders.list_orders(owner,limit=1)
    assert page['open_count'] == 1 and page['total'] == 2
    focused = orders.list_orders(owner,order_id=first['id'])
    assert focused['orders'][0]['has_deal'] is True and focused['open_count'] == 1
    with pytest.raises(orders.TenantHotOrderError,match='başqa sifariş') as conflict:
        orders.create_order(owner,{**data,'deal':other})
    assert conflict.value.status == 409
    with pytest.raises(orders.TenantHotOrderError) as foreign:
        links.read_relation({'tenant_id':B,'telegram_id':22},relation)
    assert foreign.value.status == 404
    assert len(db.execute("SELECT order_id FROM saas_hot_order_deal_links WHERE tenant_id=%s",(A,))) == 1


def test_manual_binding_preserves_existing_order_and_denies_reassignment(deal_workspace, db):
    deal, other = deal_workspace
    with db.cursor() as cur:
        owner = read_access_profile(cur, A, 11)
    created = orders.create_order(owner,command())
    query = {'order_id':created['id'],'deal':deal}
    db.execute("UPDATE saas_hot_orders SET status='completed',result_text='Done' WHERE tenant_id=%s AND id=%s",
               (A,created['id']))
    db.commit()
    assert [r['id'] for r in read_deal(PROFILE,deal,search='Customer')['candidates']] == [created['id']]
    viewer = {'tenant_id':A,'telegram_id':33}
    assert not read_deal(viewer,deal,search='Customer')['can_link']
    with pytest.raises(orders.TenantHotOrderError) as denied:
        links.link_order(viewer,query)
    assert denied.value.status == 403
    assert links.link_order(PROFILE,query) == links.link_order(PROFILE,query)
    with pytest.raises(orders.TenantHotOrderError) as conflict:
        links.link_order(PROFILE,{**query,'deal':other})
    assert conflict.value.status == 409
    result=orders.list_orders(owner,order_id=created['id'])['orders'][0]
    assert (result['status'],result['result_text'],result['reward_amount']) == ('completed','Done',created['reward_amount'])
    assert not read_deal(PROFILE,deal,search='Customer')['candidates']
    assert len(db.execute("SELECT id FROM saas_tenant_audit_events WHERE action='hot_order_deal_linked'")) == 1


def test_kommo_order_uses_tenant_and_deal_visibility(deal_workspace, db):
    kommo = {'source':'kommo','id':'1234'}
    db.execute("""INSERT INTO saas_crm_deals(tenant_id,kommo_lead_id,name) VALUES(%s,1234,'Imported deal')""",(A,))
    db.commit()
    with db.cursor() as cur:
        owner = read_access_profile(cur,A,11)
    created = orders.create_order(owner,command(deal=kommo))
    order_query = {'relation':'order','order_id':created['id']}
    assert links.read_relation(PROFILE,order_query)['deal'] == kommo
    viewer = {'tenant_id':A,'telegram_id':33}
    db.execute("UPDATE saas_hot_orders SET created_by=33 WHERE tenant_id=%s AND id=%s",(A,created['id']))
    db.commit()
    with pytest.raises(orders.TenantHotOrderError) as denied:
        links.read_relation(viewer,order_query)
    assert denied.value.status == 404
