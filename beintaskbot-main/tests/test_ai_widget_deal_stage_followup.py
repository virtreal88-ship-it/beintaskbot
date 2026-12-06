"""Widget Follow-ups observe only the exact source's independently visible deal."""
from uuid import uuid4
import pytest
from test_tenant_support_inbox import database,db
from test_internal_ai_tools import A,AGENT,PROFILE,workspace,runtime,tools,live
from test_ai_crm_tools_sources import configure


@pytest.mark.parametrize('external_change',[False,True,'record_failure'])
def test_widget_follow_up_stops_on_external_deal_change(workspace,monkeypatch,external_change):
    from tenant_beinsystems_operator_schema import migrate_widget_queue
    from tenant_ai_follow_up_store import execute as save_scenario
    from test_operator_widget import CREDENTIALS
    monkeypatch.setenv('BEINSYSTEMS_OPERATOR_TENANT_ID',A)
    monkeypatch.setenv('BEINSYSTEMS_WIDGET_QUEUE_ENABLED','true')
    source=CREDENTIALS['connection_instance_id']
    with workspace.cursor() as cur:
        migrate_widget_queue(cur)
    workspace.execute("INSERT INTO saas_dialog_rollout(tenant_id,mode,activated_at,admission_enabled,generation) VALUES(%s,'active',now(),true,1)",(A,))
    workspace.execute("INSERT INTO saas_tenant_integrations(tenant_id,provider,status,metadata) VALUES(%s,'beinsystems_operator','connected',%s::jsonb)",
        (A,runtime._json({key:value for key,value in CREDENTIALS.items() if key!='token'})))
    workspace.execute("INSERT INTO saas_widget_sources(tenant_id,instance,generation,refreshed_at) VALUES(%s,%s,'one',now())",(A,source))
    workspace.execute("""INSERT INTO saas_widget_dialogs(tenant_id,instance,chat_id,identity,revision,title,
        upstream_at,visible,writable,latest_in,state,operator_id,upstream_status)
        VALUES(%s,%s,15,'site-client','site-rev','Test','',true,true,1,'accepted',11,'open')""",(A,source))
    workspace.execute("""INSERT INTO saas_widget_messages(tenant_id,instance,chat_id,identity,mid,sender,author,body,attachment,at,fresh)
        VALUES(%s,%s,15,'site-client',1,'client','Test','Need help',false,now(),true)""",(A,source))
    workspace.execute("INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,settings) VALUES(%s,'native:sales','{\"provider\":\"beintaskbot\"}')",(A,))
    workspace.execute("INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id) VALUES(%s,'native:sales','open'),(%s,'native:sales','qualified'),(%s,'native:sales','other')",(A,A,A))
    configure(workspace,'operator_widget',source)
    tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':{'deal.create':'approval','deal.move':'approval'}})
    scenario=str(uuid4())
    config={'name':'Widget follow-up','condition':'Client waits','enabled':True,'steps':[
        {'kind':'deal.create','delay':1,'unit':'minutes','content':'','parameters':{'title':'Widget deal','pipeline_id':'native:sales','stage_id':'open'}},
        {'kind':'deal.move','delay':1,'unit':'minutes','content':'','parameters':{'stage_id':'qualified'}}]}
    save_scenario(PROFILE,AGENT,{'action':'save','id':scenario,'expected_version':0,'config':config})
    route={'kind':'dialog','provider':'operator_widget','channel_id':source,'conversation_id':'site-client','lead_id':15}
    request={key:value for key,value in route.items() if key!='kind'}
    sequence=live.execute(PROFILE,{**request,'action':'start','scenario_id':scenario,'scenario_version':1})['sequences'][0]['id']
    workspace.execute("UPDATE saas_ai_follow_up_live SET check_at=now(),last_step_at=now()-interval '2 minutes'");workspace.commit()
    live._due_row(workspace,(A,AGENT,sequence,route));workspace.commit()
    first=live.execute(PROFILE,{**request,'action':'list'})['sequences'][0]
    if external_change=='record_failure':
        def fail(*args,**kwargs):
            raise RuntimeError('synthetic baseline write failure')
        monkeypatch.setattr(live,'record_deal_effect',fail)
        with pytest.raises(RuntimeError,match='synthetic baseline write failure'):
            runtime.resolve(PROFILE,first['operation_id'],{'decision':'approve'})
        assert workspace.execute('SELECT id FROM saas_crm_native_deals')==[]
        assert workspace.execute('SELECT state FROM saas_ai_tool_operations WHERE id=%s',(first['operation_id'],))==[{'state':'pending'}]
        return
    result=runtime.resolve(PROFILE,first['operation_id'],{'decision':'approve'})
    with workspace.cursor() as cur:
        facts=runtime._facts(cur,A,route,actor=11)
        assert facts['deal_id']==result['result']['deal_id'] and facts['stage']=='open'
    workspace.execute('UPDATE saas_ai_follow_up_live SET check_at=now()');workspace.commit()
    live._due_row(workspace,(A,AGENT,sequence,route));workspace.commit()
    if external_change:
        workspace.execute("UPDATE saas_crm_native_deals SET stage_id='other' WHERE tenant_id=%s AND id=%s",(A,result['result']['deal_id']))
    workspace.execute("UPDATE saas_ai_follow_up_live SET check_at=now(),last_step_at=now()-interval '2 minutes'");workspace.commit()
    live._due_row(workspace,(A,AGENT,sequence,route));workspace.commit()
    state=live.execute(PROFILE,{**request,'action':'list'})['sequences'][0]
    if external_change:
        assert state['state']=='stopped' and state['reason']=='deal_changed'
    else:
        assert state['state']=='active' and state['operation_state']=='pending'
        moved=runtime.resolve(PROFILE,state['operation_id'],{'decision':'approve'})
        assert moved['result']['deal_id']==result['result']['deal_id']


