"""Priority TikTok support creation and duplicate safety on a verified source."""
from uuid import uuid4
import pytest

from tenant_linear_policy import TenantLinearError
from test_tenant_support_inbox import database,db
from test_internal_ai_tools import A,AGENT,PROFILE,workspace,runtime,tools
from test_ai_crm_tools_sources import configure,seed_trigger,proposals


def setup_case(workspace,monkeypatch):
    from tenant_external_dialog_schema import migrate
    from tenant_ai_tool_source import tiktok_evidence
    source=str(uuid4())
    for key,value in {'TIKTOK_PILOT_ENABLED':'1','TIKTOK_PILOT_TENANT_ID':A,'TIKTOK_PILOT_ACCOUNT_ID':source}.items():
        monkeypatch.setenv(key,value)
    with workspace.cursor() as cur: migrate(cur)
    configure(workspace,'tiktok',source)
    tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':{'case.create':'approval'}})
    fields={'crm_case_title':'Synthetic support issue','crm_case_description':'Device needs support',
            'crm_case_steps':'Review the device'}
    trigger=seed_trigger(workspace,['crm_create_case'],**fields)
    workspace.commit()
    route={'kind':'dialog','provider':'tiktok','channel_id':source,'conversation_id':'support.thread'}
    proof={**route,'lead_id':0,'peer_id':'synthetic-peer','source_revision':'synthetic-generation','confirmed_phone':''}
    history={'work':{'state':'accepted','operator':11,'revision':4},
             'messages':[{'message':'support1','body':'Synthetic support request','outgoing':False}]}
    evidence=tiktok_evidence(PROFILE,route,history,proof)
    return route,proof,evidence,fields,trigger


def test_tiktok_case_is_linked_to_exact_attested_route_and_idempotent(workspace,monkeypatch):
    route,proof,evidence,fields,trigger=setup_case(workspace,monkeypatch)
    op,=proposals(workspace,route,'support1',trigger,evidence)
    result=runtime.resolve(PROFILE,op['id'],{'decision':'approve'},evidence=evidence)
    assert runtime.resolve(PROFILE,op['id'],{'decision':'approve'},evidence=evidence)==result
    ticket=workspace.execute('SELECT id::text,title,description,external_route_id::text FROM saas_support_tickets WHERE tenant_id=%s',(A,))[0]
    assert ticket['id']==result['result']['case_id']
    assert ticket['title']==fields['crm_case_title'] and ticket['description']==fields['crm_case_description']
    joined=workspace.execute("""SELECT r.provider,r.account_id::text,r.thread_id,r.peer_id,r.source_revision
        FROM saas_external_dialog_routes r WHERE r.tenant_id=%s AND r.id=%s""",(A,ticket['external_route_id']))[0]
    assert joined=={'provider':'tiktok','account_id':route['channel_id'],'thread_id':'support.thread',
                    'peer_id':'synthetic-peer','source_revision':'synthetic-generation'}
    assert workspace.execute("SELECT kind,id::text FROM saas_external_dialog_documents WHERE tenant_id=%s",(A,))==[
        {'kind':'ticket','id':ticket['id']}]


def test_tiktok_duplicate_case_is_denied_without_revealing_existing_case(workspace,monkeypatch):
    route,proof,evidence,fields,trigger=setup_case(workspace,monkeypatch)
    first,=proposals(workspace,route,'support1',trigger,evidence)
    runtime.resolve(PROFILE,first['id'],{'decision':'approve'},evidence=evidence)
    second_trigger=seed_trigger(workspace,['crm_create_case'],**fields)
    workspace.commit()
    second,=proposals(workspace,route,'support1',second_trigger,evidence)
    with pytest.raises(TenantLinearError,match='ai_tool_existing_case'):
        runtime.resolve(PROFILE,second['id'],{'decision':'approve'},evidence=evidence)
    assert workspace.execute('SELECT count(*) AS n FROM saas_support_tickets WHERE tenant_id=%s',(A,))==[{'n':1}]
    saved=workspace.execute('SELECT state,result FROM saas_ai_tool_operations WHERE id=%s',(second['id'],))[0]
    assert saved=={'state':'cancelled','result':{'reason':'ai_tool_existing_case'}}
