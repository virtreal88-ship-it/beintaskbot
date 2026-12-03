"""Existing deals require a fresh explicit selection on the exact source."""
from uuid import uuid4
import pytest
from tenant_linear_policy import TenantLinearError
from test_tenant_support_inbox import database,db
from test_internal_ai_tools import A,AGENT,PROFILE,ROUTE,workspace,runtime,tools,live
from test_ai_crm_tools_sources import seed_trigger,proposals


def setup(workspace,*,mode='approval'):
    from tenant_crm_native_deals import create_deal
    workspace.execute("INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name) VALUES(%s,33,'manager','Synthetic employee')",(A,))
    workspace.execute("INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,settings) VALUES(%s,'native:sales','{\"provider\":\"beintaskbot\"}')",(A,))
    workspace.execute("INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id) VALUES(%s,'native:sales','open')",(A,))
    tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':{'deal.assign':mode}})
    deal=create_deal(A,'Existing deal','native:sales','open',responsible_id=11,channel_id=ROUTE['channel_id'],
                     conversation_id=ROUTE['conversation_id'],actor_id=11,connection=workspace)
    trigger=seed_trigger(workspace,['crm_assign_deal'],native_responsible_id=33,crm_deal_target='existing')
    workspace.commit()
    return str(deal['id']),trigger


def selection(workspace,trigger):
    op,=proposals(workspace,ROUTE,'m1',trigger)
    assert op['requires_deal_selection'] is True
    choices=runtime.resolve(PROFILE,op['id'],{'decision':'list_deals'})
    return op,choices


def test_connect_requires_explicit_fresh_selection_and_is_idempotent(workspace):
    deal,trigger=setup(workspace)
    op,choices=selection(workspace,trigger)
    assert choices['state']=='selection_required' and [d['id'] for d in choices['deals']]==[deal]
    with pytest.raises(TenantLinearError,match='ai_tool_deal_selection_required'):
        runtime.resolve(PROFILE,op['id'],{'decision':'approve'})
    with pytest.raises(TenantLinearError,match='ai_tool_deal_selection_changed'):
        runtime.resolve(PROFILE,op['id'],{'decision':'approve','deal_id':str(uuid4()),'selection_token':choices['selection_token']})
    data={'decision':'approve','deal_id':deal,'selection_token':choices['selection_token']}
    result=runtime.resolve(PROFILE,op['id'],data)
    assert result['state']=='applied' and result['result']['deal_id']==deal
    assert runtime.resolve(PROFILE,op['id'],data)==result
    assert workspace.execute('SELECT responsible_id FROM saas_crm_native_deals')==[{'responsible_id':33}]


def test_changed_deal_invalidates_selection(workspace):
    deal,trigger=setup(workspace)
    op,choices=selection(workspace,trigger)
    workspace.execute("UPDATE saas_crm_native_deals SET title='Changed',updated_at=clock_timestamp() WHERE id=%s",(deal,));workspace.commit()
    with pytest.raises(TenantLinearError,match='ai_tool_deal_selection_changed'):
        runtime.resolve(PROFILE,op['id'],{'decision':'approve','deal_id':deal,'selection_token':choices['selection_token']})
    assert workspace.execute('SELECT responsible_id FROM saas_crm_native_deals')==[{'responsible_id':11}]


def test_auto_mode_never_reserves_standalone_assignment(workspace):
    _,trigger=setup(workspace,mode='automatic')
    with workspace.cursor() as cur:
        assert runtime.prepare(cur,A,11,AGENT,ROUTE,'m1') is None
    assert workspace.execute('SELECT count(*) AS n FROM saas_ai_tool_operations')[0]['n']==0


