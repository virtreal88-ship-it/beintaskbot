"""Synthetic deal picking and linking backed by the native CRM database."""
from uuid import uuid4

import pytest

import tenant_sales_task_deals as service
from tenant_crm_native_access import CRMAccessError
from tenant_crm_native_tasks import NativeTaskAccessError
from test_internal_ai_tools import A, B, CA, PROFILE, workspace, db
from test_ai_customer_intake import channel, database, native_database, pglite_database
from test_sales_deal_candidates import deal, stage
from test_sales_outcome import create


def test_select_ambiguity_and_versioned_link(workspace,monkeypatch):
    monkeypatch.setattr(service,'_connect',lambda:workspace)
    origin=create(workspace,sales=True)
    ordinary=create(workspace,sales=False)
    stage(workspace,A)
    stage(workspace,B)
    contact=str(uuid4())
    workspace.execute("INSERT INTO saas_crm_native_contacts(id,tenant_id,display_name) VALUES(%s,%s,'Synthetic')",(contact,A))
    first=deal(workspace,'First',contact=contact)
    second=deal(workspace,'Second',contact=contact)
    unrelated=deal(workspace,'Unrelated')
    foreign=deal(workspace,'Foreign',tenant=B,connect=(CA,'synthetic'))
    workspace.commit()
    # Unit seam is the proof source; selection, commit, versions and ACL are real.
    monkeypatch.setattr(service,'_source',lambda cur,profile,task,remote:((CA,'synthetic'),None,contact))
    opts=service.choices(PROFILE,origin)
    assert {r['id'] for r in opts['choices']}=={first,second}
    assert opts['can_create'] is False
    for candidate in (unrelated,foreign):
        with pytest.raises(CRMAccessError,match='deal_unavailable'):
            service.link(PROFILE,origin,candidate,opts['task_version'])
    with pytest.raises(CRMAccessError,match='task_unavailable'):
        service.choices(PROFILE,ordinary)
    with pytest.raises(NativeTaskAccessError,match='task_conflict'):
        service.link(PROFILE,origin,first,'stale')
    linked=service.link(PROFILE,origin,second,opts['task_version'])
    assert linked['deal_id']==second
    with pytest.raises(CRMAccessError,match='task_already_linked'):
        service.link(PROFILE,origin,first,linked['task_version'])
    assert workspace.execute('SELECT deal_id::text,contact_id::text FROM saas_crm_native_tasks WHERE id=%s',(origin,))==[
        {'deal_id':second,'contact_id':contact}]


def test_external_task_requires_current_exact_persisted_source(workspace,monkeypatch):
    origin=create(workspace,sales=True)
    stage(workspace,A)
    route_id=str(uuid4())
    proof={'provider':'instagram','channel_id':CA,'conversation_id':'fixture-thread',
           'peer_id':'123','source_revision':'a'*64}
    saved={'kind':'dialog',**{k:proof[k] for k in ('provider','channel_id','conversation_id','source_revision')}}
    import json
    workspace.execute('UPDATE saas_crm_native_tasks SET origin=%s::jsonb WHERE id=%s',(json.dumps(saved),origin))
    workspace.execute('''INSERT INTO saas_external_dialog_routes
      (id,tenant_id,provider,account_id,thread_id,peer_id,source_revision) VALUES(%s,%s,%s,%s,%s,%s,%s)''',
      (route_id,A,*proof.values()))
    ident=deal(workspace,'Existing external')
    for kind,key in [('task',origin),('deal',ident)]:
        workspace.execute('''INSERT INTO saas_external_dialog_documents(tenant_id,route_id,kind,id,created_by)
            VALUES(%s,%s,%s,%s,11)''',(A,route_id,kind,key))
    workspace.commit()
    monkeypatch.setattr(service,'_connect',lambda:workspace)
    monkeypatch.setattr('tenant_external_dialog_documents._principal',lambda *_args,**_kw:None)
    for changed in (None,{**proof,'peer_id':'456'},{**proof,'source_revision':'b'*64}):
        with pytest.raises(CRMAccessError,match='task_origin_unavailable'):
            service.choices(PROFILE,origin,remote=changed)
    opts=service.choices(PROFILE,origin,remote=proof)
    assert [r['id'] for r in opts['choices']]==[ident]
    assert service.link(PROFILE,origin,ident,opts['task_version'],remote=proof)['deal_id']==ident
    assert len(workspace.execute('SELECT 1 FROM saas_external_document_edges WHERE tenant_id=%s AND route_id=%s',(A,route_id)))==1


