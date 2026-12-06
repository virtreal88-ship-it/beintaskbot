"""Instagram uses real CRM approvals and receipts against the existing SQL fixture."""
import asyncio
import json
import os
import time
from unittest.mock import Mock
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet

import tenant_instagram_ai as ig
import tenant_instagram_inbox as inbox
import tenant_instagram_work as work
import tenant_tiktok_ai_draft as drafts
from tenant_ai_tool_source import make_route
from tenant_external_dialog_schema import migrate
from tenant_linear_policy import TenantLinearError
from test_ai_crm_tools_sources import configure,proposals,seed_trigger
from test_internal_ai_tools import A,AGENT,PROFILE,database,db,grant,live,runtime,scenario,simulations,task_count,tools,workspace

# The shared CI job already supplies localhost PostgreSQL. Keep the existing
# portable PGlite fixture for developer machines without a native test instance.
if os.environ.get('BEINTASKBOT_TEST_POSTGRES_DSN'):
    from test_connect_channel_multiprocess import database


@pytest.fixture
def direct(workspace,monkeypatch):
    source=str(uuid4())
    profile={**PROFILE,'active':True,'role':'owner'}
    route=make_route('instagram',source,'direct-thread',0)
    for key,val in {'INSTAGRAM_TENANT_ID':A,'INSTAGRAM_SOURCE_ID':source,'INSTAGRAM_INBOX_ENABLED':'1'}.items():
        monkeypatch.setenv(key,val)
    for module in (ig,work,drafts):
        monkeypatch.setattr(module,'_connect',lambda:workspace)
    with workspace.cursor() as cur:
        migrate(cur)
        work.provision_schema(cur)
    configure(workspace,'instagram',source)
    page={'dialog':{'id':'direct-thread','provider':'instagram','peer':'331','account_id':'330','generation':'a'*32,
                    'last_incoming':'one','incoming_at':int(time.time()*1e6)},
          'messages':[{'thread':'direct-thread','id':'one','direction':'incoming','sender':'331','kind':'text','body':'Customer question'}]}
    rev=work.source_revision(source,'a'*32,'331')
    work.operate(profile,'work',page,rev,{'thread':'direct-thread','action':'accept','request':str(uuid4()),'revision':0})
    async def fetch(url,headers,params):
        assert params=={'thread':'direct-thread','limit':params['limit']}
        return {**page,'messages':page['messages'][-int(params['limit']):]}
    monkeypatch.setattr(inbox,'_fetch',fetch)
    monkeypatch.setattr('tenant_instagram_api.target',lambda *args:('local-test-transport',{}))
    cmd={'thread':'direct-thread','request':str(uuid4()),'revision':1,'source_revision':rev,'source_message_id':'one'}
    return profile,route,page,cmd


def synthetic_model(workspace,monkeypatch):
    cipher=Fernet(Fernet.generate_key())
    secret=cipher.encrypt(json.dumps({'tenant_id':A,'provider':'chat_ai','api_key':'test-only'}).encode())
    workspace.execute("""INSERT INTO saas_tenant_integrations(tenant_id,provider,status,secrets,metadata)
      VALUES(%s,'chat_ai','connected',%s,'{"enabled":true,"consent":true}')""",(A,secret))
    workspace.commit()
    monkeypatch.setattr(drafts,'_fernet',lambda:cipher)
    model=Mock(return_value=('Operator draft',{'input_tokens':20,'output_tokens':5,'total_tokens':25}))
    monkeypatch.setattr('tenant_chat_ai_provider.generate',model)
    return model


@pytest.mark.parametrize('mode',['reply','review'])
def test_editable_draft_binds_exact_incoming_and_is_idempotent(direct,workspace,monkeypatch,mode):
    profile,route,page,cmd=direct
    model=synthetic_model(workspace,monkeypatch)
    response=asyncio.run(ig.draft(profile,mode,cmd))
    assert response['text']=='Operator draft' and response['source_message_id']=='one'
    assert asyncio.run(ig.draft(profile,mode,cmd))==response
    model.assert_called_once()
    assert workspace.execute("SELECT provider,status FROM saas_chat_ai_runs")[0]=={'provider':'instagram','status':'completed'}
    for field,value in (('revision',0),('source_message_id','other'),('source_revision','0'*64)):
        with pytest.raises(TenantLinearError):asyncio.run(ig.draft(profile,mode,{**cmd,field:value}))
    model.assert_called_once()