def test_tiktok_selection_is_exact_to_source_and_detects_other_deal_change(workspace,monkeypatch):
    from tenant_external_dialog_schema import migrate
    from tenant_external_dialog_documents import admit_task_route,_link
    from tenant_ai_tool_source import tiktok_evidence
    from tenant_crm_native_deals import create_deal
    from test_ai_crm_tools_sources import configure
    source=str(uuid4())
    for key,value in {'TIKTOK_PILOT_ENABLED':'1','TIKTOK_PILOT_TENANT_ID':A,'TIKTOK_PILOT_ACCOUNT_ID':source}.items():
        monkeypatch.setenv(key,value)
    with workspace.cursor() as cur: migrate(cur)
    configure(workspace,'tiktok',source)
    _,trigger=setup(workspace)
    route={'kind':'dialog','provider':'tiktok','channel_id':source,'conversation_id':'sales.thread'}
    proof={**route,'lead_id':0,'peer_id':'peer','source_revision':'generation-1','confirmed_phone':''}
    history={'work':{'state':'accepted','operator':11,'revision':4},'messages':[{'message':'t1','body':'Need a manager','outgoing':False}]}
    evidence=tiktok_evidence(PROFILE,route,history,proof)
    one=create_deal(A,'First','native:sales','open',responsible_id=11,actor_id=11,connection=workspace)
    two=create_deal(A,'Second','native:sales','open',responsible_id=11,actor_id=11,connection=workspace)
    with workspace.cursor() as cur:
        route_id=admit_task_route(cur,A,11,proof)
        _link(cur,A,11,route_id,('deal',str(one['id'])))
        _link(cur,A,11,route_id,('deal',str(two['id'])))
    workspace.commit()
    op,=proposals(workspace,route,'t1',trigger,evidence)
    choices=runtime.resolve(PROFILE,op['id'],{'decision':'list_deals'},evidence=evidence)
    assert {d['id'] for d in choices['deals']}=={str(one['id']),str(two['id'])}
    changed={**evidence,'proof':{**proof,'source_revision':'generation-2'}}
    with pytest.raises(TenantLinearError):
        runtime.resolve(PROFILE,op['id'],{'decision':'approve','deal_id':str(one['id']),'selection_token':choices['selection_token']},evidence=changed)
    newer={**evidence,'message':{**evidence['message'],'id':'t2','external':'t2'}}
    with pytest.raises(TenantLinearError,match='ai_tool_context_changed'):
        runtime.resolve(PROFILE,op['id'],{'decision':'approve','deal_id':str(one['id']),'selection_token':choices['selection_token']},evidence=newer)
    result=runtime.resolve(PROFILE,op['id'],{'decision':'approve','deal_id':str(two['id']),'selection_token':choices['selection_token']},evidence=evidence)
    assert result['result']['deal_id']==str(two['id'])
    rows=workspace.execute('SELECT id::text,responsible_id FROM saas_crm_native_deals WHERE id IN (%s,%s)',(one['id'],two['id']))
    assert {row['id']:row['responsible_id'] for row in rows}=={str(one['id']):11,str(two['id']):33}


def test_follow_up_uses_same_selection_contract(workspace):
    from tenant_ai_follow_up_store import execute as save_scenario
    deal,_=setup(workspace)
    scenario=str(uuid4())
    config={'name':'Follow up','condition':'Needs manager','enabled':True,'steps':[
        {'kind':'deal.assign','delay':1,'unit':'minutes','content':'','parameters':{'responsible_id':33,'target':'existing'}}]}
    save_scenario(PROFILE,AGENT,{'action':'save','id':scenario,'expected_version':0,'config':config})
    route={key:value for key,value in ROUTE.items() if key!='kind'}
    live.execute(PROFILE,{**route,'action':'start','scenario_id':scenario,'scenario_version':1})
    workspace.execute("UPDATE saas_ai_follow_up_live SET check_at=now(),last_step_at=now()-interval '2 minutes'");workspace.commit()
    live.tick()
    state=live.execute(PROFILE,{**route,'action':'list'})['sequences'][0]
    assert state['requires_deal_selection'] is True
    choices=runtime.resolve(PROFILE,state['operation_id'],{'decision':'list_deals'})
    result=runtime.resolve(PROFILE,state['operation_id'],{'decision':'approve','deal_id':deal,'selection_token':choices['selection_token']})
    assert result['result']['deal_id']==deal


def test_explicit_mode_and_approval_are_required_for_trigger_and_followup(workspace):
    from tenant_ai_follow_up_policy import scenario
    _,trigger=setup(workspace)
    with workspace.cursor() as cur:
        with pytest.raises(TenantLinearError,match='ai_tool_previous_document_required'):
            tools.require_trigger_grants(cur,A,AGENT,['crm_assign_deal'])
        tools.require_trigger_grants(cur,A,AGENT,['crm_assign_deal'],{'crm_deal_target':'existing'})
    step={'kind':'deal.assign','delay':1,'unit':'minutes','content':'','parameters':{'responsible_id':33}}
    config={'name':'Follow up','condition':'Needs manager','enabled':True,'steps':[step]}
    with pytest.raises(TenantLinearError,match='ai_tool_previous_document_required'):
        scenario(config)
    assert scenario({**config,'steps':[{**step,'parameters':{'responsible_id':33,'target':'existing'}}]})
    with pytest.raises(TenantLinearError,match='invalid_follow_up_step'):
        scenario({**config,'steps':[{'kind':'deal.create','delay':1,'unit':'minutes','content':'','parameters':{'title':'x','pipeline_id':'p','stage_id':'s'}},
            {**step,'parameters':{'responsible_id':33,'target':'existing'}}]})


