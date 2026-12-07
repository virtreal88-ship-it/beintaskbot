"""Task customer fields on disposable PostgreSQL; no production or provider IO."""
import asyncio
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from test_task_read_save_flow_postgres import (
    A, B, CONTACT, COOKIE_NAME, ORIGIN, LOGGER, database, db, staff, task_flow,
    _task_apis, _get, _identity, _task_local_observe,
)
from tenant_task_customer import handler, _input
from tenant_task_flow import TaskFlowError


def test_linked_task_customer_not_replaced_by_another_document():
    from unittest.mock import Mock
    from tenant_task_customer import _inherited
    cursor = Mock()
    task = dict(source='native', contact_card_id=CONTACT, contact_name='Selected customer', phone='',
                related_case_id='different-customer-case', ordinary_case_read=True,
                related_deal_id='different-customer-deal', ordinary_deal_read=True)
    assert _inherited(cursor, {'tenant_id':A}, task) == ('Selected customer', '')
    cursor.execute.assert_not_called()


def _app(f):
    app=web.Application()
    external,_=_task_apis(f)
    app.router.add_get('/api/platform/crm/tasks',external['tasks'])
    customer = handler(member=f['session'].profile, origin=ORIGIN, logger=LOGGER)
    app.router.add_put('/api/platform/crm/tasks/customer', customer)
    app.router.add_get('/api/platform/crm/tasks/customer', customer)
    return app


async def _put(http,cookie,source,ident,rev,name,phone,*,tenant=A,actor=11,origin=ORIGIN):
    async with http.put('/api/platform/crm/tasks/customer',params=_identity(tenant,actor),
        headers={'Cookie':f'{COOKIE_NAME}={cookie}','Origin':origin},
        json=dict(source=source,task_id=str(ident),expected_customer_revision=rev,
                  customer_name=name,customer_phone=phone)) as response:
        return response.status,await response.json()


def test_native_override_cas_does_not_change_contact(task_flow):
    f=task_flow
    ident=str(f['native']['a']['id'])
    owner=f['session'].issue(A,11)
    foreign=f['session'].issue(B,22)
    with f['factory']() as conn:
        conn.execute("UPDATE saas_crm_native_contacts SET phone='+994501112233' WHERE id=%s::uuid",(CONTACT,))

    async def scenario():
        async with TestClient(TestServer(_app(f))) as http:
            status, body=await _get(http,owner,extra={'task_id':ident})
            assert status==200, (status,body,ident)
            card=body['task']
            revision=card['customer_revision']
            assert card['customer_name']=='Synthetic task client'
            assert card['customer_phone']=='+994501112233'
            assert card['can_edit_customer'] is True
            assert (await _put(http,owner,'native',ident,revision,'Local','+994509991122',
                                origin='https://untrusted.invalid'))[0]==403
            assert (await _put(http,foreign,'native',ident,revision,'Foreign','+994509991122',
                                tenant=B,actor=22))[0] in (403,404)
            status,body=await _put(http,owner,'native',ident,revision,'Local','+994501112233')
            assert status==200 and body['task']['customer_name']=='Local'
            assert body['task']['customer_phone']=='+994501112233'
            assert (await _put(http,owner,'native',ident,revision,'Stale','+994501112233'))[0]==409
            with f['factory']() as conn:
                row=conn.execute("SELECT display_name,phone FROM saas_crm_native_contacts WHERE id=%s::uuid",(CONTACT,)).fetchone()
                assert row=={'display_name':'Synthetic task client','phone':'+994501112233'}
                assert conn.execute("SELECT customer_phone FROM saas_crm_task_customer_overrides WHERE task_ref=%s",(ident,)).fetchone()['customer_phone'] is None
                conn.execute("UPDATE saas_crm_native_contacts SET phone='+994501112244' WHERE id=%s::uuid",(CONTACT,))
            status,body=await _get(http,owner,extra={'task_id':ident})
            assert status==200 and body['task']['customer_name']=='Local' and body['task']['customer_phone']=='+994501112244'
            status,body=await _put(http,owner,'native',ident,body['task']['customer_revision'],'Local','+994500009999')
            assert status==200 and body['task']['customer_phone']=='+994500009999'
            with f['factory']() as conn:
                assert conn.execute("SELECT phone FROM saas_crm_native_contacts WHERE id=%s::uuid",(CONTACT,)).fetchone()['phone']=='+994501112244'
            status,body=await _put(http,owner,'native',ident,body['task']['customer_revision'],'','')
            assert status==200 and body['task']['customer_name']=='Synthetic task client' and body['task']['customer_phone']=='+994501112244'
    asyncio.run(scenario())


