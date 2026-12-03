import asyncio
import logging
from uuid import uuid4

from tenant_ai_tool_source import tiktok_evidence
from test_internal_ai_tools import (A,AGENT,PROFILE,ROUTE,runtime,tools,live,grant,workspace,task_count)
from test_tenant_support_inbox import database,db

import pytest
from tenant_linear_policy import TenantLinearError


def seed_trigger(db,actions,**condition):
    trigger=str(uuid4())
    rule={'semantic':{'text':'Support is requested','instructions':'','priority':50,
                     'limit':1,'channel':'','pipeline':'','stage':'','dialog_state':''},
          'native_task_text':'Review the support request',**condition}
    db.execute("""INSERT INTO saas_ai_agent_triggers(tenant_id,id,agent_id,trigger_type,name,condition,actions,enabled)
        VALUES(%s,%s,%s,'phrase','Support request',%s::jsonb,%s::jsonb,TRUE)""",
        (A,trigger,AGENT,runtime._json(rule),runtime._json(actions)))
    return trigger


def proposals(db,route,source,trigger,remote=None):
    with db.cursor() as cur:
        plan=runtime.prepare(cur,A,11,AGENT,route,source,remote)
        assert plan and [row['id'] for row in plan['candidates']]==[trigger]
        answer=runtime.propose(cur,A,11,{'id':AGENT,'version':1},plan,{trigger})
    db.commit()
    return answer


def test_multiple_steps_wait_for_approval_then_automatic_runs_once(workspace):
    grants=tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':{
        'contact.create':'approval','task.create':'automatic','task.set_status':'automatic'}})
    assert grants['grants']['deal.create']=='denied'
    trigger=seed_trigger(workspace,['crm_create_contact','crm_create_task','crm_set_task_status'],
                         crm_contact_name='Synthetic contact',crm_task_status='completed')
    workspace.commit()
    first,=proposals(workspace,ROUTE,'m1',trigger)
    logger=logging.getLogger(__name__)
    assert first['tool_id']=='contact.create'
    assert not runtime._automatic_due()
    assert task_count(workspace)==0
    assert runtime.resolve(PROFILE,first['id'],{'decision':'approve'})['state']=='applied'
    automatic,=runtime._automatic_due()
    assert automatic['prior_state']=='applied'
    with pytest.raises(TenantLinearError,match='ai_tool_context_changed'):
        runtime.resolve(PROFILE,automatic['id'],{'decision':'approve'})
    for _ in range(3):
        asyncio.run(runtime.run_automatic_tick(logger))
    assert task_count(workspace)==1
    assert workspace.execute('SELECT status FROM saas_crm_native_tasks')[0]['status']=='completed'
    assert workspace.execute('SELECT count(*) AS n FROM saas_crm_native_contacts')[0]['n']==1
    assert [row['state'] for row in tools.settings(PROFILE,AGENT)['operations']]==['applied']*3


def test_follow_up_uses_typed_steps_and_the_same_operation_receipts(workspace):
    from tenant_ai_follow_up_store import execute as save_scenario
    tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':{
        'task.create':'approval','task.set_status':'automatic'}})
    scenario=str(uuid4())
    config={'name':'Internal reminder','condition':'Still waiting','enabled':True,'steps':[
        {'kind':'task.create','delay':1,'unit':'minutes','content':'Review the support request'},
        {'kind':'task.set_status','delay':1,'unit':'minutes','content':'','parameters':{'status':'completed'}}
    ]}
    save_scenario(PROFILE,AGENT,{'action':'save','id':scenario,'expected_version':0,'config':config})
    route={key:value for key,value in ROUTE.items() if key!='kind'}
    live.execute(PROFILE,{**route,'action':'start','scenario_id':scenario,'scenario_version':1})
    workspace.execute("UPDATE saas_ai_follow_up_live SET last_step_at=now()-interval '2 minutes'")
    workspace.commit()
    live.tick()
    operation=live.execute(PROFILE,{**route,'action':'list'})['sequences'][0]['operation_id']
    assert runtime.resolve(PROFILE,operation,{'decision':'approve'})['state']=='applied'
    workspace.execute("UPDATE saas_ai_follow_up_live SET check_at=now()")
    workspace.commit()
    live.tick()
    workspace.execute("UPDATE saas_ai_follow_up_live SET last_step_at=now()-interval '2 minutes'")
    workspace.commit()
    live.tick()
    asyncio.run(runtime.run_automatic_tick(logging.getLogger(__name__)))
    assert task_count(workspace)==1
    assert workspace.execute('SELECT status FROM saas_crm_native_tasks')[0]['status']=='completed'