def test_http_link_requires_same_browser_identity_origin_and_revision(workspace,monkeypatch):
    import asyncio
    import logging
    from aiohttp import web
    from aiohttp.test_utils import TestClient,TestServer
    from tenant_crm_native_task_api import handler

    monkeypatch.setattr(service,'_connect',lambda:workspace)
    monkeypatch.setattr(service,'_source',lambda *_:((CA,'case-synthetic'),None,None))
    task=create(workspace,sales=True)
    stage(workspace,A)
    existing=deal(workspace,'Existing',connect=(CA,'case-synthetic'))
    workspace.commit()
    app=web.Application()
    origin='https://crm.test'
    route='/task/{id}'
    endpoint=handler(lambda _: {**PROFILE,'role':'owner','active':True},origin,logging.getLogger(__name__))
    app.router.add_get(route,endpoint)
    app.router.add_post(route,endpoint)
    context={'expected_tenant_id':A,'expected_user_id':'11'}

    async def flow():
        async with TestClient(TestServer(app)) as client:
            path=f'/task/{task}'
            invalid=await client.get(path,params={'sales_deals':'1'})
            assert invalid.status==409
            response=await client.get(path,params={'sales_deals':'1',**context})
            assert response.status==200
            options=await response.json()
            assert options['choices'][0]['id']==existing
            data={'action':'link_sales_deal','deal_id':existing,**context}
            absent=await client.post(path,json=data,headers={'Origin':origin})
            assert absent.status==409
            data['expected_updated_at']=options['task_version']
            denied=await client.post(path,json=data,headers={'Origin':'https://elsewhere.test'})
            assert denied.status==403
            linked=await client.post(path,json=data,headers={'Origin':origin})
            assert linked.status==200 and (await linked.json())['deal_id']==existing
    asyncio.run(flow())


def test_create_from_task_blocks_duplicate_confirmed_customer(workspace,monkeypatch):
    import tenant_crm_native_deals as deals

    monkeypatch.setattr(deals,'_connect',lambda:workspace)
    monkeypatch.setattr(deals,'_ensure_schema',lambda _:None)
    monkeypatch.setattr(service,'_connect',lambda:workspace)
    stage(workspace,A)
    contact=str(uuid4())
    workspace.execute("INSERT INTO saas_crm_native_contacts(id,tenant_id,display_name) VALUES(%s,%s,'Synthetic')",(contact,A))
    workspace.commit()
    first=create(workspace,sales=True)
    second=create(workspace,sales=True)
    monkeypatch.setattr(service,'_source',lambda *_:((CA,'fixture'),None,contact))
    args={'actor_id':11,'deal_id':str(uuid4()),'source_task_id':first}
    with pytest.raises(CRMAccessError,match='task_context_changed'):
        deals.create_deal(A,'First','native:sales','active',**args)
    with pytest.raises(CRMAccessError,match='task_conflict'):
        deals.create_deal(A,'First','native:sales','active',sales_task_version='old',**args)
    r=deals.create_deal(A,'First','native:sales','active',**args,sales_task_version=service.choices(PROFILE,first)['task_version'])
    assert str(r['id'])==args['deal_id']
    old=service.choices(PROFILE,second)
    assert old['can_create'] is False and old['choices'][0]['id']==str(r['id'])
    with pytest.raises(CRMAccessError,match='sales_existing_deal'):
        deals.create_deal(A,'Duplicate','native:sales','active',actor_id=11,source_task_id=second,
                          sales_task_version=old['task_version'],deal_id=str(uuid4()))
    assert workspace.execute("SELECT count(*) AS n FROM saas_crm_native_deals WHERE contact_id=%s",(contact,))==[{'n':1}]


