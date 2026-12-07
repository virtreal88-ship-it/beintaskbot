"""Native PostgreSQL + cookie coverage for CRM-only Kommo customer display edits."""
import asyncio
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from test_task_read_save_flow_postgres import A, B, COOKIE_NAME, ORIGIN, LOGGER, database, db, staff, task_flow, _identity
from tenant_crm_relation_identity import current_binding
from tenant_kommo_board_provenance import digest
from tenant_kommo_deal_customer import handler
from tenant_deal_api import DealApiContext, handlers
from tenant_policy import TenantPolicy
import tenant_crm_store as crm


def test_authorized_kommo_customer_edit_is_local_and_generation_fenced(task_flow, monkeypatch):
    f=task_flow
    monkeypatch.setenv('KOMMO_LOCAL_ACTION_TENANTS', A)
    owner=f['session'].issue(A,11)
    forbidden=f['session'].issue(A,83)
    foreign=f['session'].issue(B,22)
    with f['factory']() as conn,conn.cursor() as cur:
        binding=current_binding(cur,A)
        cur.execute("UPDATE saas_crm_deals SET contact_name='Provider Buyer',phone='+994501234567' WHERE tenant_id=%s::uuid AND kommo_lead_id=101 RETURNING raw",(A,))
        original=cur.fetchone()['raw']
        cur.execute("""INSERT INTO saas_crm_board_provenance
            (tenant_id,resource,external_id,account_id,connection_generation,raw_digest,source_revision)
            VALUES (%s::uuid,'leads',101,%s,%s,%s,%s)""",
            (A,binding.account_id,binding.connection_generation,digest(original),'a'*64))
    api=handlers(DealApiContext(member=f['session'].profile,policy=TenantPolicy,
        sync_crm=None,sync_status=None,list_deals=crm.list_crm_deals,get_deal=crm.get_crm_deal,
        platform_error=ValueError,logger=LOGGER))
    app=web.Application()
    app.router.add_get('/api/platform/crm/deal',api['deal'])
    app.router.add_put('/api/platform/crm/deals/customer',handler(member=f['session'].profile,origin=ORIGIN,logger=LOGGER))

    async def scenario():
        async with TestClient(TestServer(app)) as http:
            async def detail():
                async with http.get('/api/platform/crm/deal', params={'lead_id':'101',**_identity()},
                        headers={'Cookie':COOKIE_NAME+'='+owner}) as r:
                    assert r.status==200
                    return (await r.json())['deal']
            async def edit(rev,name,phone,*,cookie=owner,tenant=A,actor=11,origin=ORIGIN,fields=None,relation=None):
                async with http.put('/api/platform/crm/deals/customer',params=_identity(tenant,actor),
                    headers={'Cookie':COOKIE_NAME+'='+cookie,'Origin':origin},
                    json=dict(lead_id='101',contact_name=name,contact_phone=phone,expected_customer_revision=rev,**({'fields':fields} if fields is not None else {}),**({'relation':relation} if relation is not None else {}))) as r:
                    return r.status,await r.json()
            row=await detail()
            assert row['contact_name']=='Provider Buyer' and row['contact_phone']=='+994501234567'
            assert row['can_edit_customer'] is True
            rev=row['customer_revision']
            assert (await edit(rev,'Other','+994509999999',cookie=forbidden,actor=83))[0] in (403,404)
            assert (await edit(rev,'Other','+994509999999',cookie=foreign,tenant=B,actor=22))[0] in (403,404,409)
            assert (await edit(rev,'Other','+994509999999',origin='https://evil.invalid'))[0]==403
            status,receipt=await edit(rev,'CRM Buyer','+994509998877')
            assert status==200 and receipt['customer']['contact_name']=='CRM Buyer'
            row=await detail()
            assert row['contact_name']=='CRM Buyer' and row['contact_phone']=='+994509998877'
            assert row['source_revision']=='a'*64 and row['customer_local_fields']==['name','phone']
            assert (await edit(rev,'Stale','+994509999999'))[0]==409
            status,receipt=await edit(row['customer_revision'],'','')
            assert status==200 and receipt['customer']['contact_name']=='Provider Buyer'
            row=await detail()
            fields={**row['form_details'],'title':'Edited locally','description':'Line one\nLine two','responsible_id':'11'}
            assert (await edit(row['customer_revision'],'','',fields={**fields,'company_id':'10000000-0000-4000-8000-000000000999'}))[0]==404
            assert (await edit(row['customer_revision'],'','',fields={**fields,'stage_id':'999999'}))[0]==403
            status,receipt=await edit(row['customer_revision'],'','',fields=fields)
            assert status==200 and receipt['customer']['form_details']==fields
            assert (await detail())['form_details']==fields
            assert (await detail())['name']=='Edited locally'
            assert (await edit(row['customer_revision'],'','',fields=fields))[0]==409
            contact_id='10000000-0000-4000-8000-000000000888'
            with f['factory']() as conn:
                conn.execute("INSERT INTO saas_crm_native_contacts(id,tenant_id,display_name,phone) VALUES(%s::uuid,%s::uuid,'Canonical buyer','+994501000000')",(contact_id,A))
            current=await detail()
            status,receipt=await edit(current['customer_revision'],'','',relation={'field':'contact_id','id':contact_id})
            assert status==200 and receipt['customer']['form_details']['contact_id']==contact_id
            current=await detail()
            assert current['form_details']['contact_id']==contact_id
            status,receipt=await edit(current['customer_revision'],'','',relation={'field':'contact_id','id':None})
            assert status==200 and (await detail())['form_details']['contact_id'] is None
            with f['factory']() as conn:
                stored=conn.execute("SELECT contact_name,phone,raw FROM saas_crm_deals WHERE tenant_id=%s::uuid AND kommo_lead_id=101",(A,)).fetchone()
                assert stored==dict(contact_name='Provider Buyer',phone='+994501234567',raw=original)
                conn.execute("UPDATE saas_tenant_integrations SET account_domain='other.invalid' WHERE tenant_id=%s::uuid AND provider='kommo'",(A,))
            row=await detail()
            assert row.get('can_edit_customer') is not True
            assert (await edit(rev,'Stale','+994509999999'))[0] in (404,409)
    asyncio.run(scenario())
    assert not f['provider'].calls