def test_creates_native_company_deal_case_and_comment_with_one_receipt_each(workspace):
    from tenant_dialog_internal_comments import provision_schema
    with workspace.cursor() as cur:
        provision_schema(cur)
    workspace.execute("""INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,settings)
        VALUES(%s,'native:sales','{"provider":"beintaskbot"}')""",(A,))
    workspace.execute("""INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id)
        VALUES(%s,'native:sales','open')""",(A,))
    tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':dict.fromkeys(
        ('company.create','deal.create','case.create','dialog.comment'),'approval')})
    trigger=seed_trigger(workspace,['crm_create_company','crm_create_deal','crm_create_case','crm_comment'],
        native_company_name='Synthetic company',native_deal_title='Synthetic deal',
        native_pipeline_id='native:sales',native_stage_id='open',crm_case_title='Synthetic case',
        crm_case_description='The test client needs support',crm_case_steps='Review the test case',
        crm_comment_text='Internal operation only')
    workspace.commit()
    operations=proposals(workspace,ROUTE,'m1',trigger)
    assert len(operations)==4
    with pytest.raises(TenantLinearError,match='ai_tool_previous_step_required'):
        runtime.resolve(PROFILE,operations[1]['id'],{'decision':'approve'})
    for operation in operations:
        first=runtime.resolve(PROFILE,operation['id'],{'decision':'approve'})
        assert first['state']=='applied'
        assert runtime.resolve(PROFILE,operation['id'],{'decision':'approve'})==first
    for table in ('saas_crm_native_companies','saas_crm_native_deals','saas_support_tickets','saas_dialog_internal_comments'):
        assert workspace.execute(f'SELECT count(*) AS n FROM {table} WHERE tenant_id=%s',(A,))[0]['n']==1
    assert task_count(workspace)==0


