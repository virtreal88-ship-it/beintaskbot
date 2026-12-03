"""Scoped deal assignment uses the previous confirmed native CRM document."""
from uuid import uuid4
import pytest

from tenant_linear_policy import TenantLinearError
from test_tenant_support_inbox import database,db
from test_internal_ai_tools import A,AGENT,PROFILE,ROUTE,workspace,runtime,tools
from test_ai_crm_tools_sources import configure,seed_trigger,proposals


def setup(workspace,responsible=33):
    workspace.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name)
        VALUES(%s,33,'manager','Synthetic employee')""",(A,))
    workspace.execute("""INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,settings)
        VALUES(%s,'native:sales','{\"provider\":\"beintaskbot\"}')""",(A,))
    workspace.execute("""INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id)
        VALUES(%s,'native:sales','open')""",(A,))
    tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':{'deal.create':'approval','deal.assign':'approval'}})
    trigger=seed_trigger(workspace,['crm_create_deal','crm_assign_deal'],native_deal_title='Synthetic deal',
        native_pipeline_id='native:sales',native_stage_id='open',native_responsible_id=responsible)
    workspace.commit()
    return trigger


def test_whatsapp_deal_assignment_follows_confirmed_create(workspace):
    trigger=setup(workspace)
    create,assign=proposals(workspace,ROUTE,'m1',trigger)
    with pytest.raises(TenantLinearError,match='ai_tool_previous_step_required'):
        runtime.resolve(PROFILE,assign['id'],{'decision':'approve'})
    first=runtime.resolve(PROFILE,create['id'],{'decision':'approve'})
    second=runtime.resolve(PROFILE,assign['id'],{'decision':'approve'})
    assert second['result']['deal_id']==first['result']['deal_id']
    assert runtime.resolve(PROFILE,assign['id'],{'decision':'approve'})==second
    saved=workspace.execute('SELECT title,pipeline_id,stage_id,responsible_id,channel_id::text,conversation_id FROM saas_crm_native_deals')[0]
    assert saved=={'title':'Synthetic deal','pipeline_id':'native:sales','stage_id':'open',
                   'responsible_id':33,'channel_id':ROUTE['channel_id'],'conversation_id':'client'}


def test_assignment_rejects_employee_from_another_tenant(workspace):
    trigger=setup(workspace,responsible=22)
    create,assign=proposals(workspace,ROUTE,'m1',trigger)
    runtime.resolve(PROFILE,create['id'],{'decision':'approve'})
    with pytest.raises(TenantLinearError):
        runtime.resolve(PROFILE,assign['id'],{'decision':'approve'})
    assert workspace.execute('SELECT responsible_id FROM saas_crm_native_deals')==[{'responsible_id':11}]


def test_revoked_assignment_grant_leaves_the_deal_unchanged(workspace):
    trigger=setup(workspace)
    create,assign=proposals(workspace,ROUTE,'m1',trigger)
    runtime.resolve(PROFILE,create['id'],{'decision':'approve'})
    tools.settings(PROFILE,AGENT,{'expected_version':1,'grants':{'deal.create':'approval','deal.assign':'denied'}})
    with pytest.raises(TenantLinearError):
        runtime.resolve(PROFILE,assign['id'],{'decision':'approve'})
    assert workspace.execute('SELECT responsible_id FROM saas_crm_native_deals')==[{'responsible_id':11}]


def test_tiktok_deal_assignment_uses_attested_source(workspace,monkeypatch):
    from tenant_external_dialog_schema import migrate
    from tenant_ai_tool_source import tiktok_evidence
    source=str(uuid4())
    for key,value in {'TIKTOK_PILOT_ENABLED':'1','TIKTOK_PILOT_TENANT_ID':A,'TIKTOK_PILOT_ACCOUNT_ID':source}.items():
        monkeypatch.setenv(key,value)
    with workspace.cursor() as cur: migrate(cur)
    configure(workspace,'tiktok',source)
    trigger=setup(workspace)
    route={'kind':'dialog','provider':'tiktok','channel_id':source,'conversation_id':'sales.thread'}
    proof={**route,'lead_id':0,'peer_id':'synthetic-peer','source_revision':'synthetic-generation','confirmed_phone':''}
    history={'work':{'state':'accepted','operator':11,'revision':4},
             'messages':[{'message':'sales1','body':'Synthetic sales request','outgoing':False}]}
    evidence=tiktok_evidence(PROFILE,route,history,proof)
    create,assign=proposals(workspace,route,'sales1',trigger,evidence)
    first=runtime.resolve(PROFILE,create['id'],{'decision':'approve'},evidence=evidence)
    assert runtime.resolve(PROFILE,assign['id'],{'decision':'approve'},evidence=evidence)['result']['deal_id']==first['result']['deal_id']
    assert workspace.execute('SELECT responsible_id FROM saas_crm_native_deals')==[{'responsible_id':33}]
    assert workspace.execute("SELECT kind FROM saas_external_dialog_documents WHERE tenant_id=%s",(A,))==[{'kind':'deal'}]


def test_follow_up_assigns_the_deal_created_by_its_previous_step(workspace):
    from tenant_ai_follow_up_store import execute as save_scenario
    from test_internal_ai_tools import live
    workspace.execute("INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name) VALUES(%s,33,'manager','Synthetic employee')",(A,))
    workspace.execute("INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,settings) VALUES(%s,'native:sales','{\"provider\":\"beintaskbot\"}')",(A,))
    workspace.execute("INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id) VALUES(%s,'native:sales','open')",(A,))
    tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':{'deal.create':'approval','deal.assign':'approval'}})
    scenario=str(uuid4())
    config={'name':'Sales follow-up','condition':'Client is waiting','enabled':True,'steps':[
        {'kind':'deal.create','delay':1,'unit':'minutes','content':'',
         'parameters':{'title':'Synthetic deal','pipeline_id':'native:sales','stage_id':'open'}},
        {'kind':'deal.assign','delay':1,'unit':'minutes','content':'','parameters':{'responsible_id':33}},
    ]}
    save_scenario(PROFILE,AGENT,{'action':'save','id':scenario,'expected_version':0,'config':config})
    route={key:value for key,value in ROUTE.items() if key!='kind'}
    live.execute(PROFILE,{**route,'action':'start','scenario_id':scenario,'scenario_version':1})
    for tool in ('deal.create','deal.assign'):
        workspace.execute("UPDATE saas_ai_follow_up_live SET check_at=now(),last_step_at=now()-interval '2 minutes'")
        workspace.commit()
        live.tick()
        state=live.execute(PROFILE,{**route,'action':'list'})['sequences'][0]
        assert state['tool_id']==tool and state['operation_state']=='pending'
        assert runtime.resolve(PROFILE,state['operation_id'],{'decision':'approve'})['state']=='applied'
        workspace.execute("UPDATE saas_ai_follow_up_live SET check_at=now()")
        workspace.commit()
        live.tick()
    assert live.execute(PROFILE,{**route,'action':'list'})['sequences'][0]['state']=='complete'
    assert workspace.execute('SELECT responsible_id FROM saas_crm_native_deals')==[{'responsible_id':33}]


def test_failed_journal_write_rolls_back_the_deal_assignment(workspace,monkeypatch):
    trigger=setup(workspace)
    create,assign=proposals(workspace,ROUTE,'m1',trigger)
    runtime.resolve(PROFILE,create['id'],{'decision':'approve'})
    def fail(*args,**kwargs):
        raise RuntimeError('synthetic journal failure')
    monkeypatch.setattr(runtime,'_finish',fail)
    with pytest.raises(RuntimeError,match='synthetic journal failure'):
        runtime.resolve(PROFILE,assign['id'],{'decision':'approve'})
    assert workspace.execute('SELECT responsible_id FROM saas_crm_native_deals')==[{'responsible_id':11}]
    assert workspace.execute('SELECT state FROM saas_ai_tool_operations WHERE id=%s',(assign['id'],))==[{'state':'pending'}]


def test_lost_employee_permission_blocks_assignment(workspace):
    trigger=setup(workspace)
    create,assign=proposals(workspace,ROUTE,'m1',trigger)
    runtime.resolve(PROFILE,create['id'],{'decision':'approve'})
    workspace.execute("UPDATE saas_tenant_members SET role='worker' WHERE tenant_id=%s AND telegram_id=11",(A,))
    workspace.commit()
    with pytest.raises(TenantLinearError):
        runtime.resolve(PROFILE,assign['id'],{'decision':'approve'})
    assert workspace.execute('SELECT responsible_id FROM saas_crm_native_deals')==[{'responsible_id':11}]


def test_assignment_after_stage_change_keeps_the_same_confirmed_deal(workspace):
    old=setup(workspace)
    workspace.execute('UPDATE saas_ai_agent_triggers SET enabled=FALSE WHERE id=%s',(old,))
    workspace.execute("INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id) VALUES(%s,'native:sales','qualified')",(A,))
    tools.settings(PROFILE,AGENT,{'expected_version':1,'grants':{'deal.create':'approval','deal.move':'approval','deal.assign':'approval'}})
    trigger=seed_trigger(workspace,['crm_create_deal','crm_move_deal','crm_assign_deal'],
        native_deal_title='Synthetic deal',native_pipeline_id='native:sales',native_stage_id='open',
        crm_deal_stage_id='qualified',native_responsible_id=33)
    workspace.commit()
    operations=proposals(workspace,ROUTE,'m1',trigger)
    assert len(operations)==3
    ids=[runtime.resolve(PROFILE,op['id'],{'decision':'approve'})['result']['deal_id'] for op in operations]
    assert len(set(ids))==1
    assert workspace.execute('SELECT stage_id,responsible_id FROM saas_crm_native_deals')==[
        {'stage_id':'qualified','responsible_id':33}]
