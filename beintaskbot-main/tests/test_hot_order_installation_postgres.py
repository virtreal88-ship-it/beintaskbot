"""Owner-approved installation credit and subsequent project through the mounted Orders API."""
import asyncio
import logging
from uuid import uuid4

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import psycopg
from psycopg.rows import dict_row

from test_connect_channel_multiprocess import database, db
from test_tenant_support_inbox import A, B
import tenant_finance_schema as finance
import tenant_hot_order_card as card
import tenant_hot_order_completion as workflow
import tenant_hot_order_schema as schema
import tenant_hot_orders as orders
import tenant_workflow_store as config
from tenant_hot_order_api import HotOrderApiContext, handler
from tenant_workflow_api import WorkflowApiContext, handlers
from tenant_policy import TenantPolicy
from tenant_scoped_access_store import read_access_profile


def test_installation_ledger_project_and_tenant_authority(db, monkeypatch):
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')

    def connect():
        return psycopg.connect(db.dsn,row_factory=dict_row)

    def profile(tenant, actor):
        with connect() as conn,conn.cursor() as cur:
            return read_access_profile(cur, tenant, actor)

    for module in (orders,card,workflow,config):
        monkeypatch.setattr(module,'_connect',connect)
    monkeypatch.setattr(config,'_member',profile)
    monkeypatch.setattr(schema,'_ready',False)
    monkeypatch.setattr(finance, '_ready', False)
    schema.ensure_hot_order_schema(db)
    db.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,active)
      VALUES(%s,31,'master','Installer',true),(%s,32,'master','Project manager',true),
        (%s,33,'master','No execution',true),(%s,34,'master','Disabled',false)""",(A,A,A,A))
    db.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
        VALUES (%s,'members','{"31":{"access_scopes":{"hot_orders":{"view":"all","update":"all"}}},
        "32":{"access_scopes":{"hot_orders":{"view":"all","update":"all"}}},
        "33":{"access_scopes":{"hot_orders":{"view":"all","update":"none"}}},
        "34":{"access_scopes":{"hot_orders":{"view":"all","update":"all"}}}}')""",(A,))
    db.commit()

    base = {'completion_requires_admin':False,'locations':[
        {'id':'baku','name':'Bakı','delivery_reward_amount':'3.25'},
        {'id':'sumqayit','name':'Sumqayıt','delivery_reward_amount':'0.00'},
        {'id':'absheron','name':'Abşeron','delivery_reward_amount':''},
    ],'services':[
        {'id':'installation','name':'Installation','reward_amount':'91.00','installation_rates':{'baku':'24.50'}},
        {'id':'unpriced','name':'Unpriced','installation_rates':{}},
        {'id':'normal','name':'Normal','reward_amount':'7.00'},
    ]}

    def store(settings, owner=11):
        return config.save_tenant_workflow_config(tenant_id=A,owner_id=owner,policies={'hot_orders':settings})

    from tenant_platform import TenantPlatformError
    import pytest
    with pytest.raises(TenantPlatformError):
        store(base,31)
    bad={**base,'services':[{**base['services'][0],'installation_rates':{'unknown':'9'}}]}
    with pytest.raises(TenantPlatformError):
        store(bad)
    store(base)
    assert orders.authorize(profile(A,31)).capabilities()['services'][0].get('installation_rates') is None
    assert 'delivery_reward_amount' not in orders.authorize(profile(A,31)).capabilities()['locations'][0]
    assert not orders.authorize(profile(A,11)).capabilities()['compensation_enabled']
    assert 'delivery_reward_amount' not in orders.authorize(profile(A,11)).capabilities()['locations'][0]
    with pytest.raises(TenantPlatformError):
        store({'compensation_enabled':'true'})
    with pytest.raises(TenantPlatformError):
        store({'compensation_enabled':True},31)
    config.save_tenant_workflow_config(tenant_id=B,owner_id=22,policies={'hot_orders':base})
    actor={'tenant':A,'id':11}

    async def run():
        app=web.Application()
        endpoint='/api/platform/hot-orders'; origin='https://fixture.invalid'
        route=handler(HotOrderApiContext(lambda _:profile(actor['tenant'],actor['id']),TenantPolicy,orders.list_orders,
            orders.create_order,orders.change_order,workflow.completion_command,origin,orders.TenantHotOrderError,logging.getLogger(__name__)))
        app.router.add_get(endpoint,route)
        app.router.add_post(endpoint,route)
        def workflow_owner(_,owner_only=False):
            value=profile(actor['tenant'],actor['id'])
            return value if value and (not owner_only or value['role']=='owner') else None
        app.router.add_post('/api/platform/workflow',handlers(WorkflowApiContext(
            workflow_owner,config.list_tenant_workflow_config,config.save_tenant_workflow_config,
            None,{},TenantPlatformError,logging.getLogger(__name__)))['config'])
        async with TestClient(TestServer(app)) as client:
            def context():
                return {'expected_tenant_id':actor['tenant'],'expected_user_id':str(actor['id'])}
            async def get(http=200,**query):
                res=await client.get(endpoint,params={**context(),**query})
                assert res.status==http,await res.text()
                return await res.json()
            async def post(action,http=200,**data):
                res=await client.post(endpoint,json={**context(),'action':action,**data},headers={'Origin':origin})
                assert res.status==http,await res.text()
                return (await res.json()).get('order')
            async def create(service='installation',**extra):
                return await post('create',service_id=service,request_id=extra.pop('request_id',str(uuid4())),client_name='Synthetic',
                    description='Synthetic order',responsible_id=31,price='321.00',**extra)
            async def command(action,row,http=200,**fields):
                payload={'request_id':str(uuid4()),'order_id':row['id'],'expected_updated_at':row['updated_at']}
                return await post(action,http,**(payload|fields))
            async def move(row,location):
                return await command('update',row,description=row['description'],address=row['address'],
                                     price=row.get('price'),location_id=location)

            legacy_off=await create(location_id='baku')
            assert 'installation_stage' not in legacy_off and legacy_off['reward_amount']=='91.00'
            stored_off=db.execute('SELECT compensation_v2,delivery_reward_minor,installation_rates FROM saas_hot_orders WHERE id=%s',(legacy_off['id'],))[0]
            assert stored_off=={'compensation_v2':False,'delivery_reward_minor':None,'installation_rates':None}
            actor['id']=31
            legacy_off=await post('claim',order_id=legacy_off['id'])
            legacy_off=await command('complete',legacy_off,result_text='Uses prior workflow')
            assert legacy_off['status']=='completed'
            assert db.execute('SELECT amount_minor FROM saas_finance_entries WHERE hot_order_id=%s',(legacy_off['id'],))==[{'amount_minor':9100}]
            db.commit()
            actor['id']=11
            activation={'policies':{'hot_orders':{'compensation_enabled':True}}}
            for bad in ({},{'expected_tenant_id':B,'expected_user_id':'11'},
                        {'expected_tenant_id':A,'expected_user_id':'22'}):
                res=await client.post('/api/platform/workflow',json={**activation,**bad})
                assert res.status==409,await res.text()
            assert not orders.authorize(profile(A,11)).capabilities()['compensation_enabled']
            res=await client.post('/api/platform/workflow',json={**activation,**context()})
            assert res.status==200,await res.text()
            assert orders.authorize(profile(A,11)).capabilities()['locations'][0]['delivery_reward_amount']=='3.25'
            actor.update(tenant=B,id=22)
            foreign_off=await post('create',service_id='installation',request_id=str(uuid4()),client_name='Synthetic',
                description='Other tenant remains disabled',location_id='baku')
            assert 'installation_stage' not in foreign_off and foreign_off['reward_amount']=='91.00'
            assert db.execute('SELECT compensation_v2,delivery_reward_minor FROM saas_hot_orders WHERE id=%s',(foreign_off['id'],))==[
                {'compensation_v2':False,'delivery_reward_minor':None}]
            db.commit()
            actor.update(tenant=A,id=11)
            ordinary_enrolled=await create('normal')
            prior_key=str(uuid4())
            row=await create(location_id='baku',request_id=prior_key)
            assert row['installation_amount']=='24.50' and row['installation_stage']=='installation' and row['price']=='321.00'
            assert (row['delivery_reward_amount'],row['total_reward_amount'])==('3.25','27.75')
            order_id=row['id']
            cityless={**base,'locations':[{'id':'sumqayit','name':'Sumqayıt'}]}
            with pytest.raises(TenantPlatformError,match='hot_order_catalog_item_in_use'):
                store(cityless)
            disabled={**base,'locations':[{**base['locations'][0],'active':False},*base['locations'][1:]]}
            # Disable the referenced site without changing historic orders or deleting rates.
            store(disabled)
            policy=orders.authorize(profile(A,11))
            assert policy.settings['services'][0]['installation_rates']=={'baku':'24.50'}
            assert 'baku' not in {location['id'] for location in policy.capabilities()['locations']}
            await post('create',409,service_id='normal',location_id='baku',
                       request_id=str(uuid4()),client_name='Synthetic',description='Unavailable address')
            await command('update',row,description=row['description'],address=row['address'],
                          price=row['price'],location_id='baku')
            other_city=await create('normal',location_id='sumqayit')
            await command('update',other_city,409,description=other_city['description'],
                          address=other_city['address'],price=other_city['price'],location_id='baku')
            assert config.list_tenant_workflow_config(tenant_id=A,owner_id=11)['hot_order_catalog_usage']=={
                'services':['installation','normal'],'locations':['baku','sumqayit']}
            # An unused delivery row and unused service may actually be removed.
            store({'locations':disabled['locations'][:2]})
            store({'services':disabled['services'][::2]})
            assert {item['id'] for item in orders.authorize(profile(A,11)).settings['services']}=={'installation','normal'}
            assert (await get(relation='detail',order_id=order_id))['order']['installation_amount']=='24.50'
            restored={**base,'locations':[{**base['locations'][0],'delivery_reward_amount':'8.25','active':True},*base['locations'][1:]],'services':[{**base['services'][0],'installation_rates':{'baku':'80.00'}},*base['services'][1:]]}
            store(restored)
            assert (await create(location_id='baku'))['installation_amount']=='80.00'

            actor['id']=31
            row=await post('claim',order_id=order_id)
            assert (row['installation_amount'],row['delivery_reward_amount'])==('24.50','3.25')
            first=await command('complete',row,result_text='Installer first attempt')
            assert first['status']=='submitted'
            actor['id']=32
            outsider=(await get(relation='detail',order_id=order_id))['order']
            assert 'installation_amount' not in outsider and 'installation_rates' not in outsider and not outsider['actions']['approve']
            assert 'delivery_reward_amount' not in outsider and 'total_reward_amount' not in outsider
            assert order_id not in {item['id'] for item in (await get(approvals='1'))['orders']}
            await get(403,relation='installation_assignees',order_id=order_id)
            await command('approve',first,403,installation_amount='24.50',project_manager_id='32')
            actor['id']=11
            candidates=(await get(relation='installation_assignees',order_id=order_id))['assignees']
            assert {item['id'] for item in candidates}=={'31','32'}
            returned=await command('reject',first,reason='Try again')
            assert returned['status']=='claimed' and returned['claimed_by']==31 and not returned['installation_paid']
            assert db.execute('SELECT id FROM saas_finance_entries WHERE hot_order_id=%s',(order_id,))==[]
            actor['id']=31
            second=await command('complete',returned,result_text='Installation proof')
            actor['id']=11
            for target in ('11','22','33','34'):
                await command('approve',second,409,installation_amount='24.50',project_manager_id=target)
            await command('approve',second,400)
            for amount in ('-1','1e2','1.123',' 24.50','1000000000',None,24.50):
                await command('approve',second,400,installation_amount=amount,project_manager_id='32')
            await command('approve',first,409,installation_amount='24.50',project_manager_id='32')
            before_credit={'order_id':order_id,'request_id':str(uuid4()),'expected_updated_at':second['updated_at'],
                'installation_amount':'28.75','project_manager_id':'32'}
            left,right=await asyncio.gather(post('approve',**before_credit),post('approve',**before_credit))
            assert left==right and left['status']=='claimed' and left['installation_stage']=='project'
            assert left['responsible_id']=='32' and left['claimed_by']==32 and left['price']=='321.00'
            assert left['installation_amount']=='28.75' and left['installation_result']=='Installation proof'
            assert (left['delivery_reward_amount'],left['total_reward_amount'])==('3.25','32.00')
            assert left['installation_approved'] and not left['installation_paid'] and not left['installation_settled']
            assert db.execute('SELECT id FROM saas_finance_entries WHERE hot_order_id=%s',(order_id,))==[]
            db.commit()
            await post('approve',409,**(before_credit|{'installation_amount':'28.76'}))
            await get(409,relation='installation_assignees',order_id=order_id)
            store({'compensation_enabled':False})
            assert not orders.authorize(profile(A,11)).capabilities()['compensation_enabled']
            replay_created=await create(location_id='baku',request_id=prior_key)
            assert replay_created['id']==order_id and replay_created['installation_amount']=='28.75'
            fresh_off=await create(location_id='baku')
            assert 'installation_stage' not in fresh_off and fresh_off['reward_amount']=='91.00'
            assert db.execute('SELECT compensation_v2,delivery_reward_minor FROM saas_hot_orders WHERE id=%s',(fresh_off['id'],))==[
                {'compensation_v2':False,'delivery_reward_minor':None}]
            db.commit()
            actor.update(tenant=B,id=22)
            await get(404,relation='installation_assignees',order_id=order_id)
            await post('approve',404,**before_credit)
            actor.update(tenant=A,id=32)
            row=(await get(relation='detail',order_id=order_id))['order']
            assert row['installation_approved'] and 'installation_paid' not in row and 'reward_amount' not in row
            assert 'installation_amount' not in row and 'reward_entry_id' not in row
            assert 'delivery_reward_amount' not in row and 'total_reward_amount' not in row
            row=await move(row,'sumqayit')
            assert row['location']['id']=='sumqayit' and 'delivery_reward_amount' not in row
            assert row['installation_result']=='Installation proof'
            actor['id']=33
            peer=(await get(relation='detail',order_id=order_id))['order']
            assert 'installation_amount' not in peer and 'installation_result' not in peer
            actor['id']=32
            cancelled=await post('cancel',order_id=order_id)
            assert cancelled['status']=='cancelled' and cancelled['actions']['reopen']
            assert not orders.authorize(profile(A,11)).capabilities()['compensation_enabled']
            await post('reopen',400,order_id=order_id,expected_updated_at=cancelled['updated_at'],responsible_id=31)
            actor['id']=33
            await post('reopen',403,order_id=order_id,expected_updated_at=cancelled['updated_at'])
            actor['id']=32
            reopened=await post('reopen',order_id=order_id,expected_updated_at=cancelled['updated_at'])
            assert reopened['status']=='claimed' and reopened['responsible_id']=='32' and reopened['claimed_by']==32
            assert reopened['installation_stage']=='project' and reopened['installation_approved']
            await post('reopen',409,order_id=order_id,expected_updated_at=cancelled['updated_at'])
            snapshot=db.execute("""SELECT compensation_v2,installation_installer_id,
                installation_paid_minor,installation_paid_delivery_minor, installation_reward_entry_id
                FROM saas_hot_orders WHERE id=%s""",(order_id,))[0]
            assert snapshot=={'compensation_v2':True,'installation_installer_id':31,
                'installation_paid_minor':2875,'installation_paid_delivery_minor':325,'installation_reward_entry_id':None}
            assert not db.execute('SELECT id FROM saas_finance_entries WHERE hot_order_id=%s',(order_id,))
            db.commit()
            pm=await command('complete',reopened,result_text='Project delivered')
            assert pm['status']=='submitted' and 'installation_amount' not in pm
            await command('approve',pm,403)
            actor['id']=11
            await command('approve',pm,400,installation_amount='88.00',project_manager_id='32')
            reject_key=str(uuid4())
            returned=await command('reject',pm,request_id=reject_key,reason='Project needs rework')
            assert returned['status']=='claimed' and not returned['installation_paid']
            assert await command('reject',pm,request_id=reject_key,reason='Project needs rework')==returned
            await command('reject',returned,409,reason='Already sent back')
            assert db.execute('SELECT id FROM saas_finance_entries WHERE hot_order_id=%s',(order_id,))==[]
            db.commit()
            actor['id']=32
            pm=await command('complete',returned,result_text='Project repaired')
            assert pm['status']=='submitted' and 'installation_paid' not in pm
            actor['id']=11
            final_key=str(uuid4())
            closed,replay=await asyncio.gather(command('approve',pm,request_id=final_key),
                                               command('approve',pm,request_id=final_key))
            assert closed==replay
            await command('approve',closed,409)
            assert closed['status']=='completed' and closed['installation_result']=='Installation proof'
            assert closed['installation_approved'] and closed['installation_paid'] and closed['installation_settled']
            assert (closed['delivery_reward_amount'],closed['total_reward_amount'])==('3.25','32.00')
            rows=db.execute('SELECT member_id, amount_minor FROM saas_finance_entries WHERE hot_order_id=%s',(order_id,))
            assert [(x['member_id'],x['amount_minor']) for x in rows]==[(31,3200)]
            ledger=db.execute('SELECT installation_reward_entry_id,reward_entry_id FROM saas_hot_orders WHERE id=%s',(order_id,))[0]
            assert ledger['installation_reward_entry_id'] and ledger['reward_entry_id'] is None
            assert not orders.authorize(profile(A,11)).capabilities()['compensation_enabled']
            actor['id']=31
            ordinary_enrolled=await post('claim',order_id=ordinary_enrolled['id'])
            ordinary_enrolled=await command('complete',ordinary_enrolled,result_text='No delivery selected')
            assert ordinary_enrolled['status']=='submitted'
            assert db.execute('SELECT id FROM saas_finance_entries WHERE hot_order_id=%s',(ordinary_enrolled['id'],))==[]
            actor['id']=32
            assert ordinary_enrolled['id'] not in {item['id'] for item in (await get(approvals='1'))['orders']}
            await command('approve',ordinary_enrolled,403)
            actor['id']=11
            ordinary_closed=await command('approve',ordinary_enrolled)
            assert ordinary_closed['status']=='completed'
            assert db.execute('SELECT amount_minor FROM saas_finance_entries WHERE hot_order_id=%s',(ordinary_closed['id'],))==[
                {'amount_minor':700}]
            assert db.execute("""SELECT target_recipient FROM saas_hot_order_events WHERE tenant_id=%s AND order_id=%s
                AND event='hot_order_completion_requested'""",(A,ordinary_closed['id']))==[{'target_recipient':11}]
            db.commit()
            store({'compensation_enabled':True})

            migration_case=await create(location_id='baku')
            actor['id']=31
            migration_case=await post('claim',order_id=migration_case['id'])
            migration_case=await command('complete',migration_case,result_text='Legacy installer')
            actor['id']=11
            migration_case=await command('approve',migration_case,installation_amount='5.00',project_manager_id='32')
            legacy_install_id=migration_case['id']
            from tenant_hot_order_rewards import _credit
            # Model a real older payout on the intermediate stage, including
            # the original entry pointer and minor-unit amount. No live data.
            with db.cursor() as cur:
                cur.execute('SELECT * FROM saas_hot_orders WHERE id=%s',(legacy_install_id,))
                prior=cur.fetchone()
                original=_credit(cur,{'tenant_id':A,'telegram_id':11},prior,1325,31,'Legacy fixture ',installation=True)
            db.commit()
            assert (await get(relation='detail',order_id=legacy_install_id))['order']['installation_paid']
            actor['id']=32
            migration_case=await command('complete',migration_case,result_text='Legacy project done')
            actor['id']=11
            migrated=await command('approve',migration_case)
            assert migrated['status']=='completed' and migrated['installation_paid'] and migrated['installation_settled']
            historical=db.execute('SELECT id,member_id,amount_minor FROM saas_finance_entries WHERE hot_order_id=%s',(legacy_install_id,))
            assert [(str(item['id']),item['member_id'],item['amount_minor']) for item in historical]==[(original,31,1325)]
            historical_unpaid=str(uuid4())
            db.execute("""INSERT INTO saas_hot_orders(
                tenant_id,id,request_id,fingerprint,status,service_id,client_name,description,created_by,
                claimed_by,responsible_id,installation_rates,installation_approved_at,installation_installer_id,
                installation_paid_minor,installation_paid_delivery_minor,completed_at)
                VALUES(%s,%s,%s,'historical','completed','installation','Synthetic','Synthetic',
                       11,32,32,'{}',now(),31,500,825,now())""",(A,historical_unpaid,uuid4()))
            db.commit()
            unpaid=(await get(relation='detail',order_id=historical_unpaid))['order']
            assert unpaid['installation_approved'] and not unpaid['installation_paid'] and not unpaid['installation_settled']
            await command('approve',unpaid,409)
            assert db.execute('SELECT id FROM saas_finance_entries WHERE hot_order_id=%s',(historical_unpaid,))==[]

            simple=await create('normal',location_id='baku')
            legacy=await create('normal',location_id='baku')
            db.execute('UPDATE saas_hot_orders SET delivery_reward_minor=NULL,compensation_v2=NULL WHERE id=%s',(legacy['id'],))
            db.commit()
            legacy=(await get(relation='detail',order_id=legacy['id']))['order']
            assert legacy['delivery_reward_amount'] is None and legacy['total_reward_amount']=='7.00'
            assert (await move(legacy,'baku'))['delivery_reward_amount'] is None
            assert (simple['reward_amount'],simple['delivery_reward_amount'],simple['total_reward_amount'])==('7.00','8.25','15.25')
            # Historical locations from an ordinary order must stay protected,
            # even after its current location is changed to a different ID.
            store({'locations':[*restored['locations'],{'id':'history-only','name':'History test'}]})
            history_only=await create('normal',location_id='history-only')
            await move(history_only,'baku')
            with pytest.raises(TenantPlatformError,match='hot_order_catalog_item_in_use'):
                store({'locations':restored['locations']})
            store({'locations':[
                {**base['locations'][0],'delivery_reward_amount':'9.75'},
                {'id':'sumqayit','name':'Sumqayıt'}, base['locations'][2],
                {'id':'history-only','name':'History test'},
            ]})
            simple=await move(simple,'baku')
            assert simple['delivery_reward_amount']=='8.25'
            simple=await move(simple,'sumqayit')
            assert simple['delivery_reward_amount']=='0.00' and simple['total_reward_amount']=='7.00'
            simple=await move(simple,'absheron')
            assert simple['delivery_reward_amount'] is None and simple['total_reward_amount']=='7.00'
            simple=await move(simple,'baku')
            assert simple['delivery_reward_amount']=='9.75' and simple['price']=='321.00'
            actor['id']=33
            outsider=(await get(relation='detail',order_id=simple['id']))['order']
            for key in ('reward_amount','delivery_reward_amount','total_reward_amount'):
                assert key not in outsider
            actor['id']=11
            blank=await create('unpriced')
            assert 'installation_stage' not in simple and blank['installation_amount'] is None
            actor['id']=31
            simple=await post('claim',order_id=simple['id'])
            simple=await command('complete',simple,result_text='Ordinary result')
            assert simple['status']=='submitted'
            assert db.execute('SELECT id FROM saas_finance_entries WHERE hot_order_id=%s',(simple['id'],))==[]
            blank=await post('claim',order_id=blank['id'])
            blank=await command('complete',blank,result_text='Unpriced install')
            actor['id']=32
            assert simple['id'] not in {item['id'] for item in (await get(approvals='1'))['orders']}
            await command('approve',simple,403)
            assert db.execute('SELECT id FROM saas_finance_entries WHERE hot_order_id=%s',(simple['id'],))==[]
            actor['id']=11
            simple_request=str(uuid4())
            saved=await command('approve',simple,request_id=simple_request)
            assert await command('approve',simple,request_id=simple_request)==saved
            await command('approve',saved,409)
            simple=saved
            assert simple['status']=='completed' and simple['reward_amount']=='7.00'
            assert simple['delivery_reward_amount']=='9.75' and simple['total_reward_amount']=='16.75'
            credited=db.execute('SELECT member_id, amount_minor FROM saas_finance_entries WHERE hot_order_id=%s',(simple['id'],))
            assert [(entry['member_id'],entry['amount_minor']) for entry in credited]==[(31,1675)]
            zero=await command('approve',blank,installation_amount='0.00',project_manager_id='32')
            assert zero['installation_approved'] and not zero['installation_paid'] and zero['installation_amount']=='0.00'
            actor['id']=32
            zero=await command('complete',zero,result_text='Zero project complete')
            actor['id']=11
            zero=await command('approve',zero)
            assert zero['status']=='completed' and zero['installation_settled'] and not zero['installation_paid']
            assert db.execute('SELECT id FROM saas_finance_entries WHERE hot_order_id=%s',(blank['id'],))==[]
            db.execute('UPDATE saas_hot_orders SET archived_at=now() WHERE id=%s',(blank['id'],))
            db.commit()
            with pytest.raises(TenantPlatformError,match='hot_order_catalog_item_in_use'):
                store({'services':[item for item in restored['services'] if item['id']!='unpriced']})
            assert 'unpriced' in config.list_tenant_workflow_config(
                tenant_id=A,owner_id=11)['hot_order_catalog_usage']['services']
    asyncio.run(run())
    transitions = db.execute("""SELECT payload->'hot_order_compensation' AS transition
        FROM saas_tenant_audit_events WHERE tenant_id=%s AND action='workflow_updated'
        AND payload ? 'hot_order_compensation' ORDER BY created_at,id""",(A,))
    assert [entry['transition'] for entry in transitions]==[
        {'from':False,'to':True}, {'from':True,'to':False}, {'from':False,'to':True}]
