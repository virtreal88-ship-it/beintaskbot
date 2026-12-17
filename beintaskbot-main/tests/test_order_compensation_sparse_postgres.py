"""Isolated PostgreSQL + ordinary mounted workflow HTTP, no financial/provider writes."""
import asyncio
import json
import logging

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import psycopg
from psycopg.rows import dict_row

from tenant_platform_core import TenantPlatformError
from tenant_workflow_api import WorkflowApiContext, handlers
from tenant_workflow_store import save_tenant_workflow_config
from test_connect_channel_multiprocess import database  # noqa: F401
from test_tenant_support_inbox import A, B, db  # noqa: F401

ORIGIN='https://fixture-orders.invalid'


def test_sparse_boolean_save_skips_legacy_pipeline_and_preserves_policies(db,monkeypatch):
    import tenant_workflow_store
    connect=lambda:psycopg.connect(db.dsn,row_factory=dict_row)
    monkeypatch.setattr(tenant_workflow_store,'_connect',connect)
    unchanged={'services':[{'id':'opaque-legacy-service','installation_rates':{'bad-legacy-city':'fixture'}}],
               'completion_reviewer':'existing','locations':[{'id':'legacy','delivery_reward_amount':'12.34'}]}
    with connect() as conn:
        conn.execute("INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name,settings) VALUES(%s,'native-opaque-x','Fixture pipeline', '{\"unchanged\":true}')",(A,))
        conn.execute("INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name) VALUES(%s,'native-opaque-x','stage-opaque','Fixture stage')",(A,))
        for tenant,key,value in [(A,'hot_orders',unchanged),(A,'finance',{'sentinel':'leave me'}),(B,'hot_orders',{'other':True})]:
            conn.execute("INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value,updated_by) VALUES(%s,%s,%s::jsonb,NULL)",(tenant,key,json.dumps(value)))
    def snapshot():
        with connect() as conn:
            return {table:conn.execute(f"SELECT to_jsonb(r) AS row FROM {table} r ORDER BY to_jsonb(r)::text").fetchall()
                for table in ('saas_tenant_pipelines','saas_tenant_pipeline_stages','saas_tenant_workflow_policies')}
    before=snapshot()
    def forbidden(*args,**kwargs):
        raise AssertionError('sparse toggle touched the broad workflow or provider')
    context=WorkflowApiContext(member=lambda request,owner_only:{'tenant_id':A,'telegram_id':11,'role':'owner'}
       if request.headers.get('X-Fixture-Owner')=='yes' else None,
       load_workflow=forbidden,save_workflow=save_tenant_workflow_config,crm_request=forbidden,
       role_permissions={},platform_error=TenantPlatformError,logger=logging.getLogger(__name__),canonical_origin=ORIGIN)
    app=web.Application()
    app.router.add_post('/api/platform/workflow',handlers(context)['config'])
    body={'expected_tenant_id':A,'expected_user_id':'11','order_compensation':{'expected':False,'enabled':True}}
    async def run():
        async with TestClient(TestServer(app)) as client:
            path='/api/platform/workflow'
            headers={'X-Fixture-Owner':'yes','Origin':ORIGIN}
            res=await client.post(path,headers=headers,json={
                'pipelines':[{'pipeline_id':'native-opaque-x','name':'Fixture'}],'policies':{'hot_orders':{'compensation_enabled':True}},
                'expected_tenant_id':A,'expected_user_id':'11'})
            assert res.status==400 and 'Vərəq ID-si düzgün deyil' in (await res.json())['error']
            cases=[
                (body,{'Origin':ORIGIN},403),(body,{**headers,'Origin':'https://wrong.invalid'},403),
                ({**body,'expected_user_id':'12'},headers,409),({**body,'expected_tenant_id':B},headers,409),
                ({**body,'policies':{'finance':{'change':True}}},headers,400),
                ({**body,'order_compensation':{'expected':False,'enabled':'true'}},headers,400),
            ]
            for payload,head,status in cases:
                res=await client.post(path,headers=head,json=payload)
                assert res.status==status,await res.text()
            assert snapshot()==before
            res=await client.post(path,headers=headers,json=body)
            assert res.status==200,await res.text()
            assert await res.json()=={'success':True,'order_compensation':{'tenant_id':A,'actor_id':'11','compensation_enabled':True}}
            assert (await client.post(path,headers=headers,json=body)).status==409
    monkeypatch.setattr(tenant_workflow_store,'_member',lambda *_:{'role':'owner'})
    asyncio.run(run())
    after=snapshot()
    assert after['saas_tenant_pipelines']==before['saas_tenant_pipelines']
    assert after['saas_tenant_pipeline_stages']==before['saas_tenant_pipeline_stages']
    policies={(it['row']['tenant_id'],it['row']['policy_key']):it['row'] for it in after['saas_tenant_workflow_policies']}
    for it in before['saas_tenant_workflow_policies']:
        k=(it['row']['tenant_id'],it['row']['policy_key'])
        if k==(A,'hot_orders'):
            assert policies[k]['value']=={**unchanged,'compensation_enabled':True}
        else:
            assert policies[k]==it['row']
    with connect() as conn:
        logs=conn.execute("""SELECT payload FROM saas_tenant_audit_events WHERE tenant_id=%s AND action='workflow_updated'
                           AND payload ? 'hot_order_compensation'""",(A,)).fetchall()
        assert logs==[{'payload':{'pipelines':0,'stages':0,'policy_keys':['hot_orders'],
                                   'hot_order_compensation':{'from':False,'to':True}}}]
