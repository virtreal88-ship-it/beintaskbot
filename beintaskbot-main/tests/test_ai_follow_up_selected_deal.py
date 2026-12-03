"""Follow-ups must track the deal explicitly selected from multiple linked deals."""
from uuid import uuid4
import pytest
from test_tenant_support_inbox import database,db
from test_internal_ai_tools import A,AGENT,PROFILE,workspace,runtime,tools,live
from test_ai_existing_deal_selection import setup
from test_ai_crm_tools_sources import configure


@pytest.mark.parametrize('effect',['selected','other','unlink','rights','failed_pin','own_move'])
def test_selected_deal_stage_change_stops_followup_when_multiple_linked(workspace,monkeypatch,effect):
    from tenant_external_dialog_schema import migrate
    from tenant_external_dialog_documents import admit_task_route,_link
    from tenant_ai_tool_source import tiktok_evidence
    from tenant_ai_follow_up_store import execute as save_scenario
    from tenant_crm_native_deals import create_deal
    source=str(uuid4())
    for key,value in {'TIKTOK_PILOT_ENABLED':'1','TIKTOK_PILOT_TENANT_ID':A,'TIKTOK_PILOT_ACCOUNT_ID':source}.items():
        monkeypatch.setenv(key,value)
    with workspace.cursor() as cur: migrate(cur)
    configure(workspace,'tiktok',source)
    setup(workspace)
    workspace.execute("INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id) VALUES(%s,'native:sales','other')",(A,))
    tools.settings(PROFILE,AGENT,{'expected_version':1,'grants':{'deal.assign':'approval','dialog.comment':'approval'}})
    route={'kind':'dialog','provider':'tiktok','channel_id':source,'conversation_id':'followup.multi'}
    request={key:value for key,value in route.items() if key!='kind'};request['lead_id']=0
    proof={**route,'lead_id':0,'peer_id':'peer','source_revision':'generation','confirmed_phone':''}
    history={'work':{'state':'accepted','operator':11,'revision':4},'messages':[{'message':'m1','body':'Synthetic request','outgoing':False}]}
    evidence=tiktok_evidence(PROFILE,route,history,proof)
    one=create_deal(A,'First','native:sales','open',responsible_id=11,actor_id=11,connection=workspace)
    two=create_deal(A,'Second','native:sales','open',responsible_id=11,actor_id=11,connection=workspace)
    with workspace.cursor() as cur:
        origin=admit_task_route(cur,A,11,proof)
        for deal in (one,two): _link(cur,A,11,origin,('deal',str(deal['id'])))
    workspace.commit()
    scenario=str(uuid4())
    config={'name':'Existing deal follow-up','condition':'Client waiting','enabled':True,'steps':[
        {'kind':'deal.assign','delay':1,'unit':'minutes','content':'','parameters':{'responsible_id':33,'target':'existing'}},
        {'kind':'dialog.comment','delay':1,'unit':'minutes','content':'Check the deal'}]}
    if effect=='own_move':
        tools.settings(PROFILE,AGENT,{'expected_version':2,'grants':{'deal.assign':'approval','deal.move':'approval','dialog.comment':'approval'}})
        config['steps'].insert(1,{'kind':'deal.move','delay':1,'unit':'minutes','content':'','parameters':{'stage_id':'other'}})
    save_scenario(PROFILE,AGENT,{'action':'save','id':scenario,'expected_version':0,'config':config})
    sequence=live.execute(PROFILE,{**request,'action':'start','scenario_id':scenario,'scenario_version':1},evidence=evidence)['sequences'][0]['id']
    workspace.execute("UPDATE saas_ai_follow_up_live SET check_at=now(),last_step_at=now()-interval '2 minutes'");workspace.commit()
    live._due_row(workspace,(A,AGENT,sequence,route),evidence=evidence);workspace.commit()
    operation=live.execute(PROFILE,{**request,'action':'list'},evidence=evidence)['sequences'][0]['operation_id']
    choices=runtime.resolve(PROFILE,operation,{'decision':'list_deals'},evidence=evidence)
    if effect=='failed_pin':
        def fail(*args,**kwargs): raise RuntimeError('synthetic binding failure')
        monkeypatch.setattr(live,'record_selected_deal',fail)
        with pytest.raises(RuntimeError,match='synthetic binding failure'):
            runtime.resolve(PROFILE,operation,{'decision':'approve','deal_id':str(two['id']),'selection_token':choices['selection_token']},evidence=evidence)
        assert workspace.execute('SELECT responsible_id FROM saas_crm_native_deals WHERE id=%s',(two['id'],))==[{'responsible_id':11}]
        assert workspace.execute('SELECT state FROM saas_ai_tool_operations WHERE id=%s',(operation,))==[{'state':'pending'}]
        return
    runtime.resolve(PROFILE,operation,{'decision':'approve','deal_id':str(two['id']),'selection_token':choices['selection_token']},evidence=evidence)
    workspace.execute('UPDATE saas_ai_follow_up_live SET check_at=now()');workspace.commit()
    live._due_row(workspace,(A,AGENT,sequence,route),evidence=evidence);workspace.commit()
    if effect=='own_move':
        workspace.execute("UPDATE saas_ai_follow_up_live SET check_at=now(),last_step_at=now()-interval '2 minutes'");workspace.commit()
        live._due_row(workspace,(A,AGENT,sequence,route),evidence=evidence);workspace.commit()
        pending=live.execute(PROFILE,{**request,'action':'list'},evidence=evidence)['sequences'][0]
        assert pending['state']=='active' and pending['tool_id']=='deal.move'
        moved=runtime.resolve(PROFILE,pending['operation_id'],{'decision':'approve'},evidence=evidence)
        assert moved['result']['deal_id']==str(two['id'])
        workspace.execute('UPDATE saas_ai_follow_up_live SET check_at=now()');workspace.commit()
        live._due_row(workspace,(A,AGENT,sequence,route),evidence=evidence);workspace.commit()
        assert live.execute(PROFILE,{**request,'action':'list'},evidence=evidence)['sequences'][0]['state']=='active'
        workspace.execute("UPDATE saas_crm_native_deals SET stage_id='open' WHERE id=%s",(two['id'],))
    elif effect=='rights':
        from tenant_tiktok_source import policy_key
        monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
        workspace.execute("UPDATE saas_tenant_members SET role='admin' WHERE tenant_id=%s AND telegram_id=11",(A,))
        workspace.execute("INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value) VALUES(%s,%s,'{\"employee_ids\":[11]}'::jsonb)",(A,policy_key(source)))
        workspace.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
            VALUES(%s,'members','{"11":{"ai_agents_manage":true,"access_scopes":{"dialogs":{"view":"all","update":"all"},"deals":{"view":"none","update":"all"}}}}'::jsonb)
            ON CONFLICT(tenant_id,policy_key) DO UPDATE SET value=saas_tenant_workflow_policies.value||EXCLUDED.value""",(A,))
    elif effect=='unlink':
        workspace.execute("DELETE FROM saas_external_dialog_documents WHERE tenant_id=%s AND route_id=%s AND kind='deal' AND id=%s",(A,origin,two['id']))
    else:
        workspace.execute("UPDATE saas_crm_native_deals SET stage_id='other' WHERE id=%s",((two if effect=='selected' else one)['id'],))
    workspace.execute("UPDATE saas_ai_follow_up_live SET check_at=now(),last_step_at=now()-interval '2 minutes'");workspace.commit()
    live._due_row(workspace,(A,AGENT,sequence,route),evidence=evidence);workspace.commit()
    if effect=='rights':
        assert workspace.execute('SELECT state,reason FROM saas_ai_follow_up_live WHERE id=%s',(sequence,))==[
            {'state':'stopped','reason':'permission_or_context_changed'}]
        return
    state=live.execute(PROFILE,{**request,'action':'list'},evidence=evidence)['sequences'][0]
    if effect=='other':
        assert state['state']=='active' and state['operation_state']=='pending'
    else:
        assert state['state']=='stopped' and state['reason']=='deal_changed'
