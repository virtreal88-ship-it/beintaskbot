"""Loopback PostgreSQL, mounted handlers, no provider credentials or real records."""
import asyncio
import logging
import uuid
import pytest

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from test_connect_channel_multiprocess import database
from test_external_dialog_documents import external, create as external_create, ROUTE
from test_instagram_crm_links import ig
from test_tenant_support_inbox import db, A, B, CA, CB, PROFILE
from tenant_dialog_company_identity import route_subject
import tenant_support_inbox_api as support
import tenant_external_dialog_documents_api as external_api

ORIGIN='https://crm.test'
SCOPE={'expected_tenant_id':A,'expected_user_id':11}
CODE='support_dialog_company_required'
HEADERS={'Origin':ORIGIN}


@pytest.fixture(autouse=True)
def selected_company_workspace(monkeypatch):
    monkeypatch.setenv('BEINSYSTEMS_OPERATOR_TENANT_ID',A)


def uid():
    return str(uuid.uuid4())


def totals(db):
    tables=('saas_support_tickets','saas_support_events','saas_external_document_requests',
            'saas_external_dialog_routes','saas_external_dialog_documents')
    snapshot={t:db.execute(f'SELECT count(*) AS n FROM {t}')[0]['n'] for t in tables}
    db.commit()
    return snapshot


def link(db, company):
    key=route_subject(('connect',41,CA,'client'))
    db.execute('INSERT INTO saas_crm_native_companies(id,tenant_id,name) VALUES(%s,%s,%s)',
               (company,A,'Synthetic Company'))
    db.execute("""INSERT INTO saas_dialog_company_memberships
      (tenant_id,subject,company_id,origin,linked,revision,updated_by)
      VALUES(%s,%s,%s,%s,true,%s,11)""",(A,key,company,key,uid()))
    db.commit()
    return key


async def denied(response):
    assert response.status==409,await response.text()
    assert (await response.json())['error_code']==CODE


def test_connect_manual_company_zero_many_select_archive_and_exact_receipt(db):
    app=web.Application()
    endpoint='/api/platform/ai/support-tickets'
    app.router.add_post(endpoint,support.handler(lambda _: PROFILE,ORIGIN,logging.getLogger(__name__),'tickets'))
    data={**SCOPE,'channel_id':CA,'conversation_id':'client','lead_id':41,
          'description':'Synthetic issue','employee_request':'Synthetic request','request_id':uid()}

    async def run():
        async with TestClient(TestServer(app)) as client:
            before=totals(db)
            await denied(await client.post(endpoint,json=data,headers=HEADERS))
            assert totals(db)==before
            first,second=uid(),uid()
            key=link(db,first)
            # The ordinary picker binds its selected value to this server
            # projection; a unique current member does not require reselecting.
            from tenant_dialog_company_set import read_set
            with db.cursor() as cur:
                active=read_set(cur,A,('connect',41,CA,'client')).active
                assert active.company.id==first
            db.commit()
            link(db,second)
            await denied(await client.post(endpoint,json=data,headers=HEADERS))
            assert totals(db)==before
            db.execute("""INSERT INTO saas_dialog_company_active(tenant_id,subject,company_id,selected_at)
                          VALUES(%s,%s,%s,clock_timestamp())""",(A,key,second))
            db.commit()
            response=await client.post(endpoint,json=data,headers=HEADERS)
            assert response.status==200,await response.text()
            saved=(await response.json())['result']['ticket']['id']
            db.execute('UPDATE saas_crm_native_companies SET archived_at=now() WHERE tenant_id=%s AND id=ANY(%s::uuid[])',
                       (A,[first,second]))
            db.commit()
            response=await client.post(endpoint,json=data,headers=HEADERS)
            assert response.status==200,await response.text()
            assert (await response.json())['result']['ticket']['id']==saved
            after=totals(db)
            await denied(await client.post(endpoint,json={**data,'request_id':uid()},headers=HEADERS))
            assert totals(db)==after
            clash=await client.post(endpoint,json={**data,'description':'Different payload'},headers=HEADERS)
            assert clash.status==409 and (await clash.json()).get('code')!=CODE
            assert after['saas_support_tickets']==before['saas_support_tickets']+1
            assert after['saas_support_events']==before['saas_support_events']+1
    asyncio.run(run())