@pytest.mark.parametrize('mode',['reply','review'])
def test_opaque_instagram_id_and_older_unverified_history(direct,workspace,monkeypatch,mode):
    profile,route,page,cmd=direct
    model=synthetic_model(workspace,monkeypatch)
    mid='aWdfZAG1'+('x'*1016)
    cmd['source_message_id']=page['dialog']['last_incoming']=page['messages'][0]['id']=mid
    page['messages'].insert(0,{**page['messages'][0],'id':'old-unknown','direction':'unknown','sender':'',
                               'body':'Unverified history'})
    result=asyncio.run(ig.draft(profile,mode,cmd))
    assert result['source_message_id']==mid and result['text']=='Operator draft'
    model.assert_called_once()
    assert model.call_args.args[3]==[{'speaker':'customer','text':'Customer question'}]


@pytest.mark.parametrize('case',['unverified-latest','other-thread','other-sender','oversized-id'])
def test_unattested_latest_message_never_reaches_model(direct,workspace,monkeypatch,case):
    profile,route,page,cmd=direct
    model=synthetic_model(workspace,monkeypatch)
    if case=='unverified-latest':
        page['messages'].append({**page['messages'][0],'id':'unverified','direction':'unknown','sender':''})
    elif case=='other-thread':
        page['messages'][0]['thread']='different-thread'
    elif case=='other-sender':
        page['messages'][0]['sender']='999'
    else:
        mid='x'*1025
        cmd['source_message_id']=page['dialog']['last_incoming']=page['messages'][0]['id']=mid
    with pytest.raises(TenantLinearError,match='ai_tool_context_changed'):
        asyncio.run(ig.draft(profile,'reply',cmd))
    model.assert_not_called()


def test_new_inbound_during_generation_discards_draft_and_operations(direct,workspace,monkeypatch):
    profile,route,page,cmd=direct
    model=synthetic_model(workspace,monkeypatch)
    def arrival(*args,**kwargs):
        page['messages'].append({**page['messages'][0],'id':'two','body':'New customer text'})
        page['dialog']['last_incoming']='two'
        return 'Old draft',{'input_tokens':12,'output_tokens':3,'total_tokens':15}
    model.side_effect=arrival
    with pytest.raises(TenantLinearError,match='context_changed'):
        asyncio.run(ig.draft(profile,'reply',cmd))
    assert workspace.execute("SELECT status,result FROM saas_chat_ai_runs")[0]=={'status':'skipped','result':None}
    assert not workspace.execute("SELECT id FROM saas_ai_tool_operations")


@pytest.mark.parametrize('action,tool,fields,table',[
    ('crm_create_task','task.create',{},'saas_crm_native_tasks'),
    ('crm_create_case','case.create',{'crm_case_title':'Customer question','crm_case_description':'Need help','crm_case_steps':'Respond'},'saas_support_tickets'),
    ('crm_create_deal','deal.create',{'native_deal_title':'Discuss order','native_pipeline_id':'native:sales','native_stage_id':'new'},'saas_crm_native_deals')])
