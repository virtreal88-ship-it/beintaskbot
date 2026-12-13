"""Internal AI operations against a disposable PostgreSQL-compatible database."""
import asyncio
import logging
from uuid import uuid4

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

import tenant_ai_crm_tool_runtime as runtime
import tenant_ai_follow_up_live as live
import tenant_ai_follow_up_store as simulations
import tenant_ai_tool_grants as tools
import tenant_crm_native_tasks as tasks
from tenant_crm_native_schema import migrate_native_contacts
from tenant_linear_policy import TenantLinearError
from test_tenant_support_inbox import A, B, CA, CB, AGENT, PROFILE, database, db, seed_job

ROUTE = {'kind':'dialog','provider':'connect','channel_id':CA,'conversation_id':'client','lead_id':41}
REQUEST_ROUTE = {key:value for key,value in ROUTE.items() if key!='kind'}


@pytest.fixture
def workspace(db,monkeypatch):
    monkeypatch.setenv('AI_AGENTS_ENABLED','1')
    for module in (runtime,live,simulations,tools,tasks):
        monkeypatch.setattr(module,'_connect',lambda:db)
    with db.cursor() as cur:
        migrate_native_contacts(cur)
        tools.provision_schema(cur)
        simulations.provision_schema(cur)
        live.provision(cur)
        live.provision(cur)
    seed_job(db)
    db.execute("""UPDATE saas_ai_agents SET model='gpt-4.1',mode='review',scopes=%s::jsonb
                  WHERE tenant_id=%s AND id=%s""", (runtime._json([{'provider':'connect','channel_id':CA}]),A,AGENT))
    db.commit()
    return db


def grant():
    return tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':{'task.create':'approval'}})


def task_count(db):
    return db.execute('SELECT count(*) AS n FROM saas_crm_native_tasks')[0]['n']


def test_tool_policy_denies_default_and_keeps_company_and_member_isolation(workspace):
    assert set(tools.settings(PROFILE,AGENT)['grants'].values())=={'denied'}
    with pytest.raises(TenantLinearError,match='ai_tool_agent_unavailable'):
        tools.settings({'tenant_id':B,'telegram_id':22},AGENT)
    with pytest.raises(TenantLinearError,match='ai_tool_invalid_grant'):
        tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':{'task.create':'invalid'}})
    assert grant()['version']==1
    assert grant()['version']==1
    with pytest.raises(TenantLinearError,match='ai_tool_grants_changed'):
        tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':{'task.create':'denied'}})
    assert task_count(workspace)==0


def test_tool_grant_http_requires_origin_and_current_browser_identity(workspace):
    from tenant_ai_agents_api import handler
    app=web.Application()
    endpoint='/agents/{agent_id}/tools'
    origin='https://crm.test'
    app.router.add_patch(endpoint,handler(lambda _:PROFILE,origin,logging.getLogger(__name__),'tools'))

    async def flow():
        async with TestClient(TestServer(app)) as client:
            body={'expected_version':0,'grants':{'task.create':'approval'},
                  'expected_tenant_id':A,'expected_user_id':11}
            path=f'/agents/{AGENT}/tools'
            denied=await client.patch(path,json=body,headers={'Origin':'https://foreign.test'})
            assert denied.status==403
            stale=await client.patch(path,json={**body,'expected_tenant_id':B},headers={'Origin':origin})
            assert stale.status==409
            allowed=await client.patch(path,json=body,headers={'Origin':origin})
            assert allowed.status==200 and (await allowed.json())['result']['version']==1
    asyncio.run(flow())
    assert task_count(workspace)==0


def scenario():
    return {'name':'Review waiting client','condition':'Still waiting for support','enabled':True,
            'steps':[{'kind':'task.create','delay':1,'unit':'minutes','content':'Review the connection'}]}


def schedule(workspace):
    key=str(uuid4())
    simulations.execute(PROFILE,AGENT,{'action':'save','id':key,'expected_version':0,'config':scenario()})
    command={**REQUEST_ROUTE,'action':'start','scenario_id':key,'scenario_version':1}
    saved=live.execute(PROFILE,command)
    assert len(saved['sequences'])==1
    assert live.execute(PROFILE,command)['sequences'][0]['id']==saved['sequences'][0]['id']
    workspace.execute("""UPDATE saas_ai_follow_up_live SET last_step_at=now()-interval '2 minutes'
                  WHERE tenant_id=%s AND id=%s""", (A,saved['sequences'][0]['id']))
    workspace.commit()
    return saved['sequences'][0]['id']


