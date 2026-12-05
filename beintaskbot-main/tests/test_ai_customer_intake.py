"""Run the shared draft and real CRM writers without an outbound customer channel."""
import asyncio
import os
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet

import tenant_tiktok_ai_draft as drafts
from tenant_ai_semantic_triggers import validate
from tenant_ai_tool_source import tiktok_evidence
from tenant_dialog_reply_draft import _route_context
from tenant_linear_policy import TenantLinearError
from test_ai_crm_tools_sources import configure, seed_trigger
from test_connect_channel_multiprocess import database as native_database
from test_internal_ai_tools import A, AGENT, PROFILE, ROUTE, runtime, tools, workspace
from test_tenant_support_inbox import database as pglite_database, db


@pytest.fixture(scope='module')
def database(request):
    backend='native_database' if os.environ.get('BEINTASKBOT_TEST_POSTGRES_DSN') else 'pglite_database'
    return request.getfixturevalue(backend)


@pytest.fixture(params=['connect','tiktok','operator_widget'])
def channel(request,workspace,monkeypatch):
    from tenant_ai_agents_store import save_knowledge
    from tenant_external_dialog_schema import support_origin
    with workspace.cursor() as cur:
        support_origin(cur)
    provider=request.param
    route=dict(ROUTE,provider=provider)
    if provider=='tiktok':
        route={'kind':'dialog','provider':provider,'channel_id':str(uuid4()),'conversation_id':'synthetic.intake'}
        for key,value in {'TIKTOK_PILOT_ENABLED':'1','TIKTOK_PILOT_TENANT_ID':A,
                          'TIKTOK_PILOT_ACCOUNT_ID':route['channel_id']}.items():
            monkeypatch.setenv(key,value)
    elif provider=='operator_widget':
        from tenant_beinsystems_operator_schema import migrate_widget_queue
        from test_operator_widget import CREDENTIALS
        with workspace.cursor() as cur:
            migrate_widget_queue(cur)
        monkeypatch.setenv('BEINSYSTEMS_OPERATOR_TENANT_ID',A)
        monkeypatch.setenv('BEINSYSTEMS_WIDGET_QUEUE_ENABLED','true')
        route.update(channel_id=CREDENTIALS['connection_instance_id'],conversation_id='intake-widget',lead_id=15)
        workspace.execute("""INSERT INTO saas_dialog_rollout(tenant_id,mode,activated_at,admission_enabled,generation)
            VALUES(%s,'active',now(),true,1)""",(A,))
        workspace.execute("""INSERT INTO saas_tenant_integrations(tenant_id,provider,status,metadata)
            VALUES(%s,'beinsystems_operator','connected',%s::jsonb)""",
            (A,runtime._json({key:value for key,value in CREDENTIALS.items() if key!='token'})))
        workspace.execute("""INSERT INTO saas_widget_sources(tenant_id,instance,generation,refreshed_at)
            VALUES(%s,%s,'one',now())""",(A,route['channel_id']))
        workspace.execute("""INSERT INTO saas_widget_dialogs(tenant_id,instance,chat_id,identity,revision,title,
            upstream_at,visible,writable,latest_in,state,operator_id,upstream_status)
            VALUES(%s,%s,15,'intake-widget','sample','Test','',true,true,1,'accepted',11,'open')""",
            (A,route['channel_id']))
    configure(workspace,provider,route['channel_id'])
    cipher=Fernet(Fernet.generate_key())
    credential=cipher.encrypt(runtime._json({'tenant_id':A,'provider':'chat_ai','api_key':'synthetic'}).encode())
    workspace.execute("""INSERT INTO saas_tenant_integrations(tenant_id,provider,status,secrets,metadata)
        VALUES(%s,'chat_ai','connected',%s,'{"enabled":true,"consent":true}')""",(A,credential))
    save_knowledge(PROFILE,{'title':'Approved guide','kind':'text','active':True,'agent_id':AGENT,
                            'content':'The inventory plan includes warehouse stock transfers.'},connection=workspace)
    monkeypatch.setattr(drafts,'_connect',lambda:workspace)
    monkeypatch.setattr(drafts,'_fernet',lambda:cipher)
    current={'turn':1,'messages':[],'evidence':None}

    def context(cur):
        if provider=='tiktok':
            return drafts._context(cur,PROFILE,route['channel_id'])
        return _route_context(cur,PROFILE,(provider,route['channel_id'],route['conversation_id'],route['lead_id']),
                              local_crm=provider=='operator_widget')

    def incoming(body):
        turn=current['turn']+1
        current['turn']=turn
        ident=str(turn) if provider=='operator_widget' else f'test-intake-{turn}'
        current['messages'].append({'external_id':ident,'body':body,'direction':'incoming'})
        if provider=='connect':
            workspace.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,body,happened_at)
                VALUES(%s,%s,41,%s,%s,'incoming',%s,now()+%s*interval '1 second')""",
                (str(uuid4()),A,ident,'connect:'+route['channel_id'],body,turn))
        elif provider=='operator_widget':
            workspace.execute("""INSERT INTO saas_widget_messages(tenant_id,instance,chat_id,identity,mid,sender,author,body,attachment,at,fresh)
                VALUES(%s,%s,15,'intake-widget',%s,'client','Synthetic customer',%s,false,now(),true)""",
                (A,route['channel_id'],turn,body))
            workspace.execute("""UPDATE saas_widget_dialogs SET latest_in=%s
                WHERE tenant_id=%s AND instance=%s""",(turn,A,route['channel_id']))
        else:
            proof={**route,'lead_id':0,'peer_id':'synthetic-peer','source_revision':'initial',
                   'confirmed_phone':''}
            current['evidence']=tiktok_evidence(PROFILE,route,
                {'work':{'state':'accepted','operator':11,'revision':4},'messages':current['messages']},proof)
        workspace.commit()

    def draft(intent,rule=None,*,need='',case=None):
        def model(*args,**kwargs):
            knowledge=kwargs['extra_context']['approved_knowledge']
            if intent=='product_question':
                assert [source['title'] for source in knowledge]==['Approved guide']
            assert 'intake_facts' in kwargs['extra_context']
            return runtime._json({'reply':'Synthetic reply for review','matched':[rule] if rule else [],
                'intake':{'intent':intent,'reason':'Evidence in the last message','need':need,
                          'product':'Inventory','related_case':case}}), {'input_tokens':20,'output_tokens':10,'total_tokens':30}
        monkeypatch.setattr('tenant_chat_ai_provider.generate',model)
        return drafts.generate_for_route(PROFILE,provider,route['channel_id'],route['conversation_id'],None,
            current['messages'],context,review=True,tool_route=route,tool_evidence=current['evidence'])

    def approve(operation):
        return runtime.resolve(PROFILE,operation['id'],{'decision':'approve'},evidence=current['evidence'])

    workspace.commit()
    return route,current,incoming,draft,approve


def trigger(workspace,intent,actions,**parameters):
    semantic=validate({'text':f'Configured condition for {intent}','intake':intent,'limit':0})
    return seed_trigger(workspace,actions,semantic=semantic,**parameters)


def test_intake_on_each_source_is_reviewed_idempotent_and_reuses_a_case(channel,workspace):
    route,current,incoming,draft,approve=channel
    workspace.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
        VALUES(%s,33,'manager','Synthetic employee','["support","tasks:view","tasks:update","dialogs"]')""",(A,))
    tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':{
        'task.create':'automatic','case.create':'approval','case.assign':'approval','crm.documents':'automatic'}})
    sales=trigger(workspace,'manager_request',['crm_create_task'],native_responsible_id=33,crm_task_due_hours=4)
    consult=trigger(workspace,'product_question',[])
    support=trigger(workspace,'technical_issue',['crm_create_case','crm_assign_case'],crm_case_title='Inventory support',
                    crm_case_steps='Investigate the reported issue',native_responsible_id=33)

    incoming('Salam!')
    result=draft('manager_request',sales,need='A false match')
    assert result['intake']['intent']=='greeting' and not result['tool_operations']
    incoming('Can the system manage stock transfers?')
    assert not draft('product_question',consult)['tool_operations']
    assert not workspace.execute('SELECT id FROM saas_crm_native_deals')

    incoming('Could a manager please call me?')
    result=draft('manager_request',sales,need='Discuss inventory')
    assert result['intake']['outcome']=='callback_phone_required' and not result['tool_operations']
    incoming('My phone is +994700000001')
    task,=draft('manager_request',sales,need='Discuss inventory')['tool_operations']
    assert not workspace.execute('SELECT id FROM saas_crm_native_tasks')
    assert approve(task)==approve(task)
    saved,=workspace.execute('SELECT origin,deal_id,responsible_id,text,due_at FROM saas_crm_native_tasks')
    assert saved['origin']==route and saved['deal_id'] is None and saved['responsible_id']==33
    assert 'Discuss inventory' in saved['text']
    assert 3.9 < (datetime.fromisoformat(str(saved['due_at'])).astimezone(timezone.utc)
                  -datetime.now(timezone.utc)).total_seconds()/3600 < 4.1

    incoming('The inventory export fails after I pick a warehouse.')
    create,assign=draft('technical_issue',support,need='Inventory export fails after choosing a warehouse')['tool_operations']
    receipt=approve(create)
    assert receipt==approve(create)
    ticket=receipt['result']['case_id']
    assert approve(assign)['state']=='applied'
    assert workspace.execute('SELECT assigned_to FROM saas_support_tickets WHERE id=%s',(ticket,))==[{'assigned_to':33}]
    incoming('The same warehouse export is still failing.')
    repeated=draft('technical_issue',support,need='Same export failure',case=1)
    assert repeated['intake']['case_id']==ticket and not repeated['tool_operations']
    incoming('The receipt printer is now disconnected.')
    create,assign=draft('technical_issue',support,need='Receipt printer is disconnected')['tool_operations']
    assert approve(create)['result']['case_id']!=ticket
    assert approve(assign)['state']=='applied'
    assert len(workspace.execute('SELECT id FROM saas_support_tickets'))==2
    assert any(row['intake'] and row['intake']['outcome']=='existing_case'
               for row in tools.settings(PROFILE,AGENT)['operations'])