def test_deal_move_and_case_assignment_use_only_previous_confirmed_documents(workspace):
    workspace.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
        VALUES(%s,33,'admin','Test assignee','["support"]'::jsonb)""",(A,))
    workspace.execute("""INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,settings)
        VALUES(%s,'native:sales','{"provider":"beintaskbot"}')""",(A,))
    workspace.execute("""INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id)
        VALUES(%s,'native:sales','open'),(%s,'native:sales','qualified')""",(A,A))
    workspace.commit()
    tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':dict.fromkeys(
        ('deal.create','deal.move','case.create','case.assign'),'approval')})
    with workspace.cursor() as cur:
        for action in ('crm_move_deal','crm_assign_case'):
            with pytest.raises(TenantLinearError,match='ai_tool_previous_document_required'):
                tools.require_trigger_grants(cur,A,AGENT,[action])
    trigger=seed_trigger(workspace,['crm_create_deal','crm_move_deal','crm_create_case','crm_assign_case'],
        native_deal_title='Synthetic deal',native_pipeline_id='native:sales',native_stage_id='open',
        crm_deal_stage_id='qualified',crm_case_title='Synthetic case',crm_case_description='Support requested',
        crm_case_steps='Investigate',native_responsible_id=33)
    workspace.commit()
    create,move,open_case,assign=proposals(workspace,ROUTE,'m1',trigger)
    approve={'decision':'approve'}
    with pytest.raises(TenantLinearError,match='ai_tool_previous_step_required'):
        runtime.resolve(PROFILE,move['id'],approve)
    deal=runtime.resolve(PROFILE,create['id'],approve)['result']['deal_id']
    assert runtime.resolve(PROFILE,move['id'],approve)['result']=={'deal_id':deal}
    assert workspace.execute('SELECT stage_id FROM saas_crm_native_deals WHERE id=%s',(deal,))==[{'stage_id':'qualified'}]
    case=runtime.resolve(PROFILE,open_case['id'],approve)['result']['case_id']
    status=workspace.execute('SELECT status FROM saas_support_tickets WHERE id=%s',(case,))[0]['status']
    assigned=runtime.resolve(PROFILE,assign['id'],approve)
    assert assigned['result']=={'case_id':case}
    assert runtime.resolve(PROFILE,assign['id'],approve)==assigned
    assert workspace.execute('SELECT status,assigned_to FROM saas_support_tickets WHERE id=%s',(case,))==[
        {'status':status,'assigned_to':33}]


def test_follow_up_uses_its_own_confirmed_deal_stage_as_the_baseline(workspace):
    from tenant_ai_follow_up_store import execute as save_scenario

    workspace.execute("""INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,settings)
        VALUES(%s,'native:sales','{"provider":"beintaskbot"}')""",(A,))
    workspace.execute("""INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id)
        VALUES(%s,'native:sales','open'),(%s,'native:sales','qualified')""",(A,A))
    workspace.commit()
    tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':dict.fromkeys(
        ('deal.create','deal.move'),'approval')})
    config={'name':'Sales follow-up','condition':'Client is waiting','enabled':True,'steps':[
        {'kind':'deal.create','delay':1,'unit':'minutes','content':'',
         'parameters':{'title':'Synthetic deal','pipeline_id':'native:sales','stage_id':'open'}},
        {'kind':'deal.move','delay':1,'unit':'minutes','content':'','parameters':{'stage_id':'qualified'}},
    ]}
    scenario=str(uuid4())
    save_scenario(PROFILE,AGENT,{'action':'save','id':scenario,'expected_version':0,'config':config})
    route={key:value for key,value in ROUTE.items() if key!='kind'}
    live.execute(PROFILE,{**route,'action':'start','scenario_id':scenario,'scenario_version':1})
    for tool in ('deal.create','deal.move'):
        workspace.execute("UPDATE saas_ai_follow_up_live SET check_at=now(),last_step_at=now()-interval '2 minutes'")
        workspace.commit()
        live.tick()
        state=live.execute(PROFILE,{**route,'action':'list'})['sequences'][0]
        assert state['tool_id']==tool and state['operation_state']=='pending'
        assert runtime.resolve(PROFILE,state['operation_id'],{'decision':'approve'})['state']=='applied'
        workspace.execute("UPDATE saas_ai_follow_up_live SET check_at=now()")
        workspace.commit()
        live.tick()
    assert live.execute(PROFILE,{**route,'action':'list'})['sequences'][0]['state']=='complete'
    assert workspace.execute('SELECT stage_id FROM saas_crm_native_deals')==[{'stage_id':'qualified'}]


def test_an_existing_open_task_on_the_same_route_is_not_duplicated(workspace):
    from tenant_crm_native_tasks import create_task
    grant()
    create_task(A,None,'Review the support request',11,created_by=11,actor_id=11,
                idempotency_key=str(uuid4()),origin=ROUTE)
    trigger=seed_trigger(workspace,['crm_create_task'])
    workspace.commit()
    op,=proposals(workspace,ROUTE,'m1',trigger)
    with pytest.raises(TenantLinearError,match='ai_tool_existing_task'):
        runtime.resolve(PROFILE,op['id'],{'decision':'approve'})
    assert task_count(workspace)==1


def test_duplicates_are_rejected_and_recorded_without_disclosing_documents(workspace):
    workspace.execute("""INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,settings)
        VALUES(%s,'native:sales','{"provider":"beintaskbot"}')""",(A,))
    workspace.execute("""INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id)
        VALUES(%s,'native:sales','open')""",(A,))
    workspace.commit()
    tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':dict.fromkeys(
        ('case.create','deal.create'),'approval')})
    fields={'native_deal_title':'Test sale','native_pipeline_id':'native:sales','native_stage_id':'open',
            'crm_case_title':'Connection down','crm_case_description':'Test customer reported no network',
            'crm_case_steps':'Check the connection'}
    for action,table,error in (
        ('crm_create_deal','saas_crm_native_deals','ai_tool_existing_deal'),
        ('crm_create_case','saas_support_tickets','ai_tool_existing_case'),
    ):
        trigger=seed_trigger(workspace,[action],**fields)
        workspace.commit()
        first,=proposals(workspace,ROUTE,'m1',trigger)
        assert runtime.resolve(PROFILE,first['id'],{'decision':'approve'})['state']=='applied'
        repeat=seed_trigger(workspace,[action],**fields)
        workspace.commit()
        operation,=proposals(workspace,ROUTE,'m1',repeat)
        with pytest.raises(TenantLinearError,match=error):
            runtime.resolve(PROFILE,operation['id'],{'decision':'approve'})
        receipt=workspace.execute("SELECT state,result FROM saas_ai_tool_operations WHERE id=%s",(operation['id'],))[0]
        assert receipt=={'state':'cancelled','result':{'reason':error}}
        assert workspace.execute(f'SELECT count(*) AS n FROM {table} WHERE tenant_id=%s',(A,))==[{'n':1}]
        workspace.execute('UPDATE saas_ai_agent_triggers SET enabled=FALSE WHERE id=%s',(repeat,))
        workspace.commit()
    distinct=seed_trigger(workspace,['crm_create_case'],**{**fields,'crm_case_description':'A separate incident'})
    workspace.commit()
    operation,=proposals(workspace,ROUTE,'m1',distinct)
    assert runtime.resolve(PROFILE,operation['id'],{'decision':'approve'})['state']=='applied'
    assert workspace.execute('SELECT count(*) AS n FROM saas_support_tickets WHERE tenant_id=%s',(A,))==[{'n':2}]


def test_direct_document_read_obeys_grants_and_journals_only_count(workspace,monkeypatch):
    from tenant_ai_related_documents import read
    from tenant_crm_native_tasks import create_task

    create_task(A,None,'Internal task title',11,created_by=11,actor_id=11,
                idempotency_key=str(uuid4()),origin=ROUTE)
    create_task(A,None,'Unlinked task',11,created_by=11,actor_id=11,idempotency_key=str(uuid4()))
    with workspace.cursor() as cur:
        assert runtime.automatic_documents(cur,A,11,AGENT,ROUTE,'m1',None) is None
    tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':{'crm.documents':'approval'}})
    trigger=seed_trigger(workspace,['crm_read_documents'])
    workspace.commit()
    with workspace.cursor() as cur:
        assert runtime.automatic_documents(cur,A,11,AGENT,ROUTE,'m1',None) is None
    op,=proposals(workspace,ROUTE,'m1',trigger)
    response=runtime.resolve(PROFILE,op['id'],{'decision':'approve'})
    assert response['result']=={'documents':[{'kind':'task','text':'Internal task title','status':'open'}]}
    assert workspace.execute("SELECT result FROM saas_ai_tool_operations WHERE id=%s",(op['id'],))==[
        {'result':{'document_count':1}}]
    tools.settings(PROFILE,AGENT,{'expected_version':1,'grants':{'crm.documents':'automatic'}})
    request=str(uuid4())
    with workspace.cursor() as cur:
        assert runtime.automatic_documents(cur,A,11,AGENT,ROUTE,'m1',None)==response['result']['documents']
        for _ in range(2):
            runtime.audit_documents(cur,A,11,AGENT,ROUTE,request,1)
    workspace.commit()
    assert workspace.execute("SELECT count(*) AS n FROM saas_ai_tool_operations WHERE tool_id='crm.documents'")==[{'n':2}]

    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
    workspace.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,permissions)
         VALUES(%s,33,'operator','["dialogs"]'::jsonb)""",(A,))
    workspace.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
        VALUES(%s,'members','{"33":{"access_scopes":{"dialogs":{"view":"all"},"tasks":{"view":"none"}}}}'::jsonb)
        ON CONFLICT(tenant_id,policy_key) DO UPDATE SET value=saas_tenant_workflow_policies.value||EXCLUDED.value""",(A,))
    workspace.commit()
    with workspace.cursor() as cur:
        assert read(cur,A,33,ROUTE,None)==[]


def test_due_automatic_follow_up_waits_if_working_hours_end_before_execution(workspace,monkeypatch):
    from datetime import timedelta
    from test_internal_ai_tools import schedule

    tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':{'task.create':'automatic'}})
    schedule(workspace)
    live.tick()
    monkeypatch.setattr('tenant_ai_follow_up_policy.next_open',lambda schedule,now:now+timedelta(hours=10))
    asyncio.run(runtime.run_automatic_tick(logging.getLogger(__name__)))
    result=workspace.execute("""SELECT state,check_at>now() AS deferred FROM saas_ai_tool_operations
        WHERE tenant_id=%s""",(A,))[0]
    assert result=={'state':'pending','deferred':True}
    assert task_count(workspace)==0


def test_internal_expert_does_not_inherit_primary_write_grants(workspace):
    grant()
    expert=str(uuid4())
    workspace.execute("""INSERT INTO saas_ai_agents(tenant_id,id,name,created_by,role,mode,enabled)
        VALUES(%s,%s,'Internal expert',11,'expert','manual',TRUE)""",(A,expert))
    workspace.commit()
    assert tools.settings(PROFILE,AGENT)['grants']['task.create']=='approval'
    assert not tools.settings(PROFILE,expert)['available']
    with pytest.raises(TenantLinearError,match='ai_tool_primary_required'):
        tools.settings(PROFILE,expert,{'expected_version':0,'grants':{'task.create':'automatic'}})


def configure(workspace,provider,source):
    workspace.execute("""UPDATE saas_ai_agents SET scopes=%s::jsonb WHERE tenant_id=%s AND id=%s""",
        (runtime._json([{'provider':provider,'channel_id':source}]),A,AGENT))
    workspace.commit()


def test_widget_task_keeps_exact_origin_and_checks_assignment(workspace,monkeypatch):
    from tenant_beinsystems_operator_schema import migrate_widget_queue
    from test_operator_widget import CREDENTIALS
    from tenant_native_task_context import visible_context

    monkeypatch.setenv('BEINSYSTEMS_OPERATOR_TENANT_ID',A)
    monkeypatch.setenv('BEINSYSTEMS_WIDGET_QUEUE_ENABLED','true')
    source=CREDENTIALS['connection_instance_id']
    with workspace.cursor() as cur:
        migrate_widget_queue(cur)
    workspace.execute("""INSERT INTO saas_dialog_rollout(tenant_id,mode,activated_at,admission_enabled,generation)
        VALUES(%s,'active',now(),true,1)""",(A,))
    workspace.execute("""INSERT INTO saas_tenant_integrations(tenant_id,provider,status,metadata)
        VALUES(%s,'beinsystems_operator','connected',%s::jsonb)""",
        (A,runtime._json({key:value for key,value in CREDENTIALS.items() if key!='token'})))
    workspace.execute("""INSERT INTO saas_widget_sources(tenant_id,instance,generation,refreshed_at)
        VALUES(%s,%s,'one',now())""",(A,source))
    workspace.execute("""INSERT INTO saas_widget_dialogs(tenant_id,instance,chat_id,identity,revision,title,
        upstream_at,visible,writable,latest_in,state,operator_id,upstream_status)
        VALUES(%s,%s,15,'site-client','site-rev','Test','',true,true,1,'accepted',11,'open')""",(A,source))
    workspace.execute("""INSERT INTO saas_widget_messages(tenant_id,instance,chat_id,identity,mid,sender,author,body,attachment,at,fresh)
        VALUES(%s,%s,15,'site-client',1,'client','Test','Need help',false,now(),true)""",(A,source))
    configure(workspace,'operator_widget',source)
    grant()
    trigger=seed_trigger(workspace,['crm_create_task'])
    workspace.commit()
    route={'kind':'dialog','provider':'operator_widget','channel_id':source,'conversation_id':'site-client','lead_id':15}
    op,=proposals(workspace,route,'1',trigger)
    assert runtime.resolve(PROFILE,op['id'],{'decision':'approve'})['state']=='applied'
    native=workspace.execute("SELECT *,id::text FROM saas_crm_native_tasks")[0]
    assert native['deal_id'] is None and native['origin']==route
    with workspace.cursor() as cur:
        visible_context(cur,PROFILE,native)
        from tenant_ai_related_documents import read
        assert read(cur,A,11,route,None)==[{'kind':'task','text':'Review the support request','status':'open'}]
    assert native['ordinary_dialog_read']
    workspace.commit()


def test_tiktok_task_uses_current_account_thread_and_work_proof(workspace,monkeypatch):
    from tenant_external_dialog_schema import migrate
    source=str(uuid4())
    for key,value in {'TIKTOK_PILOT_ENABLED':'1','TIKTOK_PILOT_TENANT_ID':A,'TIKTOK_PILOT_ACCOUNT_ID':source}.items():
        monkeypatch.setenv(key,value)
    with workspace.cursor() as cur:
        migrate(cur)
    configure(workspace,'tiktok',source)
    grant()
    trigger=seed_trigger(workspace,['crm_create_task'])
    workspace.commit()
    route={'kind':'dialog','provider':'tiktok','channel_id':source,'conversation_id':'test.thread'}
    work={'state':'accepted','operator':11,'revision':4}
    history={'work':work,'messages':[{'message':'tiktok-m1','body':'Resolve the issue','outgoing':False}]}
    proof={**route,'lead_id':0,'peer_id':'test-peer','source_revision':'reconnect-fence','confirmed_phone':''}
    evidence=tiktok_evidence(PROFILE,route,history,proof)
    op,=proposals(workspace,route,'tiktok-m1',trigger,evidence)
    with pytest.raises(TenantLinearError,match='ai_tool_context_changed'):
        runtime.resolve(PROFILE,op['id'],{'decision':'approve'},evidence={**evidence,'revision':'changed'})
    seen=[]
    async def attest(profile,route):
        assert profile['role']=='owner' and route['channel_id']==source
        seen.append(route['conversation_id'])
        return evidence
    monkeypatch.setattr('tenant_ai_tool_source.read_remote_source',attest)
    assert asyncio.run(runtime.resolve_request(PROFILE,op['id'],{'decision':'approve'}))['state']=='applied'
    assert asyncio.run(runtime.resolve_request(PROFILE,op['id'],{'decision':'approve'}))['state']=='applied'
    assert seen==['test.thread'] and task_count(workspace)==1
    assert workspace.execute("SELECT provider,thread_id FROM saas_external_dialog_routes WHERE tenant_id=%s",(A,))==[
        {'provider':'tiktok','thread_id':'test.thread'}]
    assert workspace.execute("SELECT origin,deal_id FROM saas_crm_native_tasks")[0]=={'origin':route,'deal_id':None}
    from tenant_ai_related_documents import read
    with workspace.cursor() as cur:
        assert read(cur,A,11,route,evidence)==[{'kind':'task','text':'Review the support request','status':'open'}]
        altered={**evidence,'proof':{**proof,'source_revision':'new-generation'}}
        assert read(cur,A,11,route,altered)==[]