def test_kommo_updates_only_current_account_with_proof(task_flow,monkeypatch):
    f=task_flow
    monkeypatch.setenv('KOMMO_LOCAL_ACTION_TENANTS', A)
    raw=_task_local_observe(f,A,501)
    owner=f['session'].issue(A,11)
    outsider=f['session'].issue(A,83)

    async def scenario():
        async with TestClient(TestServer(_app(f))) as http:
            status,body=await _get(http,owner,'kommo',extra={'task_id':'501'})
            assert status==200 and body['task']['can_edit_customer'] is True
            rev=body['task']['customer_revision']
            assert (await _put(http,outsider,'kommo','501',rev,'Private','050 011 2233',actor=83))[0] in (403,404,409)
            status,body=await _put(http,owner,'kommo','501',rev,'Local Kommo client','050 011 2233')
            assert status==200 and body['task']['customer_phone']=='050 011 2233'
            with f['factory']() as conn:
                assert conn.execute("SELECT raw FROM saas_crm_tasks WHERE tenant_id=%s::uuid AND kommo_task_id=501",(A,)).fetchone()['raw']==raw
                conn.execute("UPDATE saas_tenant_integrations SET account_domain='other.invalid' WHERE tenant_id=%s::uuid AND provider='kommo'",(A,))
            status,body=await _get(http,owner,'kommo',extra={'task_id':'501'})
            assert status==200 and body['task']['customer_name']!='Local Kommo client'
            assert body['task']['can_edit_customer'] is False
            status,_=await _put(http,owner,'kommo','501',rev,'Stale identity','050 011 2233')
            assert status in (403,404,409)
    asyncio.run(scenario())
    assert not f['provider'].calls


def test_kommo_task_contact_link_and_detach_are_local_and_generation_bound(task_flow,monkeypatch):
    f=task_flow
    monkeypatch.setenv('KOMMO_LOCAL_ACTION_TENANTS', A)
    # Reuse this fixture's authenticated observation if it was already seeded.
    with f['factory']() as conn:
        raw=conn.execute("SELECT raw FROM saas_crm_tasks WHERE tenant_id=%s::uuid AND kommo_task_id=501",(A,)).fetchone()['raw']
        observed=conn.execute("SELECT 1 FROM saas_crm_board_provenance WHERE tenant_id=%s::uuid AND resource='tasks' AND external_id=501",(A,)).fetchone()
    if not observed:
        raw=_task_local_observe(f,A,501)
    owner=f['session'].issue(A,11)
    outsider=f['session'].issue(A,83)
    tenant_b=f['session'].issue(B,22)
    route='/api/platform/crm/tasks/customer'
    def headers(cookie):
        return {'Cookie':f'{COOKIE_NAME}={cookie}','Origin':ORIGIN}
    async def scenario():
        async with TestClient(TestServer(_app(f))) as http:
            status,body=await _get(http,owner,'kommo',extra={'task_id':'501'})
            assert status==200 and body['task']['can_link_customer'] is True
            async with http.get(route,params={**_identity(),'source':'kommo','task_id':'501','customer_search':'Synthetic task'},headers=headers(owner)) as r:
                assert r.status==200 and [c['id'] for c in (await r.json())['customers']]==[CONTACT]
            async with http.get(route,params={**_identity(B,22),'source':'kommo','task_id':'501','customer_search':'Synthetic task'},headers=headers(tenant_b)) as r:
                assert r.status in (403,404)
            cmd=dict(action='set_contact',source='kommo',task_id='501',contact_id=CONTACT,
                     expected_customer_revision=body['task']['customer_revision'])
            async with http.put(route,params=_identity(A,83),headers=headers(outsider),json=cmd) as r:
                assert r.status in (403,404,409)
            async with http.put(route,params=_identity(),headers=headers(owner),json=cmd) as r:
                assert r.status==200 and (await r.json())['task']['related_contact']['id']==CONTACT
            _,read=await _get(http,owner,'kommo',extra={'task_id':'501'})
            assert read['task']['related_contact']['id']==CONTACT
            async with http.put(route,params=_identity(),headers=headers(owner),json={**cmd,'contact_id':None}) as r:
                assert r.status==409
            rev=read['task']['customer_revision']
            async with http.put(route,params=_identity(),headers=headers(owner),json={**cmd,'contact_id':None,'expected_customer_revision':rev}) as r:
                assert r.status==200 and (await r.json())['task']['related_contact'] is None
            _,read=await _get(http,owner,'kommo',extra={'task_id':'501'})
            assert read['task'].get('related_contact') is None and read['task']['customer_name']==''
            with f['factory']() as conn:
                assert conn.execute("SELECT raw FROM saas_crm_tasks WHERE tenant_id=%s::uuid AND kommo_task_id=501",(A,)).fetchone()['raw']==raw
                assert conn.execute("SELECT 1 FROM saas_crm_native_contacts WHERE id=%s::uuid",(CONTACT,)).fetchone()
                conn.execute("UPDATE saas_tenant_integrations SET account_domain='changed.invalid' WHERE tenant_id=%s::uuid AND provider='kommo'",(A,))
            async with http.put(route,params=_identity(),headers=headers(owner),json={**cmd,'expected_customer_revision':read['task']['customer_revision']}) as r:
                assert r.status in (403,404,409)
    asyncio.run(scenario())
    assert not f['provider'].calls


@pytest.mark.parametrize('invalid',['+994\n12345','+994+12345','1234','not a number','1'*19])
def test_phone_is_bounded(invalid):
    with pytest.raises(TaskFlowError):
        _input(invalid,phone=True)