def test_follow_up_stops_after_customer_reply_on_each_source(channel,workspace):
    from tenant_ai_follow_up_store import execute as save
    from tenant_ai_follow_up_live import execute,_due_row
    route,current,incoming,_,_=channel
    tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':{'task.create':'approval'}})
    scenario=str(uuid4())
    save(PROFILE,AGENT,{'action':'save','id':scenario,'expected_version':0,'config':{
        'name':'Review later','condition':'Still waiting','enabled':True,
        'steps':[{'kind':'task.create','delay':1,'unit':'minutes','content':'Review customer request'}]}})
    incoming('Please review my request')
    request={key:value for key,value in route.items() if key!='kind'}
    request.setdefault('lead_id',0)
    sequence,=execute(PROFILE,{**request,'action':'start','scenario_id':scenario,'scenario_version':1},
                      evidence=current['evidence'])['sequences']
    incoming('I solved the issue, thanks')
    workspace.execute("UPDATE saas_ai_follow_up_live SET check_at=now()")
    _due_row(workspace,(A,AGENT,sequence['id'],route),evidence=current['evidence'])
    assert workspace.execute('SELECT state FROM saas_ai_follow_up_live')==[{'state':'stopped'}]
    assert not workspace.execute('SELECT id FROM saas_crm_native_tasks')