def test_approval_creates_one_document_on_verified_route(direct,workspace,action,tool,fields,table):
    profile,route,page,cmd=direct
    tools.settings(profile,AGENT,{'expected_version':0,'grants':{tool:'approval'}})
    trigger=seed_trigger(workspace,[action],**fields)
    if tool=='deal.create':
        workspace.execute("""INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,settings)
            VALUES(%s,'native:sales','{"provider":"beintaskbot"}')""",(A,))
        workspace.execute("INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id) VALUES(%s,'native:sales','new')",(A,))
    workspace.commit()
    evidence=asyncio.run(ig.read_evidence(profile,route))
    op,=proposals(workspace,route,'one',trigger,evidence)
    for _ in range(2):
        assert asyncio.run(runtime.resolve_request(profile,op['id'],{'decision':'approve'}))['state']=='applied'
    assert workspace.execute('SELECT count(*) AS n FROM '+table)[0]['n']==1
    if tool=='task.create':
        task=workspace.execute("SELECT origin,deal_id FROM saas_crm_native_tasks")[0]
        assert task=={'origin':{**route,'source_revision':cmd['source_revision']},'deal_id':None}
    assert workspace.execute("""SELECT source_revision FROM saas_external_dialog_routes r JOIN saas_external_dialog_documents d
        ON (r.tenant_id,r.id)=(d.tenant_id,d.route_id) WHERE provider='instagram'""")[0]['source_revision']==cmd['source_revision']


@pytest.mark.parametrize('event',['customer','operator','close','expired','transfer','internal_comment'])
def test_followup_stops_before_effect(direct,workspace,event):
    profile,route,page,cmd=direct
    grant()
    sid=str(uuid4())
    simulations.execute(profile,AGENT,{'action':'save','id':sid,'expected_version':0,'config':scenario()})
    inputs={k:v for k,v in route.items() if k!='kind'}
    command={**inputs,'lead_id':0,'source_revision':cmd['source_revision'],'action':'start','scenario_id':sid,
             'scenario_version':1,'revision':1,'source_message_id':'one'}
    sequence=asyncio.run(live.execute_request(profile,command))['sequences'][0]
    if event in ('customer','operator'):
        incoming=event=='customer'
        page['messages'].append({**page['messages'][0],'id':'two','direction':'incoming' if incoming else 'outgoing',
                                 'sender':'331' if incoming else '330','body':'Updated text'})
        if incoming:page['dialog']['last_incoming']='two'
    elif event=='close':
        work.operate(profile,'work',page,cmd['source_revision'],{'action':'close','revision':1,'request':str(uuid4())})
    elif event=='transfer':
        workspace.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
             VALUES(%s,33,'manager','Staff','["dialogs","operator_api"]')""",(A,))
        workspace.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
             VALUES(%s,%s,'{"employee_ids":[33]}')""",(A,'instagram_dialog_source_'+route['channel_id']))
        workspace.commit()
        work.operate(profile,'work',page,cmd['source_revision'],
                     {'action':'transfer','revision':1,'target':'33','request':str(uuid4())})
    elif event=='internal_comment':
        work.operate(profile,'comment',page,cmd['source_revision'],
                     {'note':'Private note for staff','revision':1,'request':str(uuid4())})
    else:
        page['dialog']['incoming_at']-=90_000_000_000
    workspace.execute("UPDATE saas_ai_follow_up_live SET last_step_at=now()-interval '2 minutes' WHERE id=%s",(sequence['id'],))
    workspace.commit()
    import logging
    asyncio.run(live.tick_remote(logging.getLogger(__name__)))
    status=workspace.execute("SELECT state,reason FROM saas_ai_follow_up_live")[0]
    if event=='internal_comment':
        assert status['state']=='active'
        assert workspace.execute("SELECT state FROM saas_ai_tool_operations WHERE tool_id='task.create'")[0]['state']=='pending'
    else:
        assert status['state']=='stopped'
        if event in ('customer','operator'):
            assert status['reason']==('customer_replied' if event=='customer' else 'staff_replied')
    assert task_count(workspace)==0


