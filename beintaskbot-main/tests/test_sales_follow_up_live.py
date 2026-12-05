"""Committed callback evidence reuses the ordinary Follow-up approval worker."""
import json
from uuid import uuid4

import pytest

import tenant_ai_crm_tool_runtime as runtime
import tenant_ai_follow_up_live as live
import tenant_ai_follow_up_store as editor
from tenant_crm_native_tasks import set_task_state
from tenant_linear_policy import TenantLinearError
from test_internal_ai_tools import A, AGENT, CA, PROFILE, ROUTE, REQUEST_ROUTE, database, db, grant, workspace
from test_sales_outcome import create


def prepare(workspace, outcome='no_answer', *, second=False, actor=11, automatic=False):
    if automatic:
        from tenant_ai_tool_grants import settings
        settings(PROFILE,AGENT,{'expected_version':0,'grants':{'task.create':'automatic'}})
    else:
        grant()
    scenario=str(uuid4())
    payload={'action':'save','id':scenario,'expected_version':0,
      'config':{'name':'Retry the call','condition':'Outcome recorded by responsible employee','enabled':True,
                'sales_event':outcome if outcome!='callback' else 'callback_requested','message_limit':0,
                'steps':[{'kind':'task.create','delay':1,'unit':'minutes','content':'Call back'}]}}
    editor.execute(PROFILE,AGENT,payload)
    another=str(uuid4())
    if second:
        editor.execute(PROFILE,AGENT,{**payload,'id':another})
    task=create(workspace,sales=True)
    workspace.execute('UPDATE saas_crm_native_tasks SET origin=%s::jsonb,responsible_id=%s,created_by=%s,access_responsible_id=%s WHERE id=%s',(json.dumps(ROUTE),actor,actor,actor,task))
    workspace.commit()
    set_task_state(A,task,'completed',actor_id=actor,sales_outcome=outcome)
    command={**REQUEST_ROUTE,'action':'start_sales','task_id':task,'scenario_id':scenario,'scenario_version':1}
    return (command,another) if second else command