def test_external_manual_role_bound_company_and_exact_receipt(external,monkeypatch):
    db,proof=external
    app=web.Application()
    endpoint='/api/platform/dialog-documents'
    app.router.add_post(endpoint,external_api.handler(
       lambda _: {**PROFILE,'role':'owner','active':True,'tenant_status':'active'},ORIGIN,logging.getLogger(__name__)))
    async def verify(profile,route):
        assert route==ROUTE
        return proof
    monkeypatch.setattr(external_api,'verify',verify)
    data={**SCOPE,'route':ROUTE,'action':'create','kind':'ticket','request_id':uid(),
          'expected_route_revision':proof['source_revision'],
          'fields':{'title':'Synthetic external case','description':'Synthetic issue'}}

    async def run():
        async with TestClient(TestServer(app)) as client:
            before=totals(db)
            await denied(await client.post(endpoint,json=data,headers=HEADERS))
            # No provisional route row survives rollback either.
            assert totals(db)==before
            company,_=external_create(external,'company',{'name':'Exact linked company'})
            response=await client.post(endpoint,json=data,headers=HEADERS)
            assert response.status==200,await response.text()
            saved=(await response.json())['result']
            assert saved['created'] is True
            db.execute('UPDATE saas_crm_native_companies SET archived_at=now() WHERE tenant_id=%s AND id=%s',
                       (A,company['id']))
            db.commit()
            response=await client.post(endpoint,json=data,headers=HEADERS)
            assert response.status==200,await response.text()
            assert (await response.json())['result']=={'id':saved['id'],'kind':'ticket','created':False}
            after=totals(db)
            await denied(await client.post(endpoint,json={**data,'request_id':uid()},headers=HEADERS))
            assert totals(db)==after
    asyncio.run(run())



def test_instagram_requires_one_exact_revision_link_not_a_neighbor(ig,monkeypatch):
    db,proof=ig
    route={k:proof[k] for k in ('provider','channel_id','conversation_id')}
    route['lead_id']=0
    route_url='/api/platform/dialog-documents'
    app=web.Application()
    app.router.add_post(route_url,external_api.handler(
      lambda _: {**PROFILE,'role':'owner','active':True,'tenant_status':'active'},ORIGIN,logging.getLogger(__name__)))
    async def verify(profile,value):
        assert route==value
        return proof
    monkeypatch.setattr(external_api,'verify',verify)
    data={**SCOPE,'route':route,'action':'create','kind':'ticket','request_id':uid(),
          'expected_route_revision':proof['source_revision'],
          'fields':{'title':'Synthetic Instagram case','description':'Synthetic issue'}}

    async def run():
        async with TestClient(TestServer(app)) as client:
            before=totals(db)
            await denied(await client.post(route_url,json=data,headers=HEADERS))
            assert totals(db)==before
            other=(db,{**proof,'source_revision':'d'*64})
            external_create(other,'company',{'name':'Unrelated generation'})
            await denied(await client.post(route_url,json=data,headers=HEADERS))
            company,_=external_create(ig,'company',{'name':'Exact Instagram generation'})
            external_create(ig,'company',{'name':'Ambiguous Instagram company'})
            await denied(await client.post(route_url,json=data,headers=HEADERS))
            db.execute('UPDATE saas_crm_native_companies SET archived_at=now() WHERE tenant_id=%s AND id=%s',(A,company['id']))
            db.commit()
            response=await client.post(route_url,json=data,headers=HEADERS)
            assert response.status==200,await response.text()
            assert (await response.json())['result']['created'] is True
    asyncio.run(run())


def test_other_workspace_without_the_company_selector_is_unchanged(db):
    endpoint='/api/platform/ai/support-tickets'
    profile={'tenant_id':B,'telegram_id':22}
    app=web.Application()
    app.router.add_post(endpoint,support.handler(lambda _: profile,ORIGIN,logging.getLogger(__name__),'tickets'))
    data={'expected_tenant_id':B,'expected_user_id':22,'channel_id':CB,'lead_id':42,
          'conversation_id':'client','description':'Other workspace synthetic issue',
          'employee_request':'Synthetic request in another workspace','request_id':uid()}
    async def run():
        async with TestClient(TestServer(app)) as client:
            response=await client.post(endpoint,json=data,headers=HEADERS)
            assert response.status==200,await response.text()
    asyncio.run(run())


def test_other_workspace_external_no_company_is_unchanged(external,monkeypatch):
    monkeypatch.setenv('BEINSYSTEMS_OPERATOR_TENANT_ID',B)
    saved,_=external_create(external,'ticket',{'title':'Other workspace appeal','description':'Synthetic old flow'})
    assert saved['created'] is True


def test_automated_handoff_in_selected_workspace_needs_no_company(db):
    import tenant_support_inbox_store as store
    with db.cursor() as cur:
        created=store.create_in_transaction(cur,A,CA,'client','Synthetic policy escalation','synthetic-handoff')
    db.commit()
    assert created['created'] is True