def test_followup_automatic_task_requires_explicit_grant(direct,workspace):
    import logging
    profile,route,page,cmd=direct
    tools.settings(profile,AGENT,{'expected_version':0,'grants':{'task.create':'automatic'}})
    sid=str(uuid4())
    simulations.execute(profile,AGENT,{'action':'save','id':sid,'expected_version':0,'config':scenario()})
    command={'provider':'instagram','channel_id':route['channel_id'],'conversation_id':cmd['thread'],'lead_id':0,
             'source_revision':cmd['source_revision'],'action':'start','scenario_id':sid,
             'scenario_version':1,'revision':1,'source_message_id':'one'}
    with pytest.raises(TenantLinearError,match='changed'):
        asyncio.run(live.execute_request(profile,{**command,'source_revision':'c'*64}))
    ident=asyncio.run(live.execute_request(profile,command))['sequences'][0]['id']
    workspace.execute("UPDATE saas_ai_follow_up_live SET last_step_at=now()-interval '2 minutes' WHERE id=%s",(ident,))
    workspace.commit()
    logger=logging.getLogger(__name__)
    asyncio.run(live.tick_remote(logger))
    for _ in range(2):asyncio.run(runtime.run_automatic_tick(logger))
    assert task_count(workspace)==1
    assert workspace.execute("SELECT state FROM saas_ai_tool_operations WHERE tool_id='task.create'")[0]['state']=='applied'


def test_http_draft_requires_origin_revision_and_current_actor(direct,workspace,monkeypatch):
    from aiohttp import web
    from aiohttp.test_utils import TestClient,TestServer
    profile,route,page,cmd=direct
    model=synthetic_model(workspace,monkeypatch)
    origin='https://crm.test'
    app=web.Application()
    async def endpoint(request):
        return await inbox.handle(request,lambda _:profile,origin)
    app.router.add_route('*','/dialogs',endpoint)
    query={'ai':'reply','expected_tenant_id':A,'expected_user_id':'11'}
    async def exercise():
        async with TestClient(TestServer(app)) as client:
            denied=await client.post('/dialogs',params=query,json=cmd,headers={'Origin':'https://other.test'})
            assert denied.status==403
            stale=await client.post('/dialogs',params={**query,'expected_user_id':'33'},json=cmd,headers={'Origin':origin})
            assert stale.status==409
            invalid=await client.post('/dialogs',params=query,json={**cmd,'agent_id':AGENT},headers={'Origin':origin})
            assert invalid.status==400
            result=await client.post('/dialogs',params=query,json=cmd,headers={'Origin':origin})
            assert result.status==200 and (await result.json())['text']=='Operator draft'
    monkeypatch.setattr(inbox,'target',lambda *args:('local-test-transport',{}))
    asyncio.run(exercise())
    model.assert_called_once()


def test_select_agent_per_dialog_and_invalidate_previous_approval(direct,workspace,monkeypatch):
    profile,route,page,cmd=direct
    provider=synthetic_model(workspace,monkeypatch)
    grant()
    trigger=seed_trigger(workspace,['crm_create_task'])
    evidence=asyncio.run(ig.read_evidence(profile,route))
    op,=proposals(workspace,route,'one',trigger,evidence)
    other=str(uuid4())
    workspace.execute("""INSERT INTO saas_ai_agents(tenant_id,id,name,created_by,enabled,model,scopes)
        VALUES(%s,%s,'Second agent',11,TRUE,'synthetic-model',%s)""",
        (A,other,json.dumps([{'provider':'instagram','channel_id':route['channel_id']}])))
    workspace.commit()
    history=work.operate(profile,'history',page,cmd['source_revision'],{})
    before=ig.options(profile,history)
    assert not before['available'] and {x['id'] for x in before['assignment']['agents']}=={AGENT,other}
    choose={**cmd,'agent_id':other,'assignment_revision':0}
    for _ in range(2):
        assert asyncio.run(ig.draft(profile,'assign',choose))=={'state':'applied','assignment_revision':1}
    assert ig.options(profile,history)['agent_name']=='Second agent'
    assert ig.options(profile,history)['assignment']['current_agent_id']==other
    with pytest.raises(TenantLinearError,match='context_changed'):
        asyncio.run(runtime.resolve_request(profile,op['id'],{'decision':'approve'}))
    with pytest.raises(TenantLinearError,match='context_changed'):
        asyncio.run(ig.draft(profile,'assign',{**choose,'request':str(uuid4()),'agent_id':AGENT}))
    asyncio.run(ig.draft(profile,'assign',{**choose,'request':str(uuid4()),'agent_id':None,'assignment_revision':1}))
    assert not ig.options(profile,history)['available']
    provider.assert_not_called()
    assert task_count(workspace)==0