@pytest.mark.parametrize('change',[None,'unattested','pending_page','late_seen','newer','rebind','reassigned','pending_callback'])
def test_widget_callback_needs_complete_current_first_seen_and_staff_confirmation(workspace,monkeypatch,change):
    from tenant_beinsystems_operator_schema import migrate_widget_queue
    from tenant_ai_tool_source import widget_origin
    from tenant_crm_native_tasks import set_task_state
    from tenant_linear_policy import TenantLinearError
    from test_operator_widget import CREDENTIALS
    from test_sales_outcome import create
    source=CREDENTIALS['connection_instance_id']
    generation=CREDENTIALS['generation']
    route={'kind':'dialog','provider':'operator_widget','channel_id':source,
           'lead_id':15,'conversation_id':'site-client'}
    metadata={key:value for key,value in CREDENTIALS.items() if key!='token'}
    monkeypatch.setenv('BEINSYSTEMS_OPERATOR_TENANT_ID',A)
    monkeypatch.setenv('BEINSYSTEMS_WIDGET_QUEUE_ENABLED','true')
    with workspace.cursor() as cur:
        migrate_widget_queue(cur)
    workspace.execute("INSERT INTO saas_dialog_rollout(tenant_id,mode,activated_at,admission_enabled,generation) VALUES(%s,'active',now(),true,1)",(A,))
    workspace.execute("INSERT INTO saas_tenant_integrations(tenant_id,provider,status,metadata) VALUES(%s,'beinsystems_operator','connected',%s::jsonb)",(A,runtime._json(metadata)))
    workspace.execute("INSERT INTO saas_widget_sources(tenant_id,instance,generation,refreshed_at) VALUES(%s,%s,%s,now())",(A,source,generation))
    workspace.execute("""INSERT INTO saas_widget_dialogs(tenant_id,instance,chat_id,identity,revision,title,
        upstream_at,fetched_at,visible,writable,high_id,latest_in,state,operator_id,upstream_status)
        VALUES(%s,%s,15,'site-client','site-rev','Test','rev','rev',true,true,1,1,'accepted',11,'open')""",(A,source))
    workspace.execute("""INSERT INTO saas_widget_messages(tenant_id,instance,chat_id,identity,mid,sender,
        author,body,attachment,at,fresh,first_seen_at,first_seen_generation,first_seen_revision)
        VALUES(%s,%s,15,'site-client',1,'client','Test','Need help',false,now()-interval '2 minutes',
        true,now()-interval '1 minute',%s,'site-rev')""",(A,source,generation))
    configure(workspace,'operator_widget',source)
    tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':{'task.create':'automatic'}})
    scenario=str(uuid4())
    from tenant_ai_follow_up_store import execute as save_scenario
    save_scenario(PROFILE,AGENT,{'action':'save','id':scenario,'expected_version':0,'config':{
        'name':'Retry Widget call','condition':'No answer by staff','enabled':True,'sales_event':'callback_requested' if change=='pending_callback' else 'no_answer',
        'message_limit':0,'steps':[{'kind':'task.create','delay':1,'unit':'minutes','content':'Call back'}]}})
    task=create(workspace,sales=True)
    with workspace.cursor() as cur:
        origin=widget_origin(cur,A,11,route,write=True)
    workspace.execute("UPDATE saas_crm_native_tasks SET origin=%s::jsonb WHERE id=%s",(runtime._json(origin),task))
    workspace.commit()
    set_task_state(A,task,'completed',actor_id=11,sales_outcome='callback' if change=='pending_callback' else 'no_answer')
    request={key:value for key,value in route.items() if key!='kind'}
    command={**request,'action':'start_sales','task_id':task,'scenario_id':scenario,'scenario_version':1}
    if change in ('unattested','pending_page','late_seen'):
        sql={
          'unattested':"UPDATE saas_widget_messages SET first_seen_at=NULL",
          'pending_page':"UPDATE saas_widget_dialogs SET before_id=50",
          'late_seen':"UPDATE saas_widget_messages SET first_seen_at=(SELECT completed_at+interval '1 second' FROM saas_crm_native_tasks WHERE id=%s)",
        }[change]
        workspace.execute(sql,(task,) if change=='late_seen' else ())
        workspace.commit()
        with pytest.raises(TenantLinearError,match='ai_follow_up_changed'):
            live.execute(PROFILE,command)
        assert workspace.execute("SELECT id FROM saas_ai_follow_up_live")==[]
        return
    first=live.execute(PROFILE,command)['sales_sequence']
    assert live.execute(PROFILE,command)['sales_sequence']==first
    workspace.execute("UPDATE saas_ai_follow_up_live SET check_at=now(),last_step_at=now()-interval '2 minutes'")
    workspace.commit()
    live.tick()
    state=live.execute(PROFILE,{**request,'action':'list'})['sequences'][0]
    assert state['operation_state']=='pending' and state['operation_mode']=='approval'
    if change=='pending_callback':
        from datetime import datetime,timedelta,timezone
        from tenant_sales_pending_callback import read
        workspace.execute("UPDATE saas_ai_tool_operations SET created_at=now()-interval '12 minutes' WHERE id=%s",(state['operation_id'],))
        workspace.execute("UPDATE saas_crm_native_tasks SET completed_at=now()-interval '15 minutes' WHERE id=%s",(task,))
        workspace.execute("""UPDATE saas_tenant_audit_events a SET created_at=t.completed_at FROM saas_crm_native_tasks t
          WHERE a.tenant_id=t.tenant_id AND a.entity_id=t.id::text AND a.action='task_completed' AND t.id=%s""",(task,))
        workspace.execute("UPDATE saas_widget_messages SET at=now()-interval '20 minutes',first_seen_at=now()-interval '18 minutes'")
        workspace.execute("UPDATE saas_widget_dialogs SET checked_at=now()")
        workspace.commit()
        activated=datetime.now(timezone.utc)-timedelta(minutes=30)
        with workspace.cursor() as cur:
            fact=read(cur,PROFILE,first['id'],activated_at=activated)
            assert fact['kind']=='callback_without_task' and fact['task_id']==task
        from test_sales_follow_up_live import assert_pending_bell
        assert_pending_bell(workspace,monkeypatch,task,first['id'],state['operation_id'],
            lambda:workspace.execute("UPDATE saas_widget_dialogs SET active_snapshot=3"))
        with workspace.cursor() as cur:
            assert read(cur,PROFILE,first['id'],activated_at=activated) is None
        return
    if change=='newer':
        workspace.execute("""INSERT INTO saas_widget_messages(tenant_id,instance,chat_id,identity,mid,sender,
          author,body,attachment,at,fresh,first_seen_at,first_seen_generation,first_seen_revision)
          VALUES(%s,%s,15,'site-client',2,'client','Test','Resolved',false,now(),true,now(),%s,'site-rev')""",(A,source,generation))
        workspace.execute("UPDATE saas_widget_dialogs SET latest_in=2,high_id=2,version=version+1")
    elif change=='rebind':
        workspace.execute("UPDATE saas_tenant_integrations SET metadata=%s::jsonb WHERE provider='beinsystems_operator'",
                          (runtime._json({**metadata,'generation':'new'}),))
        workspace.execute("UPDATE saas_widget_sources SET generation='new'")
    elif change=='reassigned':
        workspace.execute("UPDATE saas_widget_dialogs SET operator_id=22,version=version+1")
    workspace.commit()
    if change:
        with pytest.raises(TenantLinearError):
            runtime.resolve(PROFILE,state['operation_id'],{'decision':'approve'})
        assert len(workspace.execute("SELECT id FROM saas_crm_native_tasks"))==1
    else:
        applied=runtime.resolve(PROFILE,state['operation_id'],{'decision':'approve'})
        assert applied['state']=='applied'
        assert runtime.resolve(PROFILE,state['operation_id'],{'decision':'approve'})==applied
        assert len(workspace.execute("SELECT id FROM saas_crm_native_tasks"))==2
        assert workspace.execute("SELECT request_id FROM saas_operator_widget_replies")==[]