def test_live_task_sequence_waits_for_approval_and_applies_once_without_deal(workspace):
    grant()
    ident=schedule(workspace)
    live.tick()
    state=live.execute(PROFILE,{**REQUEST_ROUTE,'action':'list'})['sequences'][0]
    assert state['operation_state']=='pending'
    assert task_count(workspace)==0
    with pytest.raises(TenantLinearError,match='ai_tool_operation_unavailable'):
        runtime.resolve({'tenant_id':B,'telegram_id':22},state['operation_id'],{'decision':'approve'})
    first=runtime.resolve(PROFILE,state['operation_id'],{'decision':'approve'})
    assert first['state']=='applied'
    assert runtime.resolve(PROFILE,state['operation_id'],{'decision':'approve'})==first
    assert task_count(workspace)==1
    task=workspace.execute('SELECT deal_id,origin,created_by,creation_reason FROM saas_crm_native_tasks')[0]
    assert task=={'deal_id':None,'origin':ROUTE,'created_by':11,'creation_reason':'AI Follow-up'}
    workspace.execute('UPDATE saas_ai_follow_up_live SET check_at=now() WHERE tenant_id=%s AND id=%s',(A,ident))
    workspace.commit()
    live.tick()
    assert live.execute(PROFILE,{**REQUEST_ROUTE,'action':'list'})['sequences'][0]['state']=='complete'