def test_transfer_requires_current_membership_and_presence(direct,workspace,monkeypatch):
    profile,route,page,cmd=direct
    from tenant_dialog_presence import migrate as migrate_presence
    monkeypatch.setenv('TENANT_DIALOG_EMPLOYEE_STATUS_ENABLED','false')
    monkeypatch.setenv('BEINSYSTEMS_OPERATOR_TENANT_ID',A)
    with workspace.cursor() as cur:migrate_presence(cur)
    workspace.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
        VALUES(%s,33,'manager','Synthetic staff','["dialogs","operator_api"]')""",(A,))
    workspace.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
        VALUES(%s,%s,'{"employee_ids":[33]}')""",(A,'instagram_dialog_source_'+route['channel_id']))
    workspace.execute("""INSERT INTO saas_dialog_employee_presence(tenant_id,employee_id,status,updated_by)
        VALUES(%s,33,'away',33)""",(A,))
    tools.settings(profile,AGENT,{'expected_version':0,'grants':{'dialog.transfer':'approval'}})
    trigger=seed_trigger(workspace,['crm_transfer_dialog'],native_responsible_id=33)
    workspace.commit()
    op,=proposals(workspace,route,'one',trigger,asyncio.run(ig.read_evidence(profile,route)))
    with pytest.raises(TenantLinearError,match='target_unavailable'):
        asyncio.run(runtime.resolve_request(profile,op['id'],{'decision':'approve'}))
    assert workspace.execute("SELECT operator_id FROM saas_instagram_dialog_work")[0]['operator_id']==11
    page['dialog']['last_incoming']='two'
    page['messages'].append({**page['messages'][0],'id':'two'})
    workspace.execute("UPDATE saas_dialog_employee_presence SET status='online' WHERE tenant_id=%s AND employee_id=33",(A,))
    workspace.commit()
    next_op,=proposals(workspace,route,'two',trigger,asyncio.run(ig.read_evidence(profile,route)))
    assert asyncio.run(runtime.resolve_request(profile,next_op['id'],{'decision':'approve'}))['result']=={'responsible_id':33}
    assert workspace.execute("SELECT operator_id FROM saas_instagram_dialog_work")[0]['operator_id']==33
    assert workspace.execute("SELECT count(*) AS n FROM saas_instagram_dialog_events WHERE action='transfer'")[0]['n']==1
    with pytest.raises(TenantLinearError):
        asyncio.run(runtime.resolve_request(profile,next_op['id'],{'decision':'approve'}))


def test_invalid_peer_generation_and_actor_revocation_hide_tools(direct,workspace):
    profile,route,page,cmd=direct
    grant()
    trigger=seed_trigger(workspace,['crm_create_task'])
    op,=proposals(workspace,route,'one',trigger,asyncio.run(ig.read_evidence(profile,route)))
    original=page['dialog'].copy()
    for override in ({'provider':'tiktok'},{'id':'other'},{'generation':'b'*32},{'peer':'323'},{'peer':None}):
        page['dialog']={**original,**override}
        with pytest.raises(TenantLinearError): asyncio.run(runtime.resolve_request(profile,op['id'],{'decision':'approve'}))
    page['dialog']=original
    workspace.execute('UPDATE saas_tenant_members SET active=false WHERE tenant_id=%s AND telegram_id=11',(A,))
    workspace.commit()
    with pytest.raises(TenantLinearError): asyncio.run(runtime.resolve_request(profile,op['id'],{'decision':'approve'}))
    assert task_count(workspace)==0