def test_revoking_callback_tool_blocks_pending_proposal(channel,workspace):
    _,_,incoming,draft,approve=channel
    tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':{'task.create':'approval'}})
    rule=trigger(workspace,'manager_request',['crm_create_task'],native_responsible_id=11,crm_task_due_hours=4)
    incoming('Please ask the manager to call me about stock transfers.')
    incoming('My phone is +994700000001')
    proposal,=draft('manager_request',rule,need='Discuss stock transfers')['tool_operations']
    tools.settings(PROFILE,AGENT,{'expected_version':1,'grants':{'task.create':'denied'}})
    with pytest.raises(TenantLinearError,match='ai_tool_permission_required'):
        approve(proposal)
    assert not workspace.execute('SELECT id FROM saas_crm_native_tasks')


def test_transfer_rechecks_availability_and_replays_once(channel,workspace,monkeypatch):
    from aiohttp import web
    from aiohttp.test_utils import TestServer
    from tenant_dialog_lifecycle import _mutate_once,migrate
    from tenant_dialog_presence import migrate as legacy_presence_schema, provision_status_schema
    from tenant_tiktok_source import policy_key

    route,current,incoming,draft,approve=channel
    provider=route['provider']
    # Test the expanded schema on PostgreSQL and the supported legacy status
    # path on the PGlite harness, whose cursor accepts only plain SQL strings.
    native=hasattr(workspace,'dsn')
    monkeypatch.setenv('TENANT_DIALOG_EMPLOYEE_STATUS_ENABLED','true' if native else 'false')
    monkeypatch.setenv('BEINSYSTEMS_OPERATOR_TENANT_ID',A)
    monkeypatch.setattr('tenant_platform._connect',lambda:workspace)
    workspace.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
        VALUES(%s,33,'manager','Synthetic employee','["support","tasks","dialogs","operator_api"]')""",(A,))
    with workspace.cursor() as cur:
        if provider=='connect':
            migrate(cur)
            from tenant_dialog_rollout import transition
            transition(cur,A,mode='active',admission_enabled=True,expected_generation=0)
        (provision_status_schema if native else legacy_presence_schema)(cur)
    if provider=='connect':
        _mutate_once(PROFILE,{**route,'action':'accept','request_id':str(uuid4()),'expected_revision':0})
    elif provider=='tiktok':
        workspace.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
          VALUES(%s,%s,'{"employee_ids":[33]}')""",(A,policy_key(route['channel_id'])))
    tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':{'dialog.transfer':'approval'}})
    rule=trigger(workspace,'employee_request',['crm_transfer_dialog'],native_responsible_id=33)
    workspace.execute("""INSERT INTO saas_dialog_employee_presence(tenant_id,employee_id,status,updated_by)
                         VALUES(%s,33,'away',33)""",(A,))
    incoming('Please transfer me to a member of the team.')
    offline,=draft('employee_request',rule)['tool_operations']

    async def attest(profile,context):
        assert context['channel_id']==route['channel_id']
        return current['evidence']

    monkeypatch.setattr('tenant_ai_tool_source.read_remote_source',attest)
    def resolve(operation):
        if provider!='tiktok':
            return approve(operation)
        return asyncio.run(runtime.resolve_request(PROFILE,operation['id'],{'decision':'approve'}))

    with pytest.raises(TenantLinearError) as rejected:
        resolve(offline)
    assert rejected.value.status==403
    workspace.execute("UPDATE saas_dialog_employee_presence SET status='online' WHERE tenant_id=%s AND employee_id=33",(A,))
    incoming('I still need a member of the team, please.')
    operation,=draft('employee_request',rule)['tool_operations']
    if provider=='tiktok':
        async def simulated_gateway():
            calls=[]
            async def transfer(request):
                assert request.query=={'work':'1'}
                assert request.headers['X-TikTok-Operator']=='11'
                calls.append(await request.json())
                if len(calls)==2:
                    return web.Response(status=502)
                return web.json_response({'state':'accepted','operator':'33','revision':5})
            app=web.Application()
            app.router.add_post('/v1/dialogs',transfer)
            async with TestServer(app) as server:
                monkeypatch.setenv('TIKTOK_GATEWAY_URL',str(server.make_url('/')))
                monkeypatch.setenv('TIKTOK_GATEWAY_TOKEN','synthetic-token-for-local-http-only')
                first=await runtime.resolve_request(PROFILE,operation['id'],{'decision':'approve'})
                second=await runtime.resolve_request(PROFILE,operation['id'],{'decision':'approve'})
                incoming('One more transfer request.')
                unresolved,=draft('employee_request',rule)['tool_operations']
                unknown=await runtime.resolve_request(PROFILE,unresolved['id'],{'decision':'approve'})
                assert unknown==await runtime.resolve_request(PROFILE,unresolved['id'],{'decision':'approve'})
                assert unknown=={'state':'cancelled','result':{'reason':'ai_tool_transfer_unconfirmed'}}
            assert first==second=={'state':'applied','result':{'responsible_id':33}}
            assert calls==[{'thread':route['conversation_id'],'action':'transfer','revision':4,'target':'33'}]*2
        asyncio.run(simulated_gateway())
    else:
        assert resolve(operation)==resolve(operation)=={'state':'applied','result':{'responsible_id':33}}
        table='saas_dialog_workflows' if provider=='connect' else 'saas_widget_dialogs'
        assert workspace.execute(f'SELECT operator_id FROM {table} WHERE tenant_id=%s',(A,))==[{'operator_id':33}]


