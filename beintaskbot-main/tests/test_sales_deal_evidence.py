"""Exact native deal-related evidence without prompt or contact payloads."""
import json
from uuid import uuid4

import pytest

import tenant_sales_deal_evidence as service
from tenant_crm_native_access import CRMAccessError
from test_internal_ai_tools import A,B,AGENT,CA,workspace,db,database
from test_sales_deal_candidates import deal,stage
from test_sales_outcome import create


def test_events_are_bound_to_deal_and_agent_scope(workspace,monkeypatch):
    monkeypatch.setattr(service,'_connect',lambda:workspace)
    stage(workspace,A)
    stage(workspace,B)
    target=deal(workspace,'Fixture target')
    unrelated=deal(workspace,'Unrelated')
    foreign=deal(workspace,'Foreign',tenant=B)
    tid=create(workspace,sales=True)
    orphan=create(workspace,sales=True)
    from tenant_support_inbox_store import create_in_transaction
    with workspace.cursor() as cur:
        case_id=create_in_transaction(cur,A,CA,'client','Synthetic linked case','history-case:synthetic')['id']
    workspace.commit()
    workspace.execute("UPDATE saas_crm_native_tasks SET origin=%s::jsonb WHERE id=%s",
                      (json.dumps({'kind':'case','id':str(case_id)}),tid))
    workspace.execute("UPDATE saas_crm_native_tasks SET deal_id=%s,status='completed',completed_at=now() WHERE id=%s",(target,tid))
    workspace.execute("UPDATE saas_crm_native_tasks SET deal_id=%s WHERE id=%s",(unrelated,orphan))
    for key,tool,ref,state in [('ours','deal.move',target,'applied'),
            ('other','deal.create',unrelated,'applied'),('pending','deal.assign',target,'pending')]:
        workspace.execute("""INSERT INTO saas_ai_tool_operations
          (tenant_id,agent_id,id,operation_key,tool_id,actor_id,state,context,arguments,result,expires_at,resolved_at)
          VALUES(%s,%s,%s,%s,%s,11,%s,'{"private":"placeholder"}','{"prompt":"fixture-private"}',%s::jsonb,now(),now())""",
          (A,AGENT,str(uuid4()),key,tool,state,json.dumps({'deal_id':ref})))
    workspace.commit()
    result=service.read(A,11,target)
    assert {r['kind'] for r in result['events']}=={'task_created','task_completed','ai_deal_stage','case_opened'}
    assert all(set(r)=={'id','at','kind'} for r in result['events'])
    assert 'fixture-private' not in repr(result) and orphan not in repr(result)
    with pytest.raises(CRMAccessError):
        service.read(A,11,foreign)
    original=service.scoped_sql
    monkeypatch.setattr(service,'scoped_sql',lambda p,m,a,k:('FALSE',[]) if m=='ai_agents' else original(p,m,a,k))
    assert {r['kind'] for r in service.read(A,11,target)['events']}=={'task_created','task_completed','case_opened'}


def test_connect_call_and_comment_require_the_direct_ordinary_route(workspace,monkeypatch):
    monkeypatch.setattr(service,'_connect',lambda:workspace)
    stage(workspace,A)
    target=deal(workspace,'Customer call',connect=(CA,'client'))
    matching_comment=str(uuid4())
    with workspace.cursor() as cur:
        from tenant_dialog_internal_comments import provision_schema,save_authorized
        provision_schema(cur)
        save_authorized(cur,(A,'connect',CA,'client',41),matching_comment,11,'Synthetic staff','Do not copy this note')
        save_authorized(cur,(A,'connect',CA,'another-chat',41),str(uuid4()),11,'Synthetic staff','Different exact thread')
    for lead,scope,kind in [(41,'connect:'+CA,'call_missed'),(42,'connect:'+CA,'call_rejected'),
                            (41,'some-other-account','call_observed')]:
        workspace.execute("""INSERT INTO saas_crm_messages
          (id,tenant_id,kommo_lead_id,external_id,channel,direction,body,message_type)
          VALUES(%s,%s,%s,%s,%s,'system','Private fixture body',%s)""",
          (str(uuid4()),A,lead,str(uuid4()),scope,kind))
    workspace.commit()
    route={'provider':'connect','channel_id':CA,'conversation_id':'client','lead_id':41}
    monkeypatch.setattr('tenant_sales_deal_sources._connect_route',lambda *a,**k:route if k['ordinary'] else None)
    events=service.read(A,11,target)['events']
    assert {row['kind'] for row in events}=={'call_missed','staff_comment'}
    assert all(row['route']==route for row in events)
    assert 'Private fixture body' not in repr(events) and 'Do not copy this note' not in repr(events)
    monkeypatch.setattr('tenant_sales_deal_sources._connect_route',lambda *a,**k:None)
    assert not service.read(A,11,target)['events']