def test_agent_configuration_requires_employee_source_grant(direct,workspace):
    from tenant_ai_scoped_access import require_sources
    from tenant_instagram_source import agent_channel
    from tenant_scoped_access_store import read_access_profile
    _,route,_,_=direct
    source=route['channel_id']
    scope=[{'provider':'instagram','channel_id':source}]
    workspace.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
        VALUES(%s,33,'manager','Synthetic staff','["dialogs","operator_api"]')""",(A,))
    with workspace.cursor() as cur:
        assert agent_channel(cur,A,11)==source and agent_channel(cur,A,33) is None
        with pytest.raises(TenantLinearError,match='access_denied'):
            require_sources(cur,read_access_profile(cur,A,33),scope,write=True)
        cur.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
            VALUES(%s,%s,'{"employee_ids":[33]}')""",(A,'instagram_dialog_source_'+source))
        assert agent_channel(cur,A,33)==source
        require_sources(cur,read_access_profile(cur,A,33),scope,write=True)


def test_scoped_employee_can_draft_only_text_for_owned_instagram_dialog(direct,workspace,monkeypatch):
    from tenant_policy import TenantPolicy
    from tenant_scoped_access_store import read_access_profile

    _,route,page,cmd=direct
    source=route['channel_id']
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
    model=synthetic_model(workspace,monkeypatch)
    workspace.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,permissions)
        VALUES(%s,33,'manager','["dialogs","deals"]'),(%s,34,'manager','["dialogs","deals"]')""",(A,A))
    person={'ai_enabled':True,'access_scopes':{'dialogs':{'view':'self','update':'self'},
                                            'deals':{'view':'self','update':'self'}}}
    workspace.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
         VALUES(%s,'members',%s::jsonb),(%s,%s,'{"employee_ids":[33,34]}')
         ON CONFLICT(tenant_id,policy_key) DO UPDATE SET value=saas_tenant_workflow_policies.value||EXCLUDED.value""",
         (A,json.dumps({'33':person,'34':person}),A,'instagram_dialog_source_'+source))
    workspace.execute("UPDATE saas_instagram_dialog_work SET operator_id=33")
    workspace.commit()
    with workspace.cursor() as cur:
        staff=read_access_profile(cur,A,33)
        other=read_access_profile(cur,A,34)
    assert TenantPolicy(staff).can_format_support_case_with_ai()
    assert not TenantPolicy(staff).can_read_legacy_crm()
    page['work']={'revision':1,'source_revision':cmd['source_revision']}
    ai=ig.options(staff,page)
    assert ai['available'] and not any(k in ai for k in ('crm_tools','review','assignment'))
    documents=Mock(side_effect=AssertionError('Must not read CRM documents in text-only mode'))
    prepare=Mock(side_effect=AssertionError('Must not prepare CRM operations in text-only mode'))
    monkeypatch.setattr(runtime,'automatic_documents',documents)
    monkeypatch.setattr(runtime,'prepare',prepare)
    with pytest.raises(TenantLinearError,match='dialog_unavailable'):
        asyncio.run(ig.draft(other,'reply',cmd))
    model.assert_not_called()
    assert asyncio.run(ig.draft(staff,'reply',cmd))['text']=='Operator draft'
    model.assert_called_once()
    assert model.call_args.args[3]==[{'speaker':'customer','text':'Customer question'}]
    assert 'extra_context' not in model.call_args.kwargs
    documents.assert_not_called()
    prepare.assert_not_called()
    assert asyncio.run(ig.draft(staff,'review',{**cmd,'request':str(uuid4())}))['available'] is False
    workspace.execute("""UPDATE saas_tenant_workflow_policies SET value=jsonb_set(value,'{33,ai_enabled}','false')
        WHERE tenant_id=%s AND policy_key='members'""",(A,))
    workspace.commit()
    assert ig.options(staff,page)['available'] is False
    with pytest.raises(TenantLinearError,match='ai_permission_required'):
        asyncio.run(ig.draft(staff,'reply',{**cmd,'request':str(uuid4())}))
    model.assert_called_once()


