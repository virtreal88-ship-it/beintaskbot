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