def test_intake_policy_requires_callback_deadline_and_forbids_deals_on_greetings():
    from tenant_ai_agents_policy import trigger
    def rule(intent,actions,**fields):
        return trigger({'name':'Test','trigger_type':'phrase','enabled':False,
                        'condition':{'semantic':{'text':'Test','intake':intent},**fields},
                        'actions':actions},creating=True)
    with pytest.raises(TenantLinearError,match='not available'):
        rule('greeting',['crm_create_deal'])
    with pytest.raises(TenantLinearError,match='deadline'):
        rule('manager_request',['crm_create_task'],native_task_text='Call',native_responsible_id=33)
    assert rule('manager_request',['crm_create_task'],native_task_text='Call',native_responsible_id=33,
                crm_task_due_hours=2)['condition']['crm_task_due_hours']==2


def test_callback_uses_existing_operator_to_manager_task_authority(workspace):
    from tenant_ai_crm_adapters import apply
    workspace.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
        VALUES(%s,33,'manager','Synthetic manager','["tasks:view","tasks:update"]'),
              (%s,34,'operator','Synthetic operator','["tasks:manage","dialogs","dialogs:view","dialogs:update"]')""",
        (A,A))
    route={**ROUTE,'intake_intent':'manager_request','trigger_id':str(uuid4())}
    args={'text':'Call back about stock transfers','due_hours':4,'responsible_id':33}
    with workspace.cursor() as cur:
        applied=apply(workspace,cur,A,34,str(uuid4()),'task.create',route,args,None,reason='AI customer intake')
    assert workspace.execute('SELECT created_by,responsible_id FROM saas_crm_native_tasks WHERE id=%s',
                             (applied['task_id'],))==[{'created_by':34,'responsible_id':33}]
    workspace.execute("""UPDATE saas_tenant_members SET permissions='["tasks:view","tasks:update","tasks:create","dialogs"]'
                         WHERE tenant_id=%s AND telegram_id=34""",(A,))
    with workspace.cursor() as cur, pytest.raises(TenantLinearError,match='task_assignment_forbidden'):
        apply(workspace,cur,A,34,str(uuid4()),'task.create',route,
              {**args,'text':'Second request'},None,reason='AI customer intake')
    assert len(workspace.execute('SELECT id FROM saas_crm_native_tasks'))==1


def test_sales_handoff_uses_existing_approval_and_native_task_without_phone(channel,workspace):
    route,current,incoming,draft,approve=channel
    workspace.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
          VALUES(%s,33,'manager','Synthetic manager','["tasks:view","tasks:update","dialogs"]'),
                (%s,34,'manager','Synthetic other','["tasks:view","tasks:update","dialogs"]')""",(A,A))
    tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':{'task.create':'automatic'}})
    rule=trigger(workspace,'manager_request',['crm_create_task'],native_task_text='Sales callback',
        crm_task_due_hours=4,sales_handoff={'mode':'choose','manager_ids':[33,34]})
    incoming('Salam!')
    assert not draft('manager_request',rule,need='False match')['tool_operations']
    incoming('Could a manager please call me?')
    item,=draft('manager_request',rule,need='Discuss inventory')['tool_operations']
    assert {row['id'] for row in item['sales_managers']}=={33,34}
    assert not workspace.execute('SELECT id FROM saas_crm_native_tasks')
    with pytest.raises(TenantLinearError,match='sales_manager_selection_required'):
        approve(item)
    with pytest.raises(TenantLinearError,match='sales_manager_selection_changed'):
        runtime.resolve(PROFILE,item['id'],{'decision':'approve','sales_manager_id':999},evidence=current['evidence'])
    def review(item,person):
        return runtime.resolve(PROFILE,item['id'],{'decision':'approve','sales_manager_id':person},
            evidence=current['evidence'])
    assert review(item,33)==review(item,33)
    task,=workspace.execute('SELECT id,sales_handoff,origin,responsible_id,deal_id FROM saas_crm_native_tasks')
    assert task['responsible_id']==33 and task['deal_id'] is None
    assert task['origin']==route and task['sales_handoff']=={'phone':'','phone_state':'missing',
        'product':'Inventory','business_type':'','contact_request':'callback'}
    with pytest.raises(TenantLinearError,match='sales_manager_selection_changed'):
        review(item,34)
    incoming('Please call me about the inventory demo.')
    duplicate,=draft('manager_request',rule,need='Different summary, same active callback')['tool_operations']
    with pytest.raises(TenantLinearError,match='ai_tool_existing_task'):
        review(duplicate,34)
    workspace.execute("""UPDATE saas_crm_native_tasks SET status='completed',completed_at=now()
        WHERE tenant_id=%s AND id=%s""",(A,task['id']))
    workspace.commit()
    assert review(duplicate,34)['state']=='cancelled'
    incoming('New request: ask a manager to call. My phone is +15550150101.')
    next_item,=draft('manager_request',rule,need='Another request')['tool_operations']
    assert review(next_item,34)['state']=='applied'
    saved,=workspace.execute("""SELECT sales_handoff,responsible_id FROM saas_crm_native_tasks
        WHERE status='open'""")
    assert saved['responsible_id']==34 and saved['sales_handoff']['phone'] in ('+15550150101','15550150101')
    assert saved['sales_handoff']['phone_state'] in ('customer_supplied','confirmed')