@pytest.mark.parametrize('mode,model_name,registry,cap,blocked',[
    ('reply','gpt-6.2-sol','{}',2_000_000,None),
    ('reply','gpt-6.2-sol','{}',1,'ai_spend_budget_exhausted'),
    ('reply','gpt-6.2-sol','{"gpt-6.2-sol":null}',2_000_000,'ai_spend_price_unknown'),
    ('reply','gpt-6.2-sol','not-json',2_000_000,'ai_spend_price_unknown'),
    ('reply','unknown-model','{}',2_000_000,'ai_spend_price_unknown'),
    ('review','gpt-6.2-sol','{}',2_000_000,None),
    ('reply','gpt-6-luna','{}',2_000_000,None),
])
def test_instagram_draft_and_review_use_standard_reserve_without_relaxing_cap(
        direct,workspace,monkeypatch,mode,model_name,registry,cap,blocked):
    from tenant_ai_spend_budget import price
    profile,_,_,cmd=direct
    model=synthetic_model(workspace,monkeypatch)
    monkeypatch.setattr('tenant_ai_spend_budget._connect',lambda:workspace)
    monkeypatch.setenv('AI_TENANT_SPEND_LIMITS_MICROUSD',json.dumps({A:cap}))
    monkeypatch.setenv('AI_MODEL_PRICES_MICROUSD_PER_MILLION',registry)
    workspace.execute("UPDATE saas_ai_agents SET model=%s WHERE tenant_id=%s AND id=%s",(model_name,A,AGENT))
    workspace.commit()
    if blocked:
        with pytest.raises(TenantLinearError,match=blocked):
            asyncio.run(ig.draft(profile,mode,cmd))
        model.assert_not_called()
        assert not workspace.execute("SELECT id FROM saas_ai_spend_reservations")
        return
    result=asyncio.run(ig.draft(profile,mode,cmd))
    assert result['text']=='Operator draft'
    model.assert_called_once()
    assert model.call_args.kwargs['service_tier']=='default'
    assert price(model_name) is None  # Non-Responses routes cannot pick up the fallback.
    ledger=workspace.execute("SELECT state,actual_microusd,reserved_microusd FROM saas_ai_spend_reservations")[0]
    assert ledger['state']=='settled'
    assert 0<ledger['actual_microusd']<=ledger['reserved_microusd']<=cap
    assert asyncio.run(ig.draft(profile,mode,cmd))==result
    model.assert_called_once()


def test_sales_callback_review_uses_native_task_and_exact_instagram_origin(direct,workspace,monkeypatch):
    from tenant_ai_semantic_triggers import validate
    profile,route,page,cmd=direct
    model=synthetic_model(workspace,monkeypatch)
    tools.settings(profile,AGENT,{'expected_version':0,'grants':{'task.create':'approval'}})
    workspace.execute("""UPDATE saas_ai_agents SET mode='review'
        WHERE tenant_id=%s AND id=%s""",(A,AGENT))
    rule=seed_trigger(workspace,['crm_create_task'],
        semantic=validate({'text':'Explicit sales callback','intake':'manager_request','limit':0}),
        native_task_text='Sales callback',crm_task_due_hours=3,
        sales_handoff={'mode':'fixed','manager_ids':[11]})
    workspace.commit()
    page['messages'][0]['body']='Call me about the warehouse demo. My phone is +15550150101.'
    model.return_value=(json.dumps({'reply':'Synthetic reply','matched':[rule],
        'intake':{'intent':'manager_request','reason':'Customer asked','need':'Warehouse demonstration',
            'product':'Inventory','related_case':None,'business_type':'Retail',
            'contact_request':'demo'}}),{'input_tokens':20,'output_tokens':5,'total_tokens':25})
    result=asyncio.run(ig.draft(profile,'review',cmd))
    operation,=result['tool_operations']
    assert not workspace.execute('SELECT id FROM saas_crm_native_tasks')
    approval=asyncio.run(runtime.resolve_request(profile,operation['id'],{'decision':'approve'}))
    assert approval['state']=='applied'
    saved,=workspace.execute('SELECT sales_handoff,origin,responsible_id FROM saas_crm_native_tasks')
    assert saved['origin']=={**route,'source_revision':cmd['source_revision']}
    assert saved['responsible_id']==11
    assert saved['sales_handoff']=={'product':'Inventory','business_type':'Retail',
        'contact_request':'demo','phone':'+15550150101','phone_state':'customer_supplied'}


