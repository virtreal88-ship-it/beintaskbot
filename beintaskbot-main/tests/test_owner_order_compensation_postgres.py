from uuid import uuid4
import pytest
import psycopg
from psycopg.rows import dict_row
from test_connect_channel_multiprocess import database, db
from test_tenant_support_inbox import A, B
import tenant_hot_order_compensation as plan
import tenant_hot_order_completion as completion
import tenant_hot_order_schema as schema
import tenant_finance_schema as finance
import tenant_platform as platform
from tenant_hot_orders import TenantHotOrderError


def test_plan_scope_and_once_on_owner_confirmation(db,monkeypatch):
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
    def connect():return psycopg.connect(db.dsn,row_factory=dict_row)
    monkeypatch.setattr(platform,'_connect',connect)
    monkeypatch.setattr(completion,'_connect',connect)
    monkeypatch.setattr(schema,'_ready',False)
    monkeypatch.setattr(finance,'_ready',False)
    schema.ensure_hot_order_schema(db)
    db.execute("INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name) VALUES(%s,31,'admin','Executor'),(%s,32,'admin','Other')",(A,A))
    db.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
                   VALUES(%s,'hot_orders','{"services":[{"id":"repair","name":"Repair"}],"completion_requires_admin":false}')""",(A,))
    import json
    for tenant,actors in ((A,(11,31,32)),(B,(22,))):
        db.execute("INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value) VALUES(%s,'members',%s::jsonb)",
                   (tenant,json.dumps({str(actor):{'access_scopes':{'hot_orders':{'view':'all','update':'all'}}} for actor in actors})))
    orders=[]
    for state in ('claimed','completed'):
        ident=str(uuid4());orders.append(ident)
        db.execute("""INSERT INTO saas_hot_orders(tenant_id,id,request_id,fingerprint,status,service_id,client_name,
                   description,created_by,claimed_by,responsible_id,reward_minor,price_minor)
                   VALUES(%s,%s,%s,'fixture',%s,'repair','Synthetic','Synthetic',31,31,31,2500,40000)""",
                   (A,ident,str(uuid4()),state))
    db.commit()
    order,legacy=orders
    owner={'tenant_id':A,'telegram_id':11}; worker={'tenant_id':A,'telegram_id':31}
    def save(entries,v):return plan.access(owner,order,{'expected_revision':v,'entries':entries})
    opened=plan.access(owner,order)
    assert opened['editable'] and not opened['explicit']
    assert not plan.access(owner,legacy)['editable']
    for user,status in ((worker,403),({'tenant_id':B,'telegram_id':22},404)):
        with pytest.raises(TenantHotOrderError) as err:plan.access(user,order)
        assert err.value.status==status
    entries=[{'employee_id':'31','mode':'fixed','value':'10'},{'employee_id':'32','mode':'percent','value':'7.5'}]
    with pytest.raises(TenantHotOrderError):save([{'employee_id':'22','mode':'fixed','value':'20'}],opened['revision'])
    planned=save(entries,opened['revision'])
    assert [x['amount'] for x in planned['entries']]==['10.00','30.00']
    with pytest.raises(TenantHotOrderError):save([],opened['revision'])
    cleared=save([],planned['revision']); assert not cleared['explicit']
    planned=save(entries,cleared['revision'])
    def command(who,action,version,**extra):
        return completion.completion_command(who,{'order_id':order,'action':action,'expected_updated_at':version,
            'request_id':str(uuid4()),**extra})
    submitted=command(worker,'complete',planned['revision'],result_text='Synthetic done')
    assert submitted['status']=='submitted'
    assert not db.execute('SELECT id FROM saas_finance_entries WHERE hot_order_id=%s',(order,));db.commit()
    with pytest.raises(TenantHotOrderError):command(worker,'approve',submitted['updated_at'])
    completed=command(owner,'approve',submitted['updated_at'])
    assert completed['status']=='completed'
    with pytest.raises(TenantHotOrderError):command(owner,'approve',submitted['updated_at'])
    assert not plan.access(owner,order)['editable']
    assert db.execute('SELECT p.member_id,e.amount_minor FROM saas_hot_order_plan_credits p JOIN saas_finance_entries e ON (p.tenant_id,p.entry_id)=(e.tenant_id,e.id) WHERE p.order_id=%s ORDER BY p.member_id',(order,))==[
        {'member_id':31,'amount_minor':1000},{'member_id':32,'amount_minor':3000}]
    assert not db.execute('SELECT id FROM saas_finance_entries WHERE hot_order_id=%s',(legacy,));db.commit()

    import asyncio
    import logging
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    import tenant_hot_order_card as card
    import tenant_hot_orders as orders_api
    from tenant_hot_order_api import HotOrderApiContext, handler
    from tenant_policy import TenantPolicy
    from tenant_scoped_access_store import read_access_profile
    monkeypatch.setattr(card,'_connect',connect)
    user=11
    def member(_,**kwargs):
        with connect() as conn,conn.cursor() as cur:
            return read_access_profile(cur,A,user)
    async def mounted():
        nonlocal user
        origin='https://fixture.invalid'
        endpoint='/api/platform/hot-orders'
        app=web.Application()
        route=handler(HotOrderApiContext(member,TenantPolicy,orders_api.list_orders,orders_api.create_order,
            orders_api.change_order,completion.completion_command,origin,orders_api.TenantHotOrderError,logging.getLogger(__name__)))
        app.router.add_route('*',endpoint,route)
        async with TestClient(TestServer(app)) as client:
            async def get(relation,code):
                response=await client.get(endpoint,params={'expected_tenant_id':A,
                    'expected_user_id':str(user),'relation':relation,'order_id':order})
                assert response.status==code,await response.text()
                return await response.json()
            panel=(await get('compensation',200))['compensation']
            assert panel['recorded'] and panel['explicit'] and not panel['editable']
            assert (await get('detail',200))['can_manage_compensation'] is True
            user=31
            await get('compensation',403)
            detail=await get('detail',200)
            assert 'can_manage_compensation' not in detail
            representation=detail['order']
            assert representation['own_compensation_amount']=='10.00'
            assert representation['own_compensation_accrued'] is True
            assert 'compensation_plan' not in representation
            res=await client.post(endpoint,headers={'Origin':origin},json={'expected_tenant_id':A,
                'expected_user_id':'31','action':'save_compensation','order_id':order,
                'expected_revision':panel['revision'],'entries':[]})
            assert res.status==403
    asyncio.run(mounted())