@pytest.mark.parametrize('case',['exact','partial','handled','unattested','stale','duplicate_task','reassigned','before_opt_in','bell'])
def test_widget_repeat_requires_complete_current_exact_sales_proof(workspace,monkeypatch,case):
    from datetime import datetime, timedelta, timezone
    from tenant_ai_tool_source import widget_origin
    from tenant_beinsystems_operator_schema import migrate_widget_queue
    from tenant_crm_native_tasks import set_task_state
    from tenant_sales_widget_repeat import read
    from test_operator_widget import CREDENTIALS
    from test_sales_outcome import create
    source,generation=CREDENTIALS['connection_instance_id'],CREDENTIALS['generation']
    route={'kind':'dialog','provider':'operator_widget','channel_id':source,
           'lead_id':15,'conversation_id':'site-client'}
    metadata={key:value for key,value in CREDENTIALS.items() if key!='token'}
    monkeypatch.setenv('BEINSYSTEMS_OPERATOR_TENANT_ID',A)
    monkeypatch.setenv('BEINSYSTEMS_WIDGET_QUEUE_ENABLED','true')
    with workspace.cursor() as cur:
        migrate_widget_queue(cur)
    workspace.execute("INSERT INTO saas_dialog_rollout(tenant_id,mode,activated_at,admission_enabled,generation) VALUES(%s,'active',now(),true,1)",(A,))
    workspace.execute("INSERT INTO saas_tenant_integrations(tenant_id,provider,status,metadata) VALUES(%s,'beinsystems_operator','connected',%s::jsonb)",(A,runtime._json(metadata)))
    workspace.execute("INSERT INTO saas_widget_sources(tenant_id,instance,generation,refreshed_at) VALUES(%s,%s,%s,now())",(A,source,generation))
    workspace.execute("""INSERT INTO saas_widget_dialogs(tenant_id,instance,chat_id,identity,revision,title,
        upstream_at,fetched_at,visible,writable,high_id,latest_in,state,operator_id,upstream_status,checked_at)
        VALUES(%s,%s,15,'site-client','site-rev','Test','rev','rev',true,true,2,2,'accepted',11,'open',now())""",(A,source))
    task=create(workspace,sales=True)
    with workspace.cursor() as cur:
        origin=widget_origin(cur,A,11,route,write=True)
    workspace.execute("UPDATE saas_crm_native_tasks SET origin=%s::jsonb WHERE id=%s",(runtime._json(origin),task))
    workspace.commit()
    set_task_state(A,task,'completed',actor_id=11,sales_outcome='no_answer')
    workspace.execute("""UPDATE saas_crm_native_tasks SET completed_at=now()-interval '25 minutes' WHERE id=%s""",(task,))
    workspace.execute("""UPDATE saas_tenant_audit_events a SET created_at=t.completed_at FROM saas_crm_native_tasks t
        WHERE a.tenant_id=t.tenant_id AND a.entity_id=t.id::text AND a.action='task_completed' AND t.id=%s""",(task,))
    workspace.execute("""INSERT INTO saas_widget_messages(tenant_id,instance,chat_id,identity,mid,sender,
        author,body,attachment,at,fresh,first_seen_at,first_seen_generation,first_seen_revision)
        SELECT %s,%s,15,'site-client',i,'client','Test','Sensitive fixture',false,
          now()-interval '20 minutes'+i*interval '1 minute',true,now()-interval '16 minutes',%s,'site-rev'
        FROM generate_series(1,2) i""",(A,source,generation))
    if case=='duplicate_task':
        duplicate=create(workspace,sales=False)
        workspace.execute("UPDATE saas_crm_native_tasks SET origin=%s::jsonb WHERE id=%s",(runtime._json(origin),duplicate))
    sql={
        'partial':"UPDATE saas_widget_dialogs SET before_id=1",
        'handled':"UPDATE saas_widget_messages SET sender='operator' WHERE mid=2",
        'unattested':"UPDATE saas_widget_messages SET first_seen_generation='old' WHERE mid=1",
        'stale':"UPDATE saas_widget_dialogs SET checked_at=now()-interval '100 seconds'",
        'reassigned':"UPDATE saas_widget_dialogs SET operator_id=22"
    }.get(case)
    if sql:
        workspace.execute(sql)
    workspace.commit()
    activated=datetime.now(timezone.utc)-timedelta(minutes=5 if case=='before_opt_in' else 30)
    with workspace.cursor() as cur:
        first=read(cur,PROFILE,route,task,activated_at=activated)
        second=read(cur,PROFILE,route,task,activated_at=activated)
    if case in ('exact','bell'):
        assert first==second and first['kind']=='repeat_inbound_unhandled' and first['message_id']=='2'
        assert 'Sensitive fixture' not in str(first)
    else:
        assert first is None and second is None


    if case=='bell':
        import tenant_notification_center as center
        from tenant_sales_widget_repeat import observe
        from test_internal_ai_tools import B
        monkeypatch.setattr(center,'_connect',lambda:workspace)
        from tenant_dialog_lifecycle import migrate
        with workspace.cursor() as cur: migrate(cur)
        workspace.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
            VALUES(%s,33,'manager','Other staff','["dialogs","tasks"]'::jsonb)""",(A,))
        workspace.commit()
        def scan():
            with workspace.cursor() as cur: result=observe(cur)
            workspace.commit()
            return result
        def enabled(value):
            workspace.execute("""INSERT INTO saas_tenant_workflow_policies
                (tenant_id,policy_key,value,updated_at,updated_by)
                VALUES(%s,'sales_repeat_monitor',jsonb_build_object('widget',%s::boolean),
                  now()-interval '30 minutes',11)
                ON CONFLICT (tenant_id,policy_key) DO UPDATE SET value=EXCLUDED.value""",(A,value))
            workspace.commit()
        assert scan()==0
        enabled(True)
        assert scan()==1 and scan()==0
        notices=center.listing(PROFILE)['notifications']
        assert len(notices)==1 and notices[0]['event_key']==f'sales_widget_repeat:{task}:2'
        assert notices[0]['target_url']==f'/app?view=tasks&task_source=native&task_id={task}&task_tenant={A}'
        assert center.listing({'tenant_id':B,'telegram_id':22})['notifications']==[]
        assert center.listing({'tenant_id':A,'telegram_id':33})['notifications']==[]
        enabled(False)
        assert center.listing(PROFILE)['notifications']==[]
        enabled(True)
        assert len(center.listing(PROFILE)['notifications'])==1
        workspace.execute("UPDATE saas_widget_messages SET first_seen_at=NULL WHERE mid=1")
        workspace.commit()
        assert center.listing(PROFILE)['notifications']==[]
        assert scan()==0