def test_http_selection_and_confirmation_use_authenticated_session(workspace):
    import asyncio,logging
    from aiohttp import web
    from aiohttp.test_utils import TestClient,TestServer
    from tenant_ai_agents_api import handler
    deal,trigger=setup(workspace)
    op,=proposals(workspace,ROUTE,'m1',trigger)
    async def flow():
        app=web.Application()
        app.router.add_post('/operations/{operation_id}',handler(lambda _:PROFILE,'https://crm.test',logging.getLogger(__name__),'tool_operation'))
        async with TestClient(TestServer(app)) as client:
            path='/operations/'+op['id']
            auth={'expected_tenant_id':A,'expected_user_id':11}
            wrong=await client.post(path,json={**auth,'decision':'list_deals'},headers={'Origin':'https://wrong.test'})
            assert wrong.status==403
            listed=await client.post(path,json={**auth,'decision':'list_deals'},headers={'Origin':'https://crm.test'})
            assert listed.status==200
            choices=(await listed.json())['result']
            assert [item['id'] for item in choices['deals']]==[deal]
            response=await client.post(path,json={**auth,'decision':'approve','deal_id':deal,
                'selection_token':choices['selection_token']},headers={'Origin':'https://crm.test'})
            assert response.status==200 and (await response.json())['result']['result']['deal_id']==deal
    asyncio.run(flow())


def test_trigger_policy_preserves_explicit_target(workspace):
    from tenant_ai_agents_policy import trigger as validate
    data={'name':'Assign','trigger_type':'phrase','condition':{'semantic':{'text':'Needs manager'},
        'native_responsible_id':33,'crm_deal_target':'existing'},'actions':['crm_assign_deal'],'enabled':True}
    assert validate(data,creating=True)['condition']['crm_deal_target']=='existing'


def test_other_employee_cannot_list_or_confirm_operation(workspace):
    deal,trigger=setup(workspace)
    op,choices=selection(workspace,trigger)
    other={'tenant_id':A,'telegram_id':33}
    for data in ({'decision':'list_deals'}, {'decision':'approve','deal_id':deal,'selection_token':choices['selection_token']}):
        with pytest.raises(TenantLinearError,match='ai_tool_operation_unavailable'):
            runtime.resolve(other,op['id'],data)
    assert workspace.execute('SELECT responsible_id FROM saas_crm_native_deals')==[{'responsible_id':11}]


def test_revoked_deal_rights_block_prior_selection(workspace,monkeypatch):
    deal,trigger=setup(workspace)
    op,choices=selection(workspace,trigger)
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
    workspace.execute("UPDATE saas_tenant_members SET role='operator' WHERE tenant_id=%s AND telegram_id=11",(A,))
    workspace.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
        VALUES(%s,'members','{"11":{"access_scopes":{"dialogs":{"view":"all","update":"all"},"deals":{"view":"all","update":"none"}}}}'::jsonb)
        ON CONFLICT(tenant_id,policy_key) DO UPDATE SET value=saas_tenant_workflow_policies.value||EXCLUDED.value""",(A,))
    workspace.commit()
    with pytest.raises(TenantLinearError):
        runtime.resolve(PROFILE,op['id'],{'decision':'approve','deal_id':deal,'selection_token':choices['selection_token']})
    assert workspace.execute('SELECT responsible_id FROM saas_crm_native_deals')==[{'responsible_id':11}]


def test_cannot_list_deals_without_independent_read_permission(workspace,monkeypatch):
    _,trigger=setup(workspace)
    op,=proposals(workspace,ROUTE,'m1',trigger)
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
    workspace.execute("UPDATE saas_tenant_members SET role='operator' WHERE tenant_id=%s AND telegram_id=11",(A,))
    workspace.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
        VALUES(%s,'members','{"11":{"access_scopes":{"dialogs":{"view":"all","update":"all"},"deals":{"view":"none","update":"all"}}}}'::jsonb)
        ON CONFLICT(tenant_id,policy_key) DO UPDATE SET value=saas_tenant_workflow_policies.value||EXCLUDED.value""",(A,))
    workspace.commit()
    with pytest.raises(TenantLinearError) as error:
        runtime.resolve(PROFILE,op['id'],{'decision':'list_deals'})
    assert error.value.status in (403,404)
