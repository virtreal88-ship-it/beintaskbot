"""TikTok follow-ups respect changes to the exact linked native deal."""
from uuid import uuid4
import pytest
from test_tenant_support_inbox import database,db
from test_internal_ai_tools import A,AGENT,PROFILE,workspace,runtime,tools,live
from test_ai_crm_tools_sources import configure


@pytest.mark.parametrize("external_change",[False,True,'replacement'])
def test_tiktok_follow_up_tracks_exact_linked_deal(workspace,monkeypatch,external_change):
    from tenant_external_dialog_schema import migrate
    from tenant_ai_tool_source import tiktok_evidence
    from tenant_ai_follow_up_store import execute as save_scenario
    source=str(uuid4())
    for key,value in {'TIKTOK_PILOT_ENABLED':'1','TIKTOK_PILOT_TENANT_ID':A,'TIKTOK_PILOT_ACCOUNT_ID':source}.items():
        monkeypatch.setenv(key,value)
    with workspace.cursor() as cur:migrate(cur)
    configure(workspace,'tiktok',source)
    workspace.execute("INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,settings) VALUES(%s,'native:sales','{\"provider\":\"beintaskbot\"}')",(A,))
    workspace.execute("INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id) VALUES(%s,'native:sales','open'),(%s,'native:sales','qualified'),(%s,'native:sales','other')",(A,A,A))
    tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':{'deal.create':'approval','deal.move':'approval'}})
    scenario=str(uuid4())
    config={'name':'Synthetic TikTok follow-up','condition':'Client waits','enabled':True,'steps':[
        {'kind':'deal.create','delay':1,'unit':'minutes','content':'','parameters':{'title':'Synthetic deal','pipeline_id':'native:sales','stage_id':'open'}},
        {'kind':'deal.move','delay':1,'unit':'minutes','content':'','parameters':{'stage_id':'qualified'}}]}
    save_scenario(PROFILE,AGENT,{'action':'save','id':scenario,'expected_version':0,'config':config})
    route={'kind':'dialog','provider':'tiktok','channel_id':source,'conversation_id':'sales.thread'}
    request={key:value for key,value in route.items() if key!='kind'};request['lead_id']=0
    proof={**route,'lead_id':0,'peer_id':'synthetic-peer','source_revision':'synthetic-generation','confirmed_phone':''}
    history={'work':{'state':'accepted','operator':11,'revision':4},'messages':[{'message':'m1','body':'Synthetic request','outgoing':False}]}
    evidence=tiktok_evidence(PROFILE,route,history,proof)
    sequence=live.execute(PROFILE,{**request,'action':'start','scenario_id':scenario,'scenario_version':1},evidence=evidence)['sequences'][0]['id']
    workspace.execute("UPDATE saas_ai_follow_up_live SET check_at=now(),last_step_at=now()-interval '2 minutes'")
    workspace.commit()
    live._due_row(workspace,(A,AGENT,sequence,route),evidence=evidence);workspace.commit()
    first=live.execute(PROFILE,{**request,'action':'list'},evidence=evidence)['sequences'][0]
    result=runtime.resolve(PROFILE,first['operation_id'],{'decision':'approve'},evidence=evidence)
    with workspace.cursor() as cur:
        visible=runtime._facts(cur,A,route,evidence,actor=11)
        assert visible['deal_id']==result['result']['deal_id'] and visible['stage']=='open'
        other={**evidence,'proof':{**proof,'source_revision':'other-generation'}}
        assert runtime._facts(cur,A,route,other,actor=11)['deal_id'] is None
    if not external_change:
        from tenant_crm_native_deals import create_deal
        from tenant_external_dialog_documents import _link
        second=create_deal(A,'Another deal','native:sales','open',responsible_id=11,
                           actor_id=11,connection=workspace)
        with workspace.cursor() as cur:
            cur.execute("SELECT route_id FROM saas_external_dialog_documents WHERE tenant_id=%s AND id=%s AND kind='deal'",(A,result['result']['deal_id']))
            route_id=cur.fetchone()['route_id']
            _link(cur,A,11,route_id,('deal',str(second['id'])))
        workspace.commit()
        with workspace.cursor() as cur:
            ambiguous=runtime._facts(cur,A,route,evidence,actor=11)
            assert ambiguous['deal_id'] is None and ambiguous['stage']==''
        workspace.execute("DELETE FROM saas_external_dialog_documents WHERE tenant_id=%s AND id=%s AND kind='deal'",(A,str(second['id'])))
        workspace.execute('UPDATE saas_crm_native_deals SET archived_at=now() WHERE tenant_id=%s AND id=%s',(A,str(second['id'])))
        workspace.commit()
    if external_change:
        from tenant_tiktok_source import policy_key
        monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
        workspace.execute("INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,permissions) VALUES(%s,33,'operator','[\"dialogs\"]'::jsonb)",(A,))
        workspace.execute("INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value) VALUES(%s,%s,'{\"employee_ids\":[33]}'::jsonb)",(A,policy_key(source)))
        workspace.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
            VALUES(%s,'members','{\"33\":{\"access_scopes\":{\"dialogs\":{\"view\":\"all\"},\"deals\":{\"view\":\"none\"}}}}'::jsonb)
            ON CONFLICT(tenant_id,policy_key) DO UPDATE SET value=saas_tenant_workflow_policies.value||EXCLUDED.value""",(A,))
        workspace.commit()
        with workspace.cursor() as cur:
            hidden=runtime._facts(cur,A,route,evidence,actor=33)
            assert hidden['deal_id'] is None and hidden['stage']==''
        monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','false')
    workspace.execute('UPDATE saas_ai_follow_up_live SET check_at=now()');workspace.commit()
    live._due_row(workspace,(A,AGENT,sequence,route),evidence=evidence);workspace.commit()
    if external_change is True:
        workspace.execute("UPDATE saas_crm_native_deals SET stage_id='other' WHERE tenant_id=%s AND id=%s",(A,result['result']['deal_id']))
    elif external_change=='replacement':
        from tenant_crm_native_deals import create_deal
        from tenant_external_dialog_documents import _link
        replacement=create_deal(A,'Replacement deal','native:sales','open',responsible_id=11,
                                actor_id=11,connection=workspace)
        with workspace.cursor() as cur:
            cur.execute("SELECT route_id FROM saas_external_dialog_documents WHERE tenant_id=%s AND id=%s AND kind='deal'",(A,result['result']['deal_id']))
            route_id=cur.fetchone()['route_id']
            cur.execute("DELETE FROM saas_external_dialog_documents WHERE tenant_id=%s AND id=%s AND kind='deal'",(A,result['result']['deal_id']))
            _link(cur,A,11,route_id,('deal',str(replacement['id'])))
    workspace.execute("UPDATE saas_ai_follow_up_live SET check_at=now(),last_step_at=now()-interval '2 minutes'")
    workspace.commit()
    live._due_row(workspace,(A,AGENT,sequence,route),evidence=evidence);workspace.commit()
    state=live.execute(PROFILE,{**request,'action':'list'},evidence=evidence)['sequences'][0]
    if external_change:
        assert state['state']=='stopped' and state['reason']=='deal_changed'
        expected='other' if external_change is True else 'open'
        assert workspace.execute('SELECT stage_id FROM saas_crm_native_deals WHERE tenant_id=%s AND id=%s',(A,result['result']['deal_id']))==[{'stage_id':expected}]
    else:
        assert state['state']=='active' and state['operation_state']=='pending'
        moved=runtime.resolve(PROFILE,state['operation_id'],{'decision':'approve'},evidence=evidence)
        assert moved['result']['deal_id']==result['result']['deal_id']
        workspace.execute('UPDATE saas_ai_follow_up_live SET check_at=now()');workspace.commit()
        live._due_row(workspace,(A,AGENT,sequence,route),evidence=evidence);workspace.commit()
        assert live.execute(PROFILE,{**request,'action':'list'},evidence=evidence)['sequences'][0]['state']=='complete'
        assert workspace.execute('SELECT stage_id FROM saas_crm_native_deals WHERE archived_at IS NULL')==[{'stage_id':'qualified'}]