def test_native_postgres_concurrent_sales_tasks_share_one_deal(workspace,monkeypatch):
    import os
    if not os.environ.get('BEINTASKBOT_TEST_POSTGRES_DSN'):
        pytest.skip('Separate native PostgreSQL connections are required for the race')
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    import psycopg
    from psycopg.rows import dict_row
    import tenant_crm_native_deals as deals

    stage(workspace,A)
    contact=str(uuid4())
    workspace.execute("INSERT INTO saas_crm_native_contacts(id,tenant_id,display_name) VALUES(%s,%s,'Synthetic race')",(contact,A))
    workspace.commit()
    tasks=[create(workspace,sales=True) for _ in range(2)]
    versions=[workspace.execute("SELECT updated_at FROM saas_crm_native_tasks WHERE id=%s",(task,))[0]['updated_at'].isoformat()
              for task in tasks]
    workspace.commit()
    monkeypatch.setattr(deals,'_connect',lambda:psycopg.connect(workspace.dsn,row_factory=dict_row,
                                                              options='-c lock_timeout=8000'))
    monkeypatch.setattr(deals,'_ensure_schema',lambda _:None)
    monkeypatch.setattr(service,'_source',lambda *_:((CA,'fixture'),None,contact))
    barrier=Barrier(2)

    def compete(task,version):
        barrier.wait(8)
        try:
            deals.create_deal(A,'Training','native:sales','active',actor_id=11,
                              deal_id=str(uuid4()),source_task_id=task,sales_task_version=version)
        except CRMAccessError as error:
            assert error.code=='sales_existing_deal'
            return 'reused_required'
        return 'created'

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures=[pool.submit(compete,task,version) for task,version in zip(tasks,versions)]
        assert sorted(f.result(timeout=15) for f in futures)==['created','reused_required']
    assert workspace.execute("SELECT count(*) AS n FROM saas_crm_native_deals WHERE contact_id=%s",(contact,))==[{'n':1}]


def test_confirmed_fixture_dialog_can_link_deal_and_widget_reconnect_cannot(channel,workspace,monkeypatch):
    from datetime import datetime,timedelta,timezone
    import tenant_crm_native_deals as deals
    from tenant_sales_handoff import create_manual
    from tenant_linear_policy import TenantLinearError

    route,_,incoming,_,_=channel
    if route['provider'] not in ('connect','operator_widget'):
        pytest.skip('External provider scope is tested by exact fresh proof separately')
    monkeypatch.setattr(deals,'_connect',lambda:workspace)
    monkeypatch.setattr(deals,'_ensure_schema',lambda _:None)
    monkeypatch.setattr(service,'_connect',lambda:workspace)
    stage(workspace,A)
    workspace.commit()
    incoming('Please call about a CRM demonstration.')
    handoff=create_manual(PROFILE,{'origin':route,'request_id':str(uuid4()),'responsible_id':11,
        'text':'Synthetic call back','due_at':(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),
        'sales_callback':{'product':'CRM','business_type':'retail','contact_request':'demo'}})
    ident=str(handoff['id'])
    opts=service.choices(PROFILE,ident)
    assert opts['can_create'] is True
    new_id=str(uuid4())
    result=deals.create_deal(A,'Fixture sale','native:sales','active',actor_id=11,deal_id=new_id,
        source_task_id=ident,sales_task_version=opts['task_version'])
    assert str(result['id'])==new_id
    if route['provider']=='operator_widget':
        rows=workspace.execute("""SELECT kind FROM saas_external_dialog_documents
          WHERE tenant_id=%s ORDER BY kind""",(A,))
        assert rows==[{'kind':'deal'},{'kind':'task'}]
        workspace.execute("UPDATE saas_widget_sources SET generation='changed' WHERE tenant_id=%s",(A,))
        workspace.commit()
        with pytest.raises((CRMAccessError,TenantLinearError)):
            service.choices(PROFILE,ident)
