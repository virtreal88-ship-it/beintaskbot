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


@pytest.mark.parametrize('change',[None,'legacy','late_seen','newer','changed_generation','reassigned'])
def test_tiktok_sales_callback_requires_exact_source_and_internal_staff_approval(workspace,monkeypatch,change):
    from datetime import datetime,timezone
    from tenant_external_dialog_schema import migrate
    from tenant_ai_follow_up_store import execute as save_scenario
    from tenant_tiktok_sales_evidence import validate
    from tenant_crm_native_tasks import set_task_state
    from tenant_linear_policy import TenantLinearError
    from test_sales_outcome import create
    source=str(uuid4())
    for key,value in {'TIKTOK_PILOT_ENABLED':'1','TIKTOK_PILOT_TENANT_ID':A,'TIKTOK_PILOT_ACCOUNT_ID':source}.items():
        monkeypatch.setenv(key,value)
    with workspace.cursor() as cur:migrate(cur)
    configure(workspace,'tiktok',source)
    tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':{'task.create':'automatic'}})
    scenario=str(uuid4())
    save_scenario(PROFILE,AGENT,{'action':'save','id':scenario,'expected_version':0,'config':{
        'name':'Retry TikTok call','condition':'No answer','enabled':True,'sales_event':'no_answer',
        'message_limit':0,'steps':[{'kind':'task.create','delay':1,'unit':'minutes','content':'Call back'}]}})
    route={'provider':'tiktok','channel_id':source,'conversation_id':'sales.thread','lead_id':0}
    past=int(datetime.now(timezone.utc).timestamp()*1_000_000)-30_000_000
    wire={'thread':'sales.thread','peer':'synthetic-peer','generation':'a'*32,'operator':'11',
          'revision':4,'incoming_id':'m1','incoming_us':past,'first_seen_us':past+1,'digest':'b'*64}
    if change=='late_seen':
        wire['first_seen_us']=past+60_000_000
    evidence=validate(PROFILE,route,wire)
    task=create(workspace,sales=True)
    origin={k:v for k,v in route.items() if k!='lead_id'}|{'kind':'dialog'}
    if change!='legacy':
        origin['source_revision']=evidence['proof']['source_revision']
    workspace.execute("UPDATE saas_crm_native_tasks SET origin=%s::jsonb WHERE id=%s",(runtime._json(origin),task))
    workspace.commit()
    set_task_state(A,task,'completed',actor_id=11,sales_outcome='no_answer')
    cmd={**route,'action':'start_sales','task_id':task,'scenario_id':scenario,'scenario_version':1}
    if change in ('legacy','late_seen'):
        with pytest.raises(TenantLinearError):
            live.execute(PROFILE,cmd,evidence=evidence)
        assert workspace.execute("SELECT id FROM saas_ai_follow_up_live")==[]
        return
    first=live.execute(PROFILE,cmd,evidence=evidence)['sales_sequence']
    assert live.execute(PROFILE,cmd,evidence=evidence)['sales_sequence']==first
    workspace.execute("UPDATE saas_ai_follow_up_live SET check_at=now(),last_step_at=now()-interval '2 minutes'")
    workspace.commit()
    context=workspace.execute("SELECT context FROM saas_ai_follow_up_live")[0]['context']
    live._due_row(workspace,(A,AGENT,first['id'],context),evidence=evidence)
    workspace.commit()
    state=live.execute(PROFILE,{**route,'action':'list_sales','task_id':task},evidence=evidence)['sales_sequence']
    approval=state['approval_id']
    if change:
        updates={'newer':{'incoming_id':'m2'},'changed_generation':{'generation':'c'*32},'reassigned':{'revision':5}}
        fresh=validate(PROFILE,route,{**wire,**updates[change]})
        with pytest.raises(TenantLinearError):
            runtime.resolve(PROFILE,approval,{'decision':'approve'},evidence=fresh)
        assert len(workspace.execute("SELECT id FROM saas_crm_native_tasks"))==1
    else:
        applied=runtime.resolve(PROFILE,approval,{'decision':'approve'},evidence=evidence)
        assert applied['state']=='applied'
        assert runtime.resolve(PROFILE,approval,{'decision':'approve'},evidence=evidence)==applied
        assert len(workspace.execute("SELECT id FROM saas_crm_native_tasks"))==2


def test_new_tiktok_sales_task_pins_server_route_without_rewriting_legacy_rows(workspace,monkeypatch):
    from tenant_external_dialog_schema import migrate
    from tenant_tiktok_sales_evidence import validate
    from tenant_crm_native_tasks import create_task,NativeTaskAccessError
    source=str(uuid4())
    for key,value in {'TIKTOK_PILOT_ENABLED':'1','TIKTOK_PILOT_TENANT_ID':A,'TIKTOK_PILOT_ACCOUNT_ID':source}.items():
        monkeypatch.setenv(key,value)
    with workspace.cursor() as cur:migrate(cur)
    configure(workspace,'tiktok',source)
    origin={'kind':'dialog','provider':'tiktok','channel_id':source,'conversation_id':'sales.thread'}
    wire={'thread':'sales.thread','peer':'synthetic-peer','generation':'a'*32,'operator':'11','revision':4,
          'incoming_id':'m1','incoming_us':100,'first_seen_us':101,'digest':'b'*64}
    proof=validate(PROFILE,{**origin,'lead_id':0},wire)['proof']
    args={'created_by':11,'actor_id':11,'origin':origin,'route_proof':proof,
          'connection':workspace,'idempotency_key':str(uuid4()),
          'sales':{'request_message_id':'m1','rule_id':str(uuid4()),'product':'POS',
                   'business_type':'store','contact_request':'callback','phone':'','phone_state':'missing'}}
    result=create_task(A,None,'Callback',11,**args)
    assert result['origin']['source_revision']==proof['source_revision']
    assert create_task(A,None,'Callback',11,**args)['id']==result['id']
    with pytest.raises(NativeTaskAccessError):
        create_task(A,None,'Callback',11,**{**args,'route_proof':None,
            'origin':{**origin,'source_revision':proof['source_revision']}})
    assert len(workspace.execute("SELECT id FROM saas_crm_native_tasks"))==1