def test_follow_up_stops_when_the_customer_replies_even_after_pending(workspace):
    grant()
    ident=schedule(workspace)
    live.tick()
    pending=live.execute(PROFILE,{**REQUEST_ROUTE,'action':'list'})['sequences'][0]['operation_id']
    workspace.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,body)
     VALUES(%s,%s,41,'reply',%s,'incoming','Please stop')""",(str(uuid4()),A,'connect:'+CA))
    workspace.execute('UPDATE saas_ai_follow_up_live SET check_at=now() WHERE tenant_id=%s AND id=%s',(A,ident))
    workspace.commit()
    with pytest.raises(TenantLinearError,match='ai_follow_up_changed'):
        runtime.resolve(PROFILE,pending,{'decision':'approve'})
    live.tick()
    assert live.execute(PROFILE,{**REQUEST_ROUTE,'action':'list'})['sequences'][0]['reason']=='customer_replied'
    assert runtime.resolve(PROFILE,pending,{'decision':'approve'})['state']=='cancelled'
    assert task_count(workspace)==0


@pytest.mark.parametrize('edited',[False,True])
def test_semantic_rule_uses_saved_arguments_and_rechecks_changed_message(workspace,edited):
    grant()
    trigger=str(uuid4())
    workspace.execute("""INSERT INTO saas_ai_agent_triggers(tenant_id,id,agent_id,trigger_type,name,condition,actions,enabled)
        VALUES(%s,%s,%s,'phrase','Support follow-up',%s::jsonb,'["crm_create_task"]',TRUE)""",
        (A,trigger,AGENT,runtime._json({'native_task_text':'Review support issue',
            'semantic':{'text':'Support is requested','instructions':'','priority':50,'limit':1,
                        'channel':'connect:'+CA,'pipeline':'','stage':'','dialog_state':''}})))
    workspace.commit()
    with workspace.cursor() as cur:
        assert runtime.prepare(cur,A,11,AGENT,{**ROUTE,'channel_id':CB},'m1') is None
        plan=runtime.prepare(cur,A,11,AGENT,ROUTE,'m1')
        assert [row['id'] for row in plan['candidates']]==[trigger]
        assert runtime.propose(cur,A,11,{'id':AGENT,'version':1},plan,{str(uuid4())})==[]
        proposed=runtime.propose(cur,A,11,{'id':AGENT,'version':1},plan,{trigger})
        assert len(proposed)==1 and proposed[0]['text']=='Review support issue'
        assert runtime.propose(cur,A,11,{'id':AGENT,'version':1},plan,{trigger})==[]
    workspace.commit()
    assert task_count(workspace)==0

    if not edited:
        result=runtime.resolve(PROFILE,proposed[0]['id'],{'decision':'approve'})
        assert result['state']=='applied' and task_count(workspace)==1
        assert runtime.resolve(PROFILE,proposed[0]['id'],{'decision':'approve'})==result
        return
    workspace.execute("UPDATE saas_crm_messages SET body='Changed' WHERE tenant_id=%s AND kommo_lead_id=41",(A,))
    workspace.commit()
    with pytest.raises(TenantLinearError,match='ai_tool_context_changed'):
        runtime.resolve(PROFILE,proposed[0]['id'],{'decision':'approve'})
    assert task_count(workspace)==0


def test_model_draft_suggests_one_tool_and_keeps_cached_reply_separate_from_approval(workspace,monkeypatch):
    from unittest.mock import Mock

    from cryptography.fernet import Fernet
    import tenant_tiktok_ai_draft as drafts
    from tenant_dialog_reply_draft import _route_context

    grant()
    trigger=str(uuid4())
    workspace.execute("""INSERT INTO saas_ai_agent_triggers(tenant_id,id,agent_id,trigger_type,name,condition,actions,enabled)
        VALUES(%s,%s,%s,'phrase','Request support',%s::jsonb,'["crm_create_task"]',TRUE)""",
        (A,trigger,AGENT,runtime._json({'native_task_text':'Review support issue',
            'semantic':{'text':'Support is requested','instructions':'','priority':50,'limit':1,
                        'channel':'connect:'+CA,'pipeline':'','stage':'','dialog_state':''}})))
    cipher=Fernet(Fernet.generate_key())
    secret=cipher.encrypt(runtime._json({'tenant_id':A,'provider':'chat_ai','api_key':'synthetic'}).encode())
    workspace.execute("""INSERT INTO saas_tenant_integrations(tenant_id,provider,status,secrets,metadata)
        VALUES(%s,'chat_ai','connected',%s,'{"enabled":true,"consent":true}')""", (A,secret))
    workspace.commit()
    monkeypatch.setattr(drafts,'_connect',lambda:workspace)
    monkeypatch.setattr(drafts,'_fernet',lambda:cipher)
    model=Mock(return_value=(runtime._json({'reply':'**Customer-facing reply:** Tell me what you see\n'
                                                  '**Internal note:** keep this private','matched':[trigger]}),
                             {'input_tokens':20,'output_tokens':10,'total_tokens':30}))
    monkeypatch.setattr('tenant_chat_ai_provider.generate',model)

    def draft():
        return drafts.generate_for_route(PROFILE,'connect',CA,'client',None,
            [{'external_id':'m1','direction':'incoming','body':'Internet is down'}],
            lambda cur:_route_context(cur,PROFILE,('connect',CA,'client',41)),review=True,tool_route=ROUTE)

    value=draft()
    assert value['text']=='Tell me what you see'
    proposal,=value['tool_operations']
    assert proposal['text']=='Review support issue'
    assert 'only the words addressed to the customer' in model.call_args.kwargs['instructions']
    assert draft()==value
    workspace.execute("""UPDATE saas_chat_ai_runs SET result=jsonb_set(result,'{text}',to_jsonb(%s::text))
        WHERE tenant_id=%s AND provider='connect'""",
        ('Tell me what you see\n**Internal note:** legacy replay suffix',A))
    workspace.commit()
    assert draft()==value
    model.assert_called_once()
    assert task_count(workspace)==0
    assert runtime.resolve(PROFILE,proposal['id'],{'decision':'approve'})['state']=='applied'
    assert task_count(workspace)==1


def test_review_draft_consumes_scoped_documents_and_rechecks_grant_before_return(workspace,monkeypatch):
    from cryptography.fernet import Fernet
    import tenant_tiktok_ai_draft as drafts
    from tenant_dialog_reply_draft import _route_context

    tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':{'crm.documents':'automatic'}})
    tasks.create_task(A,None,'Synthetic linked task',11,created_by=11,actor_id=11,
                      idempotency_key=str(uuid4()),origin=ROUTE)
    cipher=Fernet(Fernet.generate_key())
    secret=cipher.encrypt(runtime._json({'tenant_id':A,'provider':'chat_ai','api_key':'synthetic'}).encode())
    workspace.execute("""INSERT INTO saas_tenant_integrations(tenant_id,provider,status,secrets,metadata)
        VALUES(%s,'chat_ai','connected',%s,'{"enabled":true,"consent":true}')""",(A,secret))
    workspace.commit()
    monkeypatch.setattr(drafts,'_connect',lambda:workspace)
    monkeypatch.setattr(drafts,'_fernet',lambda:cipher)

    def revoke_during_generation(*args,**kwargs):
        assert kwargs['extra_context']['related_crm_documents']==[
            {'kind':'task','text':'Synthetic linked task','status':'open'}]
        tools.settings(PROFILE,AGENT,{'expected_version':1,'grants':{'crm.documents':'denied'}})
        return 'Synthetic draft',{'input_tokens':20,'output_tokens':10,'total_tokens':30}

    monkeypatch.setattr('tenant_chat_ai_provider.generate',revoke_during_generation)
    with pytest.raises(TenantLinearError,match='ai_configuration_changed'):
        drafts.generate_for_route(PROFILE,'connect',CA,'client',None,
            [{'external_id':'m1','direction':'incoming','body':'Internet is down'}],
            lambda cur:_route_context(cur,PROFILE,('connect',CA,'client',41)),review=True,tool_route=ROUTE)
    assert workspace.execute("""SELECT state,result FROM saas_ai_tool_operations WHERE tool_id='crm.documents'""")==[
        {'state':'applied','result':{'document_count':1}}]
