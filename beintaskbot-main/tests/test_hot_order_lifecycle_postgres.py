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
import tenant_finance_schema as finance_schema
import tenant_hot_orders as orders
from tenant_policy import TenantPolicy
from tenant_scoped_access_store import read_access_profile


def test_order_executor_locked_reopen_and_scoped_preferences(db, monkeypatch):
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
    def connect():
        return psycopg.connect(db.dsn,row_factory=dict_row)
    for module in (orders,card,complete):
        monkeypatch.setattr(module,'_connect',connect)
    monkeypatch.setattr(schema,'_ready',False)
    monkeypatch.setattr(finance_schema,'_ready',False)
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
    processing=seed(A,'claimed',31,31)
    cancelled=seed(A,'cancelled',31)
    unavailable=seed(A,'cancelled',33)
    unassigned=seed(A,'cancelled')
    submitted=seed(A,'submitted',11,11)
    completed=seed(A,'completed',31,31)
    open_id=seed(A,'open')
    archived=seed(A,'claimed',31,31,True)
    foreign=seed(B,'cancelled',22)
    db.commit()
    original=db.execute('SELECT claimed_at FROM saas_hot_orders WHERE tenant_id=%s AND id=%s',(A,processing))[0]['claimed_at']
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
            actor['id']=31
            before=(await get(relation='detail',order_id=processing))['order']
            assert before['actions']['complete']
            assert (await get(relation='assignees',order_id=processing))['assignees']==[]
            update={'order_id':processing,'expected_updated_at':before['updated_at'],'description':'Synthetic order',
                    'address':'','price':None}
            for viewer in (31,11):
                actor['id']=viewer
                for forbidden in (None,11,22,32,33):
                    await post('update',409,**update,request_id=str(uuid4()),responsible_id=forbidden)
            assert processing not in {r['id'] for r in (await get(status='active',mine='1'))['orders']}
            actor['id']=31
            assert processing in {r['id'] for r in (await get(status='active',mine='1'))['orders']}
            unchanged=(await get(relation='detail',order_id=processing))['order']
            assert unchanged['responsible_id']=='31' and unchanged['claimed_by']==31 and unchanged['updated_at']==before['updated_at']
            assert (await get(relation='preferences'))['preferences']=={'status':'active','mine':False}
            await post('save_preferences',400,status_filter_invalid=True)
            await asyncio.gather(post('save_preferences',status='cancelled'),post('save_preferences',mine=True))
            assert (await get(relation='preferences'))['preferences']=={'status':'cancelled','mine':True}
            actor['id']=32
            assert (await get(relation='preferences'))['preferences']=={'status':'active','mine':False}
            # View-only actor may set own presentation preferences but cannot reopen.
            await post('save_preferences',mine=True)
            old=(await get(relation='detail',order_id=cancelled))['order']
            assert not old['actions']['reopen']
            await post('reopen',403,order_id=cancelled,expected_updated_at=old['updated_at'])
            actor['id']=11
            assert (await get(relation='preferences'))['preferences']=={'status':'active','mine':False}
            blocked=(await get(relation='detail',order_id=unavailable))['order']
            await post('reopen',409,order_id=unavailable,expected_updated_at=blocked['updated_at'])
            assert (await get(relation='detail',order_id=unavailable))['order']['status']=='cancelled'
            await post('reopen',400,order_id=cancelled,expected_updated_at=old['updated_at'],responsible_id=11)
            for ident, code in ((completed,409),(foreign,404)):
                await post('reopen',code,order_id=ident,expected_updated_at=old['updated_at'])
            result=(await post('reopen',order_id=cancelled,expected_updated_at=old['updated_at']))['order']
            assert result['status']=='claimed' and result['claimed_by']==31 and result['responsible_id']=='31'
            assert result['result_text']=='Previous result' and result['review_reason']=='Previous review'
            assert result['reward_amount']=='25.00' and result['reward_entry_id'] is None
            await post('reopen',409,order_id=cancelled,expected_updated_at=old['updated_at'])
            free=(await get(relation='detail',order_id=unassigned))['order']
            assert (await post('reopen',order_id=unassigned,expected_updated_at=free['updated_at']))['order']['claimed_by']==11
    asyncio.run(run())
    assert db.execute('SELECT claimed_at FROM saas_hot_orders WHERE tenant_id=%s AND id=%s',(A,processing))[0]['claimed_at']==original
    assert not db.execute('SELECT id FROM saas_hot_order_events')
    assert not db.execute('SELECT id FROM saas_finance_entries WHERE hot_order_id IS NOT NULL')
    assert not db.execute("SELECT id FROM saas_tenant_audit_events WHERE action='hot_order_reassign'")
    assert len(db.execute("SELECT id FROM saas_tenant_audit_events WHERE action='hot_order_reopen'"))==2