@pytest.mark.parametrize('cancel',[None,'incoming','reopened','reassigned','inactive'])
def test_exact_sales_event_starts_one_task_only_sequence_and_rechecks_approval(workspace,cancel):
    command=prepare(workspace)
    with pytest.raises(TenantLinearError):
        live.execute(PROFILE,{**command,'task_id':str(uuid4())})
    assert live.execute(PROFILE,{**REQUEST_ROUTE,'action':'list'})['scenarios']==[]
    listed=live.execute(PROFILE,{**REQUEST_ROUTE,'action':'list_sales','task_id':command['task_id']})
    assert [row['id'] for row in listed['scenarios']]==[command['scenario_id']]
    first=live.execute(PROFILE,command)['sales_sequence']['id']
    assert live.execute(PROFILE,command)['sales_sequence']['id']==first
    workspace.execute("UPDATE saas_ai_follow_up_live SET last_step_at=now()-interval '2 minutes' WHERE id=%s",(first,))
    workspace.commit()
    live.tick()
    state=live.execute(PROFILE,{**REQUEST_ROUTE,'action':'list'})['sequences'][0]
    assert state['operation_state']=='pending'
    if cancel=='incoming':
        workspace.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,body)
          VALUES(%s,%s,41,'synthetic-return',%s,'incoming','Already solved')""",(str(uuid4()),A,'connect:'+CA))
        workspace.commit()
    elif cancel=='reopened':
        set_task_state(A,command['task_id'],'open',actor_id=11)
    elif cancel=='reassigned':
        workspace.execute("INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name) VALUES(%s,55,'manager','Synthetic')",(A,))
        workspace.execute("UPDATE saas_crm_native_tasks SET responsible_id=55 WHERE id=%s",(command['task_id'],))
        workspace.commit()
    elif cancel=='inactive':
        workspace.execute("UPDATE saas_tenant_members SET active=FALSE WHERE tenant_id=%s AND telegram_id=11",(A,))
        workspace.commit()
    if cancel:
        with pytest.raises(TenantLinearError):
            runtime.resolve(PROFILE,state['operation_id'],{'decision':'approve'})
        assert workspace.execute('SELECT count(*) AS n FROM saas_crm_native_tasks')[0]['n']==1
    else:
        result=runtime.resolve(PROFILE,state['operation_id'],{'decision':'approve'})
        assert result['state']=='applied'
        assert runtime.resolve(PROFILE,state['operation_id'],{'decision':'approve'})==result
        assert workspace.execute('SELECT count(*) AS n FROM saas_crm_native_tasks')[0]['n']==2


def test_receipt_is_exact_and_only_one_scenario_starts_for_a_completion(workspace):
    command,another=prepare(workspace,second=True)
    listing={**REQUEST_ROUTE,'action':'list_sales','task_id':command['task_id']}
    assert 'sales_sequence' not in live.execute(PROFILE,listing)
    receipt=live.execute(PROFILE,command)['sales_sequence']
    assert receipt['state']=='active'
    assert live.execute(PROFILE,listing)['sales_sequence']==receipt
    assert live.execute(PROFILE,command)['sales_sequence']==receipt
    with pytest.raises(TenantLinearError):
        live.execute(PROFILE,{**command,'scenario_id':another})
    assert workspace.execute("SELECT count(*) AS n FROM saas_ai_follow_up_live")[0]['n']==1
    set_task_state(A,command['task_id'],'open',actor_id=11)
    set_task_state(A,command['task_id'],'completed',actor_id=11,sales_outcome='no_answer')
    with pytest.raises(TenantLinearError):
        live.execute(PROFILE,command)


@pytest.mark.parametrize('state,reason,assign',[
    ('human','operator_accepted',33),
    ('human','manager_replied',33),
    ('human','manager_replied',11),
    ('human','manually_transferred',33),
    ('paused','manager_replied',33),
])
def test_only_assigned_staff_task_approval_is_available_during_takeover(workspace,monkeypatch,state,reason,assign):
    from tenant_dialog_lifecycle import migrate
    from tenant_dialog_rollout import transition
    staff={'tenant_id':A,'telegram_id':33}
    with workspace.cursor() as cur:
        migrate(cur)
        transition(cur,A,mode='active',admission_enabled=True,expected_generation=0)
    workspace.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
        VALUES(%s::uuid,33,'manager','Sales manager','["dialogs","tasks:view","tasks:create","tasks:update","deals","customers"]'::jsonb)""",(A,))
    workspace.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
        VALUES(%s::uuid,'members','{"33":{"ai_enabled":true}}'::jsonb)""",(A,))
    workspace.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
        VALUES(%s::uuid,'modules','{"dialogs":true,"tasks":true,"deals":true,"customers":true}'::jsonb)""",(A,))
    workspace.execute("INSERT INTO saas_dialog_source_members(tenant_id,provider,source_id,employee_id,updated_by) VALUES(%s::uuid,'connect',%s::uuid,33,11)",(A,CA))
    workspace.execute("""INSERT INTO saas_dialog_workflows(tenant_id,channel_id,conversation_id,id,state,operator_id,revision)
        VALUES(%s,%s,'client',%s,'accepted',%s,3)""",(A,CA,str(uuid4()),assign))
    workspace.execute("""UPDATE saas_ai_conversation_state SET state=%s,reason=%s WHERE tenant_id=%s""",(state,reason,A))
    workspace.commit()
    command=prepare(workspace,actor=33,automatic=True)
    if state!='human' or reason not in ('operator_accepted','manager_replied') or assign!=33:
        with pytest.raises(TenantLinearError):
            live.execute(staff,command)
        return
    with pytest.raises(TenantLinearError):
        live.execute(staff,{**REQUEST_ROUTE,'action':'list'})
    ident=live.execute(staff,command)['sales_sequence']['id']
    workspace.execute("UPDATE saas_ai_follow_up_live SET last_step_at=now()-interval '2 minutes' WHERE id=%s",(ident,))
    workspace.commit()
    live.tick()
    pending=live.execute(staff,{**REQUEST_ROUTE,'action':'list_sales','task_id':command['task_id']})['sales_sequence']
    assert pending['approval_text']=='Call back'
    with pytest.raises(TenantLinearError):
        runtime.resolve(staff,pending['approval_id'],{'decision':'approve'},automatic=True)
    assert workspace.execute('SELECT count(*) AS n FROM saas_crm_native_tasks')[0]['n']==1
    if reason=='manager_replied':
        workspace.execute("UPDATE saas_dialog_workflows SET revision=revision+1 WHERE tenant_id=%s",(A,))
        workspace.commit()
        assert 'approval_id' not in live.execute(staff,{**REQUEST_ROUTE,'action':'list_sales','task_id':command['task_id']})['sales_sequence']
        with pytest.raises(TenantLinearError):
            runtime.resolve(staff,pending['approval_id'],{'decision':'approve'})
        assert workspace.execute('SELECT count(*) AS n FROM saas_crm_native_tasks')[0]['n']==1
    else:
        assert runtime.resolve(staff,pending['approval_id'],{'decision':'approve'})['state']=='applied'
        assert workspace.execute('SELECT count(*) AS n FROM saas_crm_native_tasks')[0]['n']==2
    states=workspace.execute("SELECT state,reason FROM saas_ai_conversation_state WHERE tenant_id=%s",(A,))
    assert states==[{'state':'human','reason':reason}]