@pytest.mark.parametrize('invalidate',['none','seen-missing','late-arrival','later-inbound','new-generation','reassigned','revoked','paused'])
def test_instagram_sales_task_followup_requires_exact_original_completion_and_fresh_attestation(direct,workspace,invalidate):
    from tenant_crm_native_tasks import set_task_state
    from test_sales_outcome import create
    profile,route,page,cmd=direct
    grant()
    scenario_id=str(uuid4())
    simulations.execute(profile,AGENT,{'action':'save','id':scenario_id,'expected_version':0,'config':{
        'name':'Follow up a call','condition':'No answer','enabled':True,'sales_event':'no_answer',
        'message_limit':0,'steps':[{'kind':'task.create','delay':1,'unit':'minutes','content':'Try another call'}]}})
    task=create(workspace,sales=True)
    origin={key:route[key] for key in ('kind','provider','channel_id','conversation_id')}
    origin['source_revision']=cmd['source_revision']
    workspace.execute("UPDATE saas_crm_native_tasks SET origin=%s::jsonb WHERE id=%s",(json.dumps(origin),task))
    workspace.commit()
    set_task_state(A,task,'completed',actor_id=11,sales_outcome='no_answer')
    stamp=page['dialog']['incoming_at']
    if invalidate!='seen-missing':
        page['dialog']['incoming_first_seen_us']=stamp
    command={**{k:v for k,v in route.items() if k!='kind'},'lead_id':0,'source_revision':cmd['source_revision'],
             'task_id':task,'action':'start_sales','scenario_id':scenario_id,'scenario_version':1}
    if invalidate=='late-arrival':
        page['dialog']['incoming_first_seen_us']=int(time.time()*1e6)+500_000
    if invalidate in ('seen-missing','late-arrival'):
        with pytest.raises(TenantLinearError,match='ai_follow_up_changed'):
            asyncio.run(live.execute_request(profile,command))
        assert not workspace.execute("SELECT id FROM saas_ai_follow_up_live")
        return
    created=asyncio.run(live.execute_request(profile,command))['sales_sequence']
    assert created['state']=='active'
    workspace.execute("UPDATE saas_ai_follow_up_live SET last_step_at=now()-interval '2 minutes' WHERE id=%s",(created['id'],))
    workspace.commit()
    asyncio.run(live.tick_remote(Mock()))
    listing={k:v for k,v in command.items() if k not in {'scenario_id','scenario_version'}}
    listing['action']='list_sales'
    pending=asyncio.run(live.execute_request(profile,listing))['sales_sequence']
    assert pending['approval_text']=='Try another call'
    if invalidate=='later-inbound':
        page['messages'].append({**page['messages'][0],'id':'new'})
        page['dialog']['last_incoming']='new'
    elif invalidate=='new-generation':
        page['dialog']['generation']='b'*32
    elif invalidate=='reassigned':
        workspace.execute("INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name) VALUES(%s,33,'manager','Other')",(A,))
        workspace.execute("UPDATE saas_instagram_dialog_work SET operator_id=33,revision=revision+1 WHERE tenant_id=%s",(A,))
    elif invalidate=='revoked':
        workspace.execute("UPDATE saas_tenant_members SET active=false WHERE tenant_id=%s AND telegram_id=11",(A,))
    elif invalidate=='paused':
        workspace.execute("""INSERT INTO saas_ai_conversation_state(tenant_id,provider,channel_id,conversation_id,agent_id,state)
           VALUES(%s,'instagram',%s,%s,%s,'paused')""",(A,cmd['source_revision'],route['conversation_id'],AGENT))
    workspace.commit()
    if invalidate=='none':
        assert asyncio.run(runtime.resolve_request(profile,pending['approval_id'],{'decision':'approve'}))['state']=='applied'
        assert task_count(workspace)==2
    else:
        with pytest.raises(TenantLinearError):
            asyncio.run(runtime.resolve_request(profile,pending['approval_id'],{'decision':'approve'}))
        assert task_count(workspace)==1
