"""Order lifecycle and list preferences through the actual HTTP boundary; no external actions."""
import asyncio
import logging
from uuid import uuid4

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import psycopg
from psycopg.rows import dict_row

from test_connect_channel_multiprocess import database, db
from test_tenant_support_inbox import A, B
from tenant_hot_order_api import HotOrderApiContext, handler
from tenant_hot_order_completion import completion_command as completion
import tenant_hot_order_card as card
import tenant_hot_order_completion as complete
import tenant_hot_order_schema as schema
import tenant_hot_orders as orders
from tenant_policy import TenantPolicy
from tenant_scoped_access_store import read_access_profile


def test_scoped_orders_status_and_preferences(db, monkeypatch):
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
    def connect():
        return psycopg.connect(db.dsn,row_factory=dict_row)
    for module in (orders,card,complete):
        monkeypatch.setattr(module,'_connect',connect)
    monkeypatch.setattr(schema,'_ready',False)
    schema.ensure_hot_order_schema(db)
    db.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,active)
      VALUES(%s,31,'master','Executor',true),(%s,32,'master','Viewer',true),(%s,33,'master','Inactive',false)""",(A,A,A))
    db.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
      VALUES (%s,'members','{"31":{"access_scopes":{"hot_orders":{"view":"all","update":"all"}}},
        "32":{"access_scopes":{"hot_orders":{"view":"all","update":"none"}}}}')""",(A,))

    def seed(tenant,status,responsible=None,claimant=None,archived=False):
        ident=uuid4()
        db.execute("""INSERT INTO saas_hot_orders
          (tenant_id,id,request_id,fingerprint,status,service_id,client_name,description,created_by,
           archived_at,claimed_at,claimed_by,responsible_id,result_text,review_reason,reward_minor)
          VALUES(%s,%s,%s,'fixture',%s,'synthetic','Synthetic','Synthetic order',%s,
            CASE WHEN %s THEN now() END,CASE WHEN %s::bigint IS NOT NULL THEN now()-interval '1 day' END,
            %s,%s,'Previous result','Previous review',2500)""",
          (tenant,ident,uuid4(),status,11 if tenant==A else 22,archived,claimant,claimant,responsible))
        return str(ident)
    processing=seed(A,'claimed',11,11)
    cancelled=seed(A,'cancelled',31)
    unavailable=seed(A,'cancelled',33)
    unassigned=seed(A,'cancelled')
    submitted=seed(A,'submitted',11,11)
    completed=seed(A,'completed',31,31)
    open_id=seed(A,'open')
    archived=seed(A,'claimed',31,31,True)
    foreign=seed(B,'cancelled',22)
    db.commit()
    actor={'tenant':A,'id':11}
    def member(_):
        with connect() as conn,conn.cursor() as cur:
            return read_access_profile(cur,actor['tenant'],actor['id'])

    async def run():
        app=web.Application()
        endpoint='/api/platform/hot-orders'
        origin='https://fixture.invalid'
        route=handler(HotOrderApiContext(member,TenantPolicy,orders.list_orders,orders.create_order,
                    orders.change_order,completion,origin,orders.TenantHotOrderError,logging.getLogger(__name__)))
        app.router.add_get(endpoint,route)
        app.router.add_post(endpoint,route)
        async with TestClient(TestServer(app)) as client:
            def context():
                return {'expected_tenant_id':actor['tenant'],'expected_user_id':str(actor['id'])}
            async def get(**query):
                res=await client.get(endpoint,params={**context(),**query})
                assert res.status==200,await res.text()
                return await res.json()
            async def post(action,http_status=200,**data):
                res=await client.post(endpoint,json={**context(),'action':action,**data},headers={'Origin':origin})
                assert res.status==http_status,await res.text()
                return await res.json()
            listed=await get(status='active',mine='0',limit='1',offset='1')
            assert listed['total']==3 and listed['open_count']==1 and len(listed['orders'])==1
            assert {r['id'] for r in (await get(status='active'))['orders']}=={processing,submitted,open_id}
            assert {r['id'] for r in (await get(status='cancelled'))['orders']}=={cancelled,unavailable,unassigned}
            assert {r['id'] for r in (await get(status='completed'))['orders']}=={completed}
            assert all(r['id'] not in (archived,foreign) for r in (await get(status='all'))['orders'])
            assert (await get(status='active',mine='1'))['total']==2
            assert (await get(status='completed',mine='1'))['total']==0
            actor['id']=31
            assert (await get(status='completed',mine='1'))['total']==1
            assert (await get(relation='preferences'))['preferences']=={'status':'active','mine':False}
            await post('save_preferences',400,status_filter_invalid=True)
            await asyncio.gather(post('save_preferences',status='cancelled'),post('save_preferences',mine=True))
            assert (await get(relation='preferences'))['preferences']=={'status':'cancelled','mine':True}
            actor['id']=32
            assert (await get(relation='preferences'))['preferences']=={'status':'active','mine':False}
            # View-only actors can persist only their own presentation preferences.
            await post('save_preferences',mine=True)
            actor['id']=11
            assert (await get(relation='preferences'))['preferences']=={'status':'active','mine':False}
            actor['tenant'],actor['id']=B,22
            assert (await get(relation='preferences'))['preferences']=={'status':'active','mine':False}
            response=await client.get(endpoint,params={'expected_tenant_id':A,'expected_user_id':'11','status':'active'})
            assert response.status==409
    asyncio.run(run())
    assert not db.execute('SELECT id FROM saas_hot_order_events')


def test_order_deadline_order_applies_across_pages_and_keeps_undated_last(db, monkeypatch):
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
    def connect():
        return psycopg.connect(db.dsn,row_factory=dict_row)
    monkeypatch.setattr(orders,'_connect',connect)
    monkeypatch.setattr(schema,'_ready',False)
    schema.ensure_hot_order_schema(db)

    def seed(tenant, actor, due, created):
        order_id=uuid4()
        db.execute('''INSERT INTO saas_hot_orders(tenant_id,id,request_id,fingerprint,status,service_id,
            client_name,description,created_by,reward_minor,due_date,created_at)
            VALUES (%s,%s,%s,'fixture','open','repair','Synthetic','',%s,0,%s,%s)''',
            (tenant,order_id,uuid4(),actor,due,created))
        return str(order_id)

    missing=seed(A,11,None,'2030-01-08')
    later=seed(A,11,'2030-01-07','2030-01-03')
    due_tie_old=seed(A,11,'2030-01-02','2030-01-01')
    due_tie_new=seed(A,11,'2030-01-02','2030-01-02')
    seed(B,22,'2029-12-31','2030-01-01')
    db.commit()
    with connect() as conn,conn.cursor() as cur:
        owner=read_access_profile(cur,A,11)
    first=orders.list_orders(owner,limit=2,offset=0,status='active')
    second=orders.list_orders(owner,limit=2,offset=2,status='active')
    assert first['total']==second['total']==4
    assert [row['id'] for row in first['orders']]==[due_tie_new,due_tie_old]
    assert [row['id'] for row in second['orders']]==[later,missing]