def test_staff_and_ai_use_same_callback_obligation_even_with_different_summary(channel,workspace):
    from datetime import timedelta
    from tenant_sales_handoff import create_manual
    from tenant_crm_native_tasks import NativeTaskAccessError
    route,current,incoming,draft,approve=channel
    tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':{'task.create':'approval'}})
    rule=trigger(workspace,'manager_request',['crm_create_task'],native_task_text='AI task',crm_task_due_hours=4,
        sales_handoff={'mode':'fixed','manager_ids':[11]})
    incoming('Call me about a warehouse demo.')
    op,=draft('manager_request',rule,need='AI description')['tool_operations']
    body={'origin':route,'request_id':str(uuid4()),'responsible_id':11,'text':'Staff wording',
        'due_at':(datetime.now(timezone.utc)+timedelta(hours=3)).isoformat(),
        'sales_callback':{'product':'Inventory','business_type':'Retail','contact_request':'demo'}}
    saved=create_manual(PROFILE,body,remote=current['evidence'])
    assert saved['sales_handoff']['business_type']=='Retail'
    assert create_manual(PROFILE,body,remote=current['evidence'])['id']==saved['id']
    with pytest.raises(TenantLinearError,match='ai_tool_existing_task'):
        approve(op)
    assert workspace.execute('SELECT count(*) AS n FROM saas_crm_native_tasks')==[{'n':1}]
    workspace.execute("UPDATE saas_crm_native_tasks SET status='completed',completed_at=now() WHERE id=%s",(saved['id'],))
    workspace.commit()
    with pytest.raises(NativeTaskAccessError,match='ai_tool_existing_task'):
        create_manual(PROFILE,{**body,'request_id':str(uuid4())},remote=current['evidence'])
    incoming('Now I would like a separate callback for a second installation.')
    newer,=draft('manager_request',rule,need='Second installation')['tool_operations']
    assert approve(newer)['state']=='applied'
    with pytest.raises(NativeTaskAccessError,match='ai_tool_existing_task'):
        create_manual(PROFILE,{**body,'request_id':str(uuid4())},remote=current['evidence'])