@pytest.mark.parametrize('state',['pending','no_answer','new_incoming','manual_task','cancelled','before_activation','bell'])
def test_missing_callback_requires_staff_confirmed_current_receipt(workspace,monkeypatch,state):
    from datetime import datetime, timedelta, timezone
    from tenant_sales_pending_callback import read

    command=prepare(workspace,outcome='no_answer' if state=='no_answer' else 'callback')
    sequence=live.execute(PROFILE,command)['sales_sequence']['id']
    workspace.execute("UPDATE saas_ai_follow_up_live SET last_step_at=now()-interval '2 minutes' WHERE id=%s",(sequence,))
    workspace.commit()
    live.tick()
    operation=live.execute(PROFILE,{**REQUEST_ROUTE,'action':'list'})['sequences'][0]['operation_id']
    workspace.execute("UPDATE saas_ai_tool_operations SET created_at=now()-interval '12 minutes' WHERE id=%s",(operation,))
    workspace.execute("UPDATE saas_crm_native_tasks SET completed_at=now()-interval '15 minutes' WHERE id=%s",(command['task_id'],))
    workspace.execute("""UPDATE saas_tenant_audit_events a SET created_at=t.completed_at FROM saas_crm_native_tasks t
      WHERE a.tenant_id=t.tenant_id AND a.entity_id=t.id::text AND a.action='task_completed' AND t.id=%s""",(command['task_id'],))
    if state=='new_incoming':
        workspace.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,body)
          VALUES(%s,%s,41,'synthetic-contact-after-promise',%s,'incoming','Changed exact head')""",(str(uuid4()),A,'connect:'+CA))
    if state=='manual_task':
        extra=create(workspace,sales=False)
        workspace.execute("UPDATE saas_crm_native_tasks SET origin=%s::jsonb WHERE id=%s",(json.dumps(ROUTE),extra))
    if state=='cancelled':
        workspace.execute("UPDATE saas_ai_tool_operations SET state='cancelled',resolved_at=now() WHERE id=%s",(operation,))
    workspace.commit()
    activated=datetime.now(timezone.utc)-timedelta(minutes=4 if state=='before_activation' else 30)
    with workspace.cursor() as cur:
        result=read(cur,PROFILE,sequence,activated_at=activated)
        if state in ('pending','bell'):
            assert result['kind']=='callback_without_task' and result['task_id']==command['task_id']
            assert read(cur,PROFILE,sequence,activated_at=activated)==result
            assert 'Call back' not in str(result)
        else:
            assert result is None

    if state=='bell':
        assert_pending_bell(workspace,monkeypatch,command['task_id'],sequence,operation,
            lambda:workspace.execute("UPDATE saas_ai_tool_operations SET state='cancelled',resolved_at=now() WHERE id=%s",(operation,)))


def assert_pending_bell(workspace, monkeypatch, task, sequence, operation, invalidate):
    import tenant_notification_center as center
    from tenant_dialog_lifecycle import migrate
    from tenant_sales_pending_callback import observe
    from test_internal_ai_tools import B

    monkeypatch.setattr(center,'_connect',lambda:workspace)
    with workspace.cursor() as cur:
        migrate(cur)
    workspace.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
         VALUES(%s,33,'manager','Other staff','["dialogs","tasks"]'::jsonb)""",(A,))
    workspace.commit()

    def scan():
        with workspace.cursor() as cur:
            result=observe(cur)
        workspace.commit()
        return result

    def enable(on, minutes=30):
        workspace.execute("""INSERT INTO saas_tenant_workflow_policies
            (tenant_id,policy_key,value,updated_at,updated_by) VALUES(%s,'sales_callback_monitor',
               jsonb_build_object('pending_task',%s::boolean),now()-(%s::int * interval '1 minute'),11)
            ON CONFLICT(tenant_id,policy_key) DO UPDATE SET value=EXCLUDED.value,updated_at=EXCLUDED.updated_at""",
            (A,on,minutes))
        workspace.commit()

    assert scan()==0
    enable(True,4)
    assert scan()==0
    enable(True)
    assert scan()==1 and scan()==0
    page=center.listing(PROFILE)
    assert page['unread_count']==1 and len(page['notifications'])==1
    notice=page['notifications'][0]
    assert notice['event_key']==f'sales_callback_pending:{task}:{sequence}:{operation}'
    assert notice['target_url']==f'/app?view=tasks&task_source=native&task_id={task}&task_tenant={A}'
    assert 'Call back' not in str(notice)
    assert center.listing({'tenant_id':B,'telegram_id':22})['notifications']==[]
    assert center.listing({'tenant_id':A,'telegram_id':33})['notifications']==[]
    enable(False)
    assert center.listing(PROFILE)['unread_count']==0
    with pytest.raises(TenantLinearError,match='Уведомление недоступно'):
        center.mark_read(PROFILE,notice['id'])
    enable(True)
    center.mark_read(PROFILE,notice['id'])
    assert center.listing(PROFILE)['unread_count']==0
    assert len(center.listing(PROFILE,status='all')['notifications'])==1
    invalidate()
    workspace.commit()
    assert center.listing(PROFILE,status='all')['notifications']==[]
    with pytest.raises(TenantLinearError,match='Уведомление недоступно'):
        center.mark_read(PROFILE,notice['id'])
    assert scan()==0
