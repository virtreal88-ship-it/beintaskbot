"""Exact WhatsApp preview on a retained Kommo deal, entirely synthetic PGlite."""
import asyncio
import json
import logging
from uuid import uuid4

import pytest
from test_deal_dialog_links_pglite import (A,B,CA,CB,CONTACT,LEAD,PHONE,PROFILE,
    sale,ready,db,database,capture,gateway,pilot,managed,staged_source,active,setup)
import tenant_dialog_compose_api as api
import tenant_deal_dialogs as deals
import tenant_chat_history_store as cache
from tenant_crm_relation_identity import current_binding
from tenant_kommo_local_state import migrate, write
from tenant_linear_policy import TenantLinearError
from tenant_task_customer import migrate as migrate_customer


def test_verified_contact_routes_archive_and_revocation(sale, monkeypatch):
    import tenant_finance_schema
    import tenant_hot_order_card as order_card
    import tenant_hot_order_schema as order_schema
    import tenant_hot_orders as orders
    from tenant_scoped_access_store import read_access_profile
    from test_order_deal_links import command

    db,_=sale
    monkeypatch.setattr(order_card,'_connect',lambda:db)
    monkeypatch.setattr(orders,'_connect',lambda:db)
    monkeypatch.setattr(order_schema,'_ready',False)
    monkeypatch.setattr(tenant_finance_schema,'_ready',False)
    order_schema.ensure_hot_order_schema(db)
    db.execute("UPDATE saas_tenants SET modules=modules||'{\"hot_orders\":true}'::jsonb WHERE id=%s",(A,))
    db.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value,updated_by)
        VALUES(%s,'hot_orders','{"services":[{"id":"repair","name":"Repair","active":true}]}',11)""",(A,))
    db.commit()
    monkeypatch.setenv('KOMMO_LOCAL_ACTION_TENANTS',A)
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
    monkeypatch.setattr(api,'_connect',lambda:db)
    monkeypatch.setattr(cache,'_connect',lambda:db)
    another,duplicate,hidden,wrong=(str(uuid4()) for _ in range(4))
    with db.cursor() as cur:
        migrate(cur);migrate_customer(cur)
        binding=current_binding(cur,A)
        cur.execute("""INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name,settings)
           VALUES(%s::uuid,'18','Old deals','{"provider":"kommo"}'),(%s::uuid,'local','CRM','{"provider":"beintaskbot"}')
           ON CONFLICT DO NOTHING""",(A,A))
        cur.execute("""INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name)
           VALUES(%s::uuid,'local','stage','Internal') ON CONFLICT DO NOTHING""",(A,))
        overlay={'native_placement':{'pipeline_id':'local','stage_id':'stage','revision':'synthetic'}}
        def link(contact):
            with db.cursor() as cursor:
                write(cursor,binding,'leads',int(LEAD),{**overlay,'deal_fields':{
                    'contact_id':contact,'people_revision':str(uuid4())}})
            db.commit()
        write(cur,binding,'leads',int(LEAD),{**overlay,'deal_fields':{'contact_id':CONTACT,'people_revision':str(uuid4())}})
        cur.execute("UPDATE saas_crm_deals SET channel='',last_message_at=NULL WHERE tenant_id=%s::uuid AND kommo_lead_id=%s",(A,int(LEAD)))
        cur.execute("""UPDATE saas_crm_messages SET channel='old Kommo channel',body='Kommo archive'
            WHERE tenant_id=%s::uuid AND kommo_lead_id=%s AND external_id='TIKTOK_TEST_MESSAGE'""",(A,int(LEAD)))
        grants={'deals':{'view':'all'},'dialogs':{'view':'self'},'customers':{'view':'all'}}
        for actor in (71,72,73):
            cur.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
                VALUES(%s::uuid,%s,'manager','Synthetic employee','[]')""",(A,actor))
        config={'71':{'pipeline_ids':['18'],'access_scopes':grants},
                '72':{'pipeline_ids':['18'],'access_scopes':grants},
                '73':{'pipeline_ids':['18'],'access_scopes':{**grants,'customers':{'view':'none'}}}}
        cur.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
            VALUES(%s::uuid,'members',%s::jsonb) ON CONFLICT (tenant_id,policy_key) DO UPDATE SET value=EXCLUDED.value""",(A,json.dumps(config)))
        cur.execute("UPDATE saas_crm_native_contacts SET phone=%s WHERE tenant_id=%s::uuid AND id=%s::uuid",('+'+PHONE,A,CONTACT))
        cur.execute("INSERT INTO saas_crm_native_contacts(tenant_id,id,display_name,phone) VALUES(%s::uuid,%s::uuid,'Different person','+15550000090')",(A,another))
        for channel in (hidden,wrong):
            cur.execute("INSERT INTO saas_connect_channels(tenant_id,connect_channel_id,name) VALUES(%s::uuid,%s::uuid,'Other source')",(A,channel))
        for channel,actor in ((CA,71),(wrong,71),(CA,73)):
            cur.execute("""INSERT INTO saas_dialog_source_members(tenant_id,provider,source_id,employee_id,updated_by)
                VALUES(%s::uuid,'connect',%s::uuid,%s,11)""",(A,channel,actor))
        for tenant,ch,number,lead,mapping in (
            (A,CA,PHONE,21001,None),(A,CA,'15550000123',21002,CONTACT),(A,CA,'15550000090',21003,another),
            (A,hidden,PHONE,21004,None),(A,wrong,PHONE,21005,another),(B,CB,PHONE,21006,None),
        ):
            conv=number+'@s.whatsapp.net'
            cur.execute("""INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,
                lead_id,contact_name,conversation_kind,last_message_at)
                VALUES(%s::uuid,%s::uuid,%s,%s,'Synthetic','contact',now())""",(tenant,ch,conv,lead))
            cur.execute("""INSERT INTO saas_connect_direct_identities(tenant_id,connect_channel_id,identity_key,canonical_conversation_id)
                VALUES(%s::uuid,%s::uuid,%s,%s)""",(tenant,ch,conv,conv))
            cur.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,body)
                VALUES(gen_random_uuid(),%s::uuid,%s,%s,%s,'incoming',%s)""",
                (tenant,lead,'synthetic-'+str(lead),'connect:'+ch,str(lead)))
            if mapping:
                cur.execute("""INSERT INTO saas_crm_native_contact_conversations(tenant_id,provider,channel_id,conversation_id,contact_id)
                    VALUES(%s::uuid,'connect',%s::uuid,%s,%s::uuid)""",(tenant,ch,conv,mapping))
        cur.execute("UPDATE saas_tenant_integrations SET status='disconnected' WHERE tenant_id=%s::uuid AND provider='kommo'",(A,))
    db.commit()
    actor={'tenant_id':A,'telegram_id':71}
    listed=deals.linked_dialogs(actor,'kommo',LEAD)
    assert listed['offline_read_only']
    assert [r['lead_id'] for r in listed['dialogs']]==[21002,21001]
    assert all(r['relation']=='contact' and r['offline_read_only'] for r in listed['dialogs'])
    assert [r['body'] for r in cache.page(actor,LEAD,retained_archive=True)['messages']]==['Kommo archive']
    with db.cursor() as cur:
        owner=read_access_profile(cur,A,11)
    order=orders.create_order(owner,command(deal={'source':'kommo','id':str(LEAD)}))
    order_query={'order_id':order['id'],'deal_id':str(LEAD)}
    cached=order_card.kommo_history(owner,order_query)
    assert [r['body'] for r in cached['messages']]==['Kommo archive']
    assert cached['archive_channel']=='old Kommo channel' and cached['archive_key']
    with pytest.raises(orders.TenantHotOrderError) as denied:
        order_card.kommo_history(actor,order_query)
    assert denied.value.status in (403,404)
    for deny in (72,73):
        assert not deals.linked_dialogs({'tenant_id':A,'telegram_id':deny},'kommo',LEAD)['dialogs']
    phone=listed['dialogs'][1]
    req={key:str(phone[key]) for key in ('channel_id','conversation_id','lead_id','deal_customer_history_key')}

    async def http():
        from aiohttp import web
        from aiohttp.test_utils import TestClient, TestServer

        async def no_provider(*_args,**_kwargs):
            raise AssertionError('Display-only path must not access a provider')

        app=web.Application()
        endpoint='/api/platform/ai/dialogs/new'
        app.router.add_get(endpoint,api.handler(lambda _:actor,'https://fixture.test',no_provider,no_provider,logging.getLogger(__name__)))
        async with TestClient(TestServer(app)) as client:
            query={**req,'expected_tenant_id':A,'expected_user_id':'71','deal_source':'kommo','deal_id':LEAD,'history':'1'}
            result=await client.get(endpoint,params=query)
            assert result.status==200
            page=(await result.json())['result']
            assert [row['body'] for row in page['messages']]==['21001']
            assert (await client.get(endpoint,params={**query,'channel_id':hidden})).status==404
            assert (await client.get(endpoint,params={**query,'expected_user_id':'72'})).status==409
            assert (await client.get(endpoint,params={**query,'deal_customer_history_key':'0'*64})).status==404
    asyncio.run(http())

    db.execute("""INSERT INTO saas_crm_native_contacts(tenant_id,id,display_name,phone)
        VALUES(%s::uuid,%s::uuid,'Ambiguous person',%s)""",(A,duplicate,'00'+PHONE))
    db.commit()
    assert [r['lead_id'] for r in deals.linked_dialogs(actor,'kommo',LEAD)['dialogs']]==[21002]
    with pytest.raises(TenantLinearError):
        api._offline_deal_dialog_history(actor,LEAD,req)
    db.commit()
    link(another)
    assert {r['lead_id'] for r in deals.linked_dialogs(actor,'kommo',LEAD)['dialogs']}=={21003,21005}
    link(None)
    assert not deals.linked_dialogs(actor,'kommo',LEAD)['dialogs']
    assert [r['body'] for r in cache.page(actor,LEAD,retained_archive=True)['messages']]==['Kommo archive']
    assert db.execute("SELECT count(*)::int AS n FROM saas_crm_deal_dialog_links WHERE tenant_id=%s::uuid AND deal_id=%s",(A,LEAD))[0]['n']==0