def test_saved_sales_request_notifies_owner_once_if_no_eligible_manager(channel,workspace):
    route,current,incoming,draft,approve=channel
    tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':{'task.create':'approval'}})
    rule=trigger(workspace,'manager_request',['crm_create_task'],native_task_text='Sales callback',
        crm_task_due_hours=4,sales_handoff={'mode':'fixed','manager_ids':[999]})
    incoming('Please ask a manager to call.')
    response=draft('manager_request',rule,need='Discuss inventory')
    op,=response['tool_operations']
    assert response['intake']['outcome']=='sales_manager_unavailable'
    assert op['sales_managers']==[]
    for _ in range(2):
        with pytest.raises(TenantLinearError,match='sales_manager_unavailable'):
            approve(op)
    assert workspace.execute('SELECT state FROM saas_ai_tool_operations WHERE id=%s',(op['id'],))==[{'state':'pending'}]
    notices=workspace.execute("""SELECT telegram_id,body,target_url FROM saas_tenant_notifications
        WHERE tenant_id=%s AND event_key LIKE 'sales-manager-unavailable:%%'""",(A,))
    assert len(notices)==1 and notices[0]['telegram_id']==11 and notices[0]['target_url']=='/app?view=dialogs'
    assert 'inventory' not in notices[0]['body'].lower()
    assert not workspace.execute('SELECT id FROM saas_crm_native_tasks')


