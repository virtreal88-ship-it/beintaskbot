"""The AI action journal keeps the reason even when a rule later changes."""
from test_internal_ai_tools import A, AGENT, PROFILE, ROUTE, REQUEST_ROUTE, grant, live, runtime, schedule, workspace
from test_tenant_support_inbox import database, db
from test_ai_crm_tools_sources import proposals, seed_trigger


def operation(db, ident):
    return db.execute('SELECT actor_id,state,context,result FROM saas_ai_tool_operations WHERE id=%s',(ident,))[0]


def test_semantic_rule_reason_survives_later_edits(workspace):
    grant()
    trigger=seed_trigger(workspace,['crm_create_task'])
    workspace.commit()
    receipt,=proposals(workspace,ROUTE,'m1',trigger)
    applied=runtime.resolve(PROFILE,receipt['id'],{'decision':'approve'})
    workspace.execute("UPDATE saas_ai_agent_triggers SET name='Renamed' WHERE id=%s",(trigger,))
    workspace.commit()
    saved=operation(workspace,receipt['id'])
    assert saved['actor_id']==11 and saved['state']=='applied'
    assert saved['context']['mode']=='approval' and saved['result']==applied['result']
    assert saved['context']['audit_reason']=={'kind':'semantic_trigger','name':'Support request','condition':'Support is requested'}
    assert saved['context']['conversation_id']==ROUTE['conversation_id']


def test_follow_up_reason_is_kept_with_the_approval(workspace):
    grant()
    schedule(workspace)
    live.tick()
    ident=live.execute(PROFILE,{**REQUEST_ROUTE,'action':'list'})['sequences'][0]['operation_id']
    runtime.resolve(PROFILE,ident,{'decision':'approve'})
    saved=operation(workspace,ident)
    assert saved['context']['audit_reason']=={'kind':'follow_up','name':'Review waiting client',
             'condition':'Still waiting for support','step':0}
    assert saved['actor_id']==11 and saved['state']=='applied' and saved['result']['task_id']
