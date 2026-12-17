"""Mounted exact WA task writer and retry proof; synthetic PostgreSQL only."""
import asyncio
import secrets
from uuid import uuid4

from aiohttp.test_utils import TestClient, TestServer

from tenant_ai_agents_schema import ensure_schema
from tenant_mobile_a01_crm import READ_FLAG
from tenant_mobile_a01_crm_create import FLAG
from tenant_mobile_a01_login import PREFIX, configured
from test_tenant_mobile_a01_login import OWNER, worker  # noqa: F401


def test_native_wa_task_persists_canonical_link_on_retry(worker,monkeypatch):
    monkeypatch.setenv('BEINONE_A01_LOGIN_ENABLED','true')
    monkeypatch.setenv(READ_FLAG,'true')
    monkeypatch.setattr('tenant_ai_agents_schema._ready',False)
    app,connect,tenant,foreign=worker
    token=secrets.token_urlsafe(32)
    channel,sid,contact,company=[str(uuid4()) for _ in range(4)]
    address='12025550127@s.whatsapp.net'
    scope=configured()
    with connect() as conn:
        ensure_schema(conn)
        conn.execute("INSERT INTO saas_tenant_integrations(tenant_id,provider,status) VALUES(%s,'connect','connected')",(tenant,))
        conn.execute("INSERT INTO saas_connect_channels(tenant_id,connect_channel_id,name,status) VALUES(%s,%s,'Test','connected')",(tenant,channel))
        conn.execute("""INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id,contact_name)
             VALUES(%s,%s,%s,27,'Synthetic'),(%s,%s,'120363000000001@g.us',28,'Group')""",(tenant,channel,address,tenant,channel))
        conn.execute("""INSERT INTO saas_crm_native_companies(id,tenant_id,name,responsible_id,access_responsible_id)
                 VALUES(%s,%s,'Fixture Company',%s,%s)""",(company,tenant,OWNER,OWNER))
        conn.execute("""INSERT INTO saas_crm_native_contacts(id,tenant_id,display_name,phone,access_responsible_id,company_id)
                 VALUES(%s,%s,'Selected','+12025550127',%s,%s)""",(contact,tenant,OWNER,company))
        conn.execute("""INSERT INTO saas_crm_native_dialog_contacts(tenant_id,provider,channel_id,conversation_id,lead_id,contact_id,customer_phone,created_by)
                 VALUES(%s,'connect',%s,%s,27,%s,'+12025550127',%s)""",(tenant,channel,address,contact,OWNER))
        conn.execute("INSERT INTO saas_tenant_browser_sessions(id,tenant_id,actor_id,expires_at) VALUES(%s,%s,%s,now()+interval '1 hour')",(sid,tenant,OWNER))
        conn.execute("INSERT INTO saas_a01_mobile_auth(digest,browser_id,expires_at) VALUES(%s,%s,now()+interval '1 hour')",(scope.digest('session',token),sid))
    appeal_id,deal_id=str(uuid4()),str(uuid4())
    req=str(uuid4())
    payload={'request_id':req,'text':'Synthetic native task','due_at':None,'priority':'normal'}
    async def run():
        async with TestClient(TestServer(app)) as client:
            path=PREFIX+'/dialogs/{}/crm/task'
            headers={'Authorization':'Bearer '+token}
            assert (await client.post(path.format(27),headers=headers,json=payload)).status==404
            monkeypatch.setenv(FLAG,'true')
            available=await client.get(PREFIX+'/dialogs/27/crm',headers=headers)
            assert available.status==200,await available.text()
            payload['choice']=(await available.json())['create_task']
            assert payload['choice']
            assert (await client.post(path.format(28),headers=headers,json=payload)).status==404
            assert (await client.post(path.format(27),headers=headers,json={**payload,'customer_contact_id':contact})).status==400
            for _ in range(2):
                response=await client.post(path.format(27),headers=headers,json=payload)
                assert response.status==200,await response.text()
                assert await response.json()=={'status':'created','request_id':req}
            assert (await client.post(path.format(27),headers=headers,json={**payload,'text':'other'})).status==409
            from tenant_mobile_a01_crm_appeal import FLAG as APPEAL
            from tenant_dialog_company_identity import route_subject
            monkeypatch.setenv(APPEAL,'true')
            monkeypatch.setenv('BEINSYSTEMS_OPERATOR_TENANT_ID',tenant)
            avatar=PREFIX+'/dialogs/27/crm'
            view=await (await client.get(avatar,headers=headers)).json()
            appeal={'request_id':appeal_id,'title':'Synthetic appeal','description':'Synthetic description',
                    'employee_request':'Synthetic requirement','priority':'normal','choice':view['create_appeal']}
            response=await client.post(avatar+'/appeal',headers=headers,json=appeal)
            assert response.status==409 and (await response.json())['error_code']=='support_dialog_company_required'
            subject=route_subject(('connect',27,channel,address))
            secondary=str(uuid4())
            with connect() as conn:
                conn.execute("INSERT INTO saas_crm_native_companies(id,tenant_id,name) VALUES(%s,%s,'Secondary')",(secondary,tenant))
                for ident in (company,secondary):
                    conn.execute("INSERT INTO saas_dialog_company_memberships(tenant_id,subject,company_id,origin,linked,revision,updated_by) VALUES(%s,%s,%s,%s,true,%s,%s)",(tenant,subject,ident,subject,str(uuid4()),OWNER))
            response=await client.post(avatar+'/appeal',headers=headers,json=appeal)
            assert response.status==409 and (await response.json())['error_code']=='support_dialog_company_required'
            picker=(await (await client.get(avatar,headers=headers)).json())['appeal_companies']
            selected=next(item for item in picker if item['title']=='Secondary')
            assert selected['choice'] and not selected['selected']
            response=await client.post(avatar+'/appeal/company',headers=headers,json={'choice':selected['choice']})
            assert response.status==200,await response.text()
            for _ in range(2):
                response=await client.post(avatar+'/appeal',headers=headers,json=appeal)
                assert response.status==200,await response.text()
                assert await response.json()=={'status':'created','request_id':appeal_id}
            with connect() as conn:
                rows=conn.execute("SELECT t.channel_id::text,t.conversation_id,t.source,t.employee_request FROM saas_support_tickets t JOIN saas_support_events e ON e.ticket_id=t.id AND e.tenant_id=t.tenant_id WHERE t.tenant_id=%s AND e.event_key=%s",(tenant,'manual:'+appeal_id)).fetchall()
                assert rows==[{'channel_id':channel,'conversation_id':address,'source':'manual','employee_request':'Synthetic requirement'}]
                from tenant_dialog_company_set import read_set
                assert read_set(conn.cursor(),tenant,('connect',27,channel,address)).active.company.id==secondary
            from tenant_mobile_a01_crm_deal import FLAG as DEAL
            monkeypatch.setenv(DEAL,'true')
            with connect() as conn:
                conn.execute("INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name,settings) VALUES(%s,'local-1','Internal Pipeline',jsonb_build_object('provider','beintaskbot'))",(tenant,))
                assert conn.execute("SELECT count(*) AS total FROM saas_tenant_pipeline_stages WHERE tenant_id=%s AND pipeline_id='local-1' AND system_final_outcome IS NOT NULL",(tenant,)).fetchone()['total']==2
                conn.execute("INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name) VALUES(%s,'local-1','new','New stage')",(tenant,))
            dto=await client.get(avatar,headers=headers)
            assert dto.status==200,await dto.text()
            stages=(await dto.json())['deal_stages']
            assert len(stages)==1 and stages[0]['stage']=='New stage'
            draft={'request_id':deal_id,'title':'Synthetic deal','description':'Fixture only','choice':stages[0]['choice']}
            assert (await client.post(avatar+'/deal',headers=headers,json={**draft,'pipeline_id':'foreign'})).status==400
            for _ in range(2):
                response=await client.post(avatar+'/deal',headers=headers,json=draft)
                assert response.status==200,await response.text()
                assert await response.json()=={'status':'created','request_id':deal_id}
            assert (await client.post(avatar+'/deal',headers=headers,json={**draft,'request_id':str(uuid4())})).status==409
            with connect() as conn:
                rows=conn.execute("SELECT contact_id::text,channel_id::text,conversation_id,pipeline_id,stage_id FROM saas_crm_native_deals WHERE tenant_id=%s AND id=%s",(tenant,deal_id)).fetchall()
                assert rows==[{'contact_id':contact,'channel_id':channel,'conversation_id':address,'pipeline_id':'local-1','stage_id':'new'}]
    asyncio.run(run())
    with connect() as conn:
        rows=conn.execute("SELECT contact_id::text,company_id::text,channel_id::text,conversation_id,origin FROM saas_crm_native_tasks WHERE tenant_id=%s AND idempotency_key=%s",(tenant,'manual:'+req)).fetchall()
        assert len(rows)==1 and rows[0]['contact_id']==contact and rows[0]['channel_id']==channel
        assert rows[0]['company_id']==company
        assert rows[0]['conversation_id']==address and rows[0]['origin']['lead_id']==27