def test_native_postgres_staff_and_ai_concurrent_sales_handoff(channel,workspace,monkeypatch):
    if not os.environ.get('BEINTASKBOT_TEST_POSTGRES_DSN'):
        pytest.skip('Separate native PostgreSQL connections are required for the race')
    route,current,incoming,draft,_=channel
    if route['provider']!='connect':
        pytest.skip('Use a single exact Connect route for the DB writer race')
    from concurrent.futures import ThreadPoolExecutor
    from datetime import timedelta
    from threading import Barrier
    import psycopg
    from psycopg.rows import dict_row
    import tenant_crm_native_tasks as task_api
    from tenant_sales_handoff import create_manual

    tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':{'task.create':'approval'}})
    rule=trigger(workspace,'manager_request',['crm_create_task'],native_task_text='AI task',
        crm_task_due_hours=4,sales_handoff={'mode':'fixed','manager_ids':[11]})
    incoming('Please call me about the warehouse demo.')
    op,=draft('manager_request',rule,need='AI description')['tool_operations']
    body={'origin':route,'request_id':str(uuid4()),'responsible_id':11,'text':'Staff wording',
        'due_at':(datetime.now(timezone.utc)+timedelta(hours=3)).isoformat(),
        'sales_callback':{'product':'Inventory','business_type':'Retail','contact_request':'demo'}}
    workspace.commit()
    barrier=Barrier(2)
    def factory():
        return psycopg.connect(workspace.dsn,row_factory=dict_row,options='-c lock_timeout=8000')
    monkeypatch.setattr(runtime,'_connect',factory)
    monkeypatch.setattr(task_api,'_connect',factory)
    def compete(call):
        barrier.wait(8)
        try:
            result=call()
            return result.get('state','applied')
        except (TenantLinearError,task_api.NativeTaskAccessError) as error:
            assert (getattr(error,'code',None) or str(error))=='ai_tool_existing_task'
            return 'duplicate'
    with ThreadPoolExecutor(max_workers=2) as pool:
        a=pool.submit(compete,lambda:runtime.resolve(PROFILE,op['id'],{'decision':'approve'}))
        b=pool.submit(compete,lambda:create_manual(PROFILE,body))
        assert sorted([a.result(15),b.result(15)])==['applied','duplicate']
    assert workspace.execute('SELECT count(*) AS n FROM saas_crm_native_tasks')==[{'n':1}]
