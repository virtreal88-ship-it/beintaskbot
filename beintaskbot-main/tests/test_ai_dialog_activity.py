"""Confirmed staff-visible records are exact-route and free of CRM payloads."""
import json
import os
from uuid import uuid4

import pytest

from tenant_ai_dialog_activity import page,record,widget_revision,tiktok_page
from test_internal_ai_tools import A,B,CA,CB,AGENT,workspace,db
from test_tenant_support_inbox import database

if os.environ.get('BEINTASKBOT_TEST_POSTGRES_DSN'):
    from test_connect_channel_multiprocess import database


@pytest.mark.parametrize('provider',('connect','instagram','tiktok','operator_widget'))
def test_staff_event_projection_pins_route_and_confirmation(workspace,provider):
    thread='synthetic-thread'
    rev='a'*64 if provider!='connect' else None
    context={'provider':provider,'channel_id':CA,'conversation_id':thread}
    if provider=='instagram':context['source_revision']=rev
    if provider=='tiktok':context['ai_revision']=rev+':4'
    if provider=='operator_widget':context['activity_source_revision']=rev
    def add(tool,state,route):
        ident=str(uuid4())
        workspace.execute("""INSERT INTO saas_ai_tool_operations
            (tenant_id,agent_id,id,operation_key,tool_id,actor_id,state,context,arguments,
             result,expires_at,resolved_at)
            VALUES(%s,%s,%s,%s,%s,11,%s,%s::jsonb,'{}','{"private":"not exposed"}',now(),now())""",
            (A,AGENT,ident,ident,tool,state,json.dumps(route)))
        return 'ai-tool:'+ident
    task=add('task.create','applied',context)
    add('task.create','pending',context)
    add('deal.create','cancelled',context)
    add('crm.documents','applied',context)
    add('task.create','applied',{**context,'channel_id':str(uuid4())})
    add('task.create','applied',{**context,'conversation_id':'other'})
    with workspace.cursor() as cur:
        for kind in ('ai_agent_paused','ai_agent_resumed'):
            record(cur,A,provider,CA,thread,kind,revision=rev)
        record(cur,A,provider,CA,'other','ai_agent_handoff',revision=rev)
        rows=page(cur,A,provider,CA,thread,revision=rev)['ai_activity_events']
        assert sum(row['id']==task for row in rows)==1
        expected={'ai_task_created'}|({'ai_agent_paused','ai_agent_resumed'} if provider in ('connect','instagram') else set())
        assert {row['kind'] for row in rows}==expected
        assert all(set(row)=={'kind','id','at'} for row in rows)
        assert page(cur,B,provider,CA,thread,revision=rev)['ai_activity_events']==[]
        if rev:
            assert page(cur,A,provider,CA,thread,revision='b'*64)['ai_activity_events']==[]
            assert page(cur,A,provider,CA,thread)=={}
    if provider=='operator_widget':
        assert widget_revision('previous',15,thread)!=widget_revision('current',15,thread)


def test_confirmed_task_from_real_trigger_appears_after_apply_only(workspace):
    import tenant_ai_crm_tool_runtime as runtime
    from test_internal_ai_tools import PROFILE, ROUTE, grant
    from test_ai_crm_tools_sources import proposals, seed_trigger

    grant()
    trigger=seed_trigger(workspace,['crm_create_task'])
    op,=proposals(workspace,ROUTE,'m1',trigger)
    with workspace.cursor() as cur:
        assert page(cur,A,'connect',CA,'client')['ai_activity_events']==[]
    assert runtime.resolve(PROFILE,op['id'],{'decision':'approve'})['state']=='applied'
    assert runtime.resolve(PROFILE,op['id'],{'decision':'approve'})['state']=='applied'
    with workspace.cursor() as cur:
        event,=page(cur,A,'connect',CA,'client')['ai_activity_events']
        assert event['kind']=='ai_task_created'
        assert event['id']=='ai-tool:'+op['id']
    assert len(workspace.execute("SELECT 1 FROM saas_crm_native_tasks WHERE tenant_id=%s",(A,)))==1


def test_tiktok_activity_requires_a_signed_visible_source_message(workspace,db):
    from test_tenant_zernio_projection import ACCOUNT,consume,deliver,event,fixture
    from tenant_zernio_inbox import set_active
    from tenant_zernio_direct_work import migrate as work_migrate
    with db.cursor() as cur:
        incarnation=fixture(cur)
        set_active(cur,A,CA,incarnation,active=True)
        cur.execute("UPDATE saas_zernio_tiktok_bindings SET activated_at=now()-interval '10 seconds'")
        assert deliver(cur,incarnation,event(native='visible-message',external='opaque-provider-id',thread='visible-thread'))=='accepted'
        consume(cur,incarnation)
        work_migrate(cur)
    context={'provider':'tiktok','channel_id':CA,'conversation_id':'visible-thread',
             'ai_revision':'synthetic-external-proof:2','source':{'id':'visible-message','external':'visible-message'}}
    ident=str(uuid4())
    workspace.execute("""INSERT INTO saas_ai_tool_operations
        (tenant_id,agent_id,id,operation_key,tool_id,actor_id,state,context,arguments,result,expires_at,resolved_at)
        VALUES(%s,%s,%s,%s,'task.create',11,'applied',%s::jsonb,'{}','{}',now(),now())""",
        (A,AGENT,ident,ident,json.dumps(context)))
    with workspace.cursor() as cur:
        result=tiktok_page(cur,A,CA,'visible-thread',incarnation,['visible-message'])
        assert [row['kind'] for row in result['ai_activity_events']]==['ai_task_created']
        assert tiktok_page(cur,A,CA,'visible-thread',incarnation,['not-visible'])['ai_activity_events']==[]
        assert tiktok_page(cur,A,CB,'visible-thread',incarnation,['visible-message'])['ai_activity_events']==[]


def test_legacy_whatsapp_only_records_a_new_successful_write(workspace,monkeypatch):
    import tenant_ai_agent_native_crm_actions as legacy
    monkeypatch.setattr(legacy,'_connect',lambda:workspace)
    monkeypatch.setattr(legacy,'ensure_schema',lambda _:None)
    job={'tenant_id':A,'provider':'connect','channel_id':CA,'conversation_id':'client'}
    for tool,state,key,result in (
        ('native_create_task','accepted','task',{'id':'synthetic'}),
        ('native_create_task','unknown','uncertain',{}),
        ('native_find_create_deal','accepted','old-deal',{'existing':True}),
        ('native_get_task_status','accepted','read',{}),
    ):
        action=str(uuid4())
        workspace.execute("""INSERT INTO saas_ai_agent_action_runs
            (tenant_id,id,agent_id,event_fingerprint,action_key,action_type,state)
            VALUES(%s,%s,%s,'evt',%s,%s,'running')""",(A,action,AGENT,key,tool))
        legacy._finish(job,action,state,result)
        legacy._finish(job,action,state,result)
    with workspace.cursor() as cur:
        assert [event['kind'] for event in page(cur,A,'connect',CA,'client')['ai_activity_events']]==['ai_task_created']
        assert page(cur,A,'connect',CA,'unrelated')['ai_activity_events']==[]
