"""Mounted owner-only Orders approval, settings and outbox on disposable PostgreSQL."""
import asyncio
import logging
from uuid import uuid4

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import psycopg
from psycopg.rows import dict_row

from test_connect_channel_multiprocess import database, db
from test_tenant_support_inbox import A, B
import tenant_hot_orders as orders
import tenant_hot_order_completion as completion
import tenant_hot_order_card as card
import tenant_hot_order_outbox as outbox
import tenant_hot_order_schema as schema
import tenant_finance_schema as finance_schema
import tenant_workflow_store as workflow
from tenant_hot_order_api import HotOrderApiContext, handler
from tenant_workflow_api import WorkflowApiContext, handlers
from tenant_policy import TenantPolicy
from tenant_scoped_access_store import read_access_profile


def test_owner_review_mode_is_canonical_scoped_and_atomic(db, monkeypatch):
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
    def connect():
        return psycopg.connect(db.dsn,row_factory=dict_row)
    for module in (orders,completion,card,outbox,workflow):
        monkeypatch.setattr(module,'_connect',connect)
    monkeypatch.setattr(schema,'_ready',False)
    monkeypatch.setattr(finance_schema,'_ready',False)
    schema.ensure_hot_order_schema(db)
    db.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name)
        VALUES (%s,31,'admin','Executor'),(%s,32,'admin','Admin'),(%s,33,'owner','Stale owner'),
               (%s,41,'admin','Executor'),(%s,42,'admin','Admin')""",(A,A,A,B,B))
    import json
    for tenant, members in ((A,(11,31,32,33)),(B,(22,41,42))):
        prefs = {str(actor):{'access_scopes':{'hot_orders':{'view':'all','update':'all'}},
                 'notifications':{'hot_order_completion_requested':{'telegram':True},
                                  'hot_order_completion_decided':{'telegram':True}}} for actor in members}
        db.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
                      VALUES (%s,'members',%s::jsonb)""",(tenant,json.dumps(prefs)))
    db.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
        VALUES (%s,'hot_orders','{"completion_requires_admin":true,"services":[{"id":"repair","name":"Repair"}]}')""",(A,))

    def seed(tenant,executor,status='claimed'):
        order=uuid4()
        db.execute("""INSERT INTO saas_hot_orders(tenant_id,id,request_id,fingerprint,status,service_id,
            client_name,description,created_by,claimed_by,responsible_id,reward_minor)
            VALUES (%s,%s,%s,'fixture',%s,'repair','Synthetic','Synthetic',%s,%s,%s,2500)""",
            (tenant,order,uuid4(),status,executor,executor,executor))
        return str(order)
    old_self=seed(A,11,'submitted')
    owner_job=seed(A,11)
    submitted=seed(A,31)
    rejection=seed(A,31)
    legacy=seed(B,41)
    db.commit()

    def current(tenant,user):
        with connect() as conn,conn.cursor() as cur:
            return read_access_profile(cur,tenant,user)
    monkeypatch.setattr(workflow,'_member',current)
    actor={'tenant':A,'id':11}
    def member(_,owner_only=False):
        current_profile=current(actor['tenant'],actor['id'])
        return current_profile if current_profile and (not owner_only or current_profile['role']=='owner') else None

    async def run():
        log=logging.getLogger(__name__)
        app=web.Application()
        endpoint='/api/platform/hot-orders'; config='/api/platform/workflow'; origin='https://fixture.invalid'
        api=handler(HotOrderApiContext(member,TenantPolicy,orders.list_orders,orders.create_order,orders.change_order,
                    completion.completion_command,origin,orders.TenantHotOrderError,log))
        settings=handlers(WorkflowApiContext(member,workflow.list_tenant_workflow_config,workflow.save_tenant_workflow_config,
                          None,{},workflow.TenantPlatformError,log))['config']
        app.router.add_get(endpoint,api);app.router.add_post(endpoint,api)
        app.router.add_post(config,settings)
        async with TestClient(TestServer(app)) as client:
            def context():
                return {'expected_tenant_id':actor['tenant'],'expected_user_id':str(actor['id'])}
            async def post(path,data,code):
                res=await client.post(path,json=data,headers={'Origin':origin})
                assert res.status==code,await res.text()
                return await res.json()
            async def detail(order_id):
                r=await client.get(endpoint,params={**context(),'relation':'detail','order_id':order_id})
                assert r.status==200,await r.text()
                return (await r.json())['order']
            async def change(action,order,code=200,request_id=None,**more):
                return await post(endpoint,{**context(),'action':action,'order_id':order['id'],
                    'expected_updated_at':order['updated_at'],'request_id':request_id or str(uuid4()),**more},code)
            mode={'policies':{'hot_orders':{'completion_reviewer':'owner'}}}
            blocked=await post(config,mode,400)
            assert blocked['error']=='hot_order_owner_has_pending_self_review'
            db.execute("UPDATE saas_hot_orders SET archived_at=now() WHERE tenant_id=%s AND id=%s",(A,old_self))
            db.commit()
            actor['id']=33
            await post(config,mode,400) # even a noncanonical row with the owner role cannot configure
            actor['id']=11
            saved=await post(config,mode,200)
            settings_value=next(p['value'] for p in saved['policies'] if p['policy_key']=='hot_orders')
            assert settings_value['completion_reviewer']=='owner' and settings_value['services'][0]['id']=='repair'
            saved=await post(config,{'policies':{'hot_orders':{'completion_requires_admin':False,
                                'services':settings_value['services']}}},200)
            assert next(p['value'] for p in saved['policies'] if p['policy_key']=='hot_orders')['completion_reviewer']=='owner'
            denied=await change('complete',await detail(owner_job),409,result_text='Not submitted')
            assert denied['code']=='hot_order_owner_self_review_forbidden'
            assert (await detail(owner_job))['status']=='claimed'
            actor['id']=31
            first=(await change('complete',await detail(submitted),result_text='Synthetic done'))['order']
            second=(await change('complete',await detail(rejection),result_text='Synthetic review'))['order']
            assert first['status']==second['status']=='submitted'
            assert not db.execute('SELECT id FROM saas_finance_entries WHERE hot_order_id IS NOT NULL')
            db.commit()
            events=db.execute("SELECT id,target_recipient FROM saas_hot_order_events WHERE tenant_id=%s AND event='hot_order_completion_requested'",(A,))
            assert len(events)==2 and all(x['target_recipient']==11 for x in events)
            # A stale delivery from before policy change must not be sent to a former reviewer.
            db.execute("""INSERT INTO saas_hot_order_deliveries(tenant_id,event_id,recipient_id,channel)
                VALUES(%s,%s,32,'telegram')""",(A,events[0]['id']))
            db.commit()
            assert outbox.expand_events()==2
            sent=[]
            while delivery:=outbox.claim_delivery('telegram'):
                if delivery['send']:
                    sent.append(delivery['recipient_id'])
            assert sent==[11,11]
            for uid in (31,32,33):
                actor['id']=uid
                assert not (await detail(submitted))['actions']['approve']
                await change('approve',first,403)
                await change('reject',second,403,reason='Denied')
                denied=await client.get(endpoint,params={**context(),'approvals':'1'})
                assert denied.status==403
            actor['id']=11
            page=await client.get(endpoint,params={**context(),'approvals':'1'})
            assert page.status==200 and {r['id'] for r in (await page.json())['orders']}=={submitted,rejection}
            assert (await detail(submitted))['actions']['approve']
            key=str(uuid4())
            approved=(await change('approve',first,request_id=key))['order']
            assert approved['status']=='completed' and approved['reward_entry_id']
            assert (await change('approve',first,request_id=key))['order']==approved
            assert (await change('reject',second,reason='Synthetic reason'))['order']['status']=='claimed'
            decisions=db.execute("SELECT target_recipient FROM saas_hot_order_events WHERE tenant_id=%s AND event='hot_order_completion_decided'",(A,))
            assert [r['target_recipient'] for r in decisions]==[31,31]
            db.commit()
            actor.update(tenant=B,id=41)
            legacy_pending=(await change('complete',await detail(legacy),result_text='Existing behavior'))['order']
            actor['id']=42
            assert (await change('approve',legacy_pending))['order']['status']=='completed'
    asyncio.run(run())
    assert len(db.execute("SELECT id FROM saas_finance_entries WHERE tenant_id=%s AND hot_order_id IS NOT NULL",(A,)))==1
    assert db.execute("""SELECT payload->'hot_order_completion_reviewer' AS transition FROM saas_tenant_audit_events
        WHERE tenant_id=%s AND action='workflow_updated' AND payload ? 'hot_order_completion_reviewer'""",(A,))==[
        {'transition':{'from':'existing','to':'owner'}}]
