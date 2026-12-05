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
from test_instagram_ai import direct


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


def _convert_fixture(workspace,monkeypatch,route,remote=None):
    import asyncio
    from datetime import datetime,timedelta,timezone
    import tenant_crm_native_deals as deals
    import tenant_sales_deal_sources as sources
    import tenant_sales_deal_evidence as evidence
    from tenant_crm_native_tasks import set_task_state
    from tenant_sales_handoff import create_manual
    from tenant_linear_policy import TenantLinearError

    profile={**PROFILE,'role':'owner','active':True}
    for module in (deals,service,sources,evidence):
        monkeypatch.setattr(module,'_connect',lambda:workspace)
    monkeypatch.setattr(deals,'_ensure_schema',lambda _:None)
    stage(workspace,A)
    workspace.commit()
    proof=(remote or {}).get('proof')
    args={'origin':route,'request_id':str(uuid4()),'responsible_id':11,
        'text':'Synthetic sales consultation','due_at':(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),
        'sales_callback':{'product':'CRM','business_type':'retail','contact_request':'demo'}}
    handoff=create_manual(profile,args,remote=remote)
    ident=str(handoff['id'])
    assert str(create_manual(profile,args,remote=remote)['id'])==ident
    opts=service.choices(profile,ident,remote=proof)
    assert opts['can_create'] is True
    new_id=str(uuid4())
    result=deals.create_deal(A,'Fixture sale','native:sales','active',actor_id=11,deal_id=new_id,
        source_task_id=ident,sales_task_version=opts['task_version'],sales_route_proof=proof)
    assert str(result['id'])==new_id
    completed=set_task_state(A,ident,'completed',actor_id=11,sales_outcome='deal_linked')
    assert completed['sales_outcome']=='deal_linked' and str(completed['deal_id'])==new_id

    gateway={'proof':proof}
    async def read_synthetic_proof(actor,target,*,timeout):
        assert str(actor['tenant_id'])==A
        assert all(gateway['proof'][k]==target[k] for k in ('provider','channel_id','conversation_id'))
        return gateway['proof']
    monkeypatch.setattr(sources,'verify',read_synthetic_proof)
    visible=asyncio.run(sources.read(profile,new_id))
    assert [(item['provider'],item['channel_id'],item['conversation_id']) for item in visible['routes']]==[
        (route['provider'],route['channel_id'],route['conversation_id'])]
    assert {row['kind'] for row in evidence.read(A,11,new_id)['events']} >= {'task_created','task_completed'}
    persisted=workspace.execute("SELECT kind FROM saas_external_dialog_documents WHERE tenant_id=%s ORDER BY kind",(A,))
    assert persisted==([{'kind':'deal'},{'kind':'task'}] if route['provider']!='connect' else [])
    if route['provider']=='operator_widget':
        workspace.execute("UPDATE saas_widget_sources SET generation='changed' WHERE tenant_id=%s",(A,))
        workspace.commit()
        with pytest.raises((CRMAccessError,TenantLinearError)):
            service.choices(profile,ident)
        assert asyncio.run(sources.read(profile,new_id))['routes']==[]
    elif proof:
        gateway['proof']={**proof,'source_revision':'b'*64}
        assert asyncio.run(sources.read(profile,new_id))['routes']==[]


def test_confirmed_fixture_dialog_can_convert_and_open_scoped_history(channel,workspace,monkeypatch):
    from tenant_external_dialog_route import attest
    from tenant_ai_tool_source import tiktok_evidence
    route,current,incoming,_,_=channel
    incoming('Please call about a CRM demonstration. My number is +994700000001.')
    remote=None
    if route['provider']=='tiktok':
        target={key:route[key] for key in ('provider','channel_id','conversation_id')}|{'lead_id':0}
        proof=attest(target,{'thread':route['conversation_id'],'peer':'synthetic-peer','generation':'a'*32})
        remote=tiktok_evidence(PROFILE,route,{'work':{'state':'accepted','operator':11,'revision':4},
            'messages':current['messages']},proof)
    _convert_fixture(workspace,monkeypatch,route,remote)


def test_instagram_fixture_can_convert_and_open_scoped_history(direct,workspace,monkeypatch):
    import asyncio
    from tenant_instagram_ai import read_evidence
    profile,route,page,cmd=direct
    page['messages'][0]['body']='Please call about a CRM demonstration. My number is +994700000001.'
    remote=asyncio.run(read_evidence(profile,route))
    _convert_fixture(workspace,monkeypatch,{**route,'source_revision':cmd['source_revision']},remote)


@pytest.mark.parametrize('visibility',['self','department'])
def test_existing_deal_scope_is_rechecked_after_manager_saw_choice(workspace,monkeypatch,visibility):
    import json
    import tenant_sales_deal_evidence as evidence

    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
    monkeypatch.setattr(service,'_connect',lambda:workspace)
    monkeypatch.setattr(evidence,'_connect',lambda:workspace)
    stage(workspace,A)
    for code in ('sales','other'):
        ident=str(uuid4())
        workspace.execute('INSERT INTO saas_tenant_departments(tenant_id,id,name) VALUES(%s,%s,%s)',(A,ident,code))
        if code=='sales':
            sales=ident
        else:
            other=ident
    for employee in (33,44):
        workspace.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,department_id)
            VALUES(%s,%s,'manager',%s)""",(A,employee,sales))
    settings={'33':{'access_scopes':{'tasks':{'view':'self','update':'self'},
        'deals':{'view':visibility,'update':visibility,'create':'self'}}}}
    workspace.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
        VALUES(%s,'members',%s::jsonb) ON CONFLICT(tenant_id,policy_key)
        DO UPDATE SET value=EXCLUDED.value""",(A,json.dumps(settings)))
    workspace.commit()
    ident=create(workspace,sales=True)
    workspace.execute('UPDATE saas_crm_native_tasks SET access_responsible_id=33,responsible_id=33 WHERE id=%s',(ident,))
    target=deal(workspace,'Protected match',connect=(CA,'synthetic'))
    owner=33 if visibility=='self' else 44
    workspace.execute('UPDATE saas_crm_native_deals SET access_responsible_id=%s WHERE id=%s',(owner,target))
    workspace.commit()
    monkeypatch.setattr(service,'_source',lambda *_:((CA,'synthetic'),None,None))
    employee={'tenant_id':A,'telegram_id':33,'role':'owner'}  # stale input is not trusted
    allowed=service.choices(employee,ident)
    assert [row['id'] for row in allowed['choices']]==[target]
    assert evidence.read(A,33,target)['events']==[]
    if visibility=='self':
        workspace.execute('UPDATE saas_crm_native_deals SET access_responsible_id=44 WHERE id=%s',(target,))
    else:
        workspace.execute('UPDATE saas_tenant_members SET department_id=%s WHERE tenant_id=%s AND telegram_id=44',(other,A))
    workspace.commit()
    denied=service.choices(employee,ident)
    assert denied['choices']==[] and denied['can_create'] is False
    with pytest.raises(CRMAccessError,match='deal_unavailable'):
        service.link(employee,ident,target,allowed['task_version'])
    with pytest.raises(CRMAccessError,match='deal_unavailable'):
        evidence.read(A,33,target)
    assert workspace.execute('SELECT deal_id FROM saas_crm_native_tasks WHERE id=%s',(ident,))==[{'deal_id':None}]
