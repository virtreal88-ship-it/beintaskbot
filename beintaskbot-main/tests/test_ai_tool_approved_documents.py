"""Approved document reads are bound to the current source and consumed by the model."""
from uuid import uuid4
from unittest.mock import Mock

import pytest
from cryptography.fernet import Fernet
import tenant_tiktok_ai_draft as drafts
from tenant_dialog_reply_draft import _route_context
from test_internal_ai_tools import A,CA,AGENT,PROFILE,ROUTE,workspace,runtime,tasks,tools
from test_tenant_support_inbox import database,db
from test_ai_crm_tools_sources import seed_trigger,proposals


def setup_approval(workspace):
    tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':{'crm.documents':'approval'}})
    tasks.create_task(A,None,'Synthetic linked task',11,created_by=11,actor_id=11,
                      idempotency_key=str(uuid4()),origin=ROUTE)
    trigger=seed_trigger(workspace,['crm_read_documents'])
    workspace.commit()
    return trigger


def read_context(workspace,route=ROUTE,source='m1'):
    with workspace.cursor() as cur:
        return runtime.automatic_documents(cur,A,11,AGENT,route,source,None)


def test_approval_is_scoped_to_exact_message_grant_and_rule(workspace):
    trigger=setup_approval(workspace)
    assert read_context(workspace) is None
    op,=proposals(workspace,ROUTE,'m1',trigger)
    runtime.resolve(PROFILE,op['id'],{'decision':'approve'})
    assert read_context(workspace)==[{'kind':'task','text':'Synthetic linked task','status':'open'}]
    assert read_context(workspace,source='some-other-message') is None
    workspace.execute('UPDATE saas_ai_agent_triggers SET enabled=FALSE WHERE tenant_id=%s AND id=%s',(A,trigger))
    workspace.commit()
    assert read_context(workspace) is None
    workspace.execute('UPDATE saas_ai_agent_triggers SET enabled=TRUE WHERE tenant_id=%s AND id=%s',(A,trigger))
    workspace.commit()
    tools.settings(PROFILE,AGENT,{'expected_version':1,'grants':{'crm.documents':'denied'}})
    assert read_context(workspace) is None
    tools.settings(PROFILE,AGENT,{'expected_version':2,'grants':{'crm.documents':'approval'}})
    assert read_context(workspace) is None


def test_approved_documents_are_provided_to_the_next_model_draft(workspace,monkeypatch):
    trigger=setup_approval(workspace)
    cipher=Fernet(Fernet.generate_key())
    secret=cipher.encrypt(runtime._json({'tenant_id':A,'provider':'chat_ai','api_key':'synthetic'}).encode())
    workspace.execute("""INSERT INTO saas_tenant_integrations(tenant_id,provider,status,secrets,metadata)
        VALUES(%s,'chat_ai','connected',%s,'{\"enabled\":true,\"consent\":true}')""",(A,secret))
    workspace.commit()
    monkeypatch.setattr(drafts,'_connect',lambda:workspace)
    monkeypatch.setattr(drafts,'_fernet',lambda:cipher)
    usage={'input_tokens':20,'output_tokens':10,'total_tokens':30}
    model=Mock(side_effect=[(runtime._json({'reply':'I will check','matched':[trigger]}),usage),(runtime._json({'reply':'Synthetic answer\nStaff note: internal only'}),usage)])
    monkeypatch.setattr('tenant_chat_ai_provider.generate',model)
    def draft():
        return drafts.generate_for_route(PROFILE,'connect',CA,'client',None,
            [{'external_id':'m1','direction':'incoming','body':'Internet is down'}],
            lambda cur:_route_context(cur,PROFILE,('connect',CA,'client',41)),review=True,tool_route=ROUTE)
    first=draft()
    op,=first['tool_operations']
    assert 'related_crm_documents' not in model.call_args.kwargs.get('extra_context',{})
    assert runtime.resolve(PROFILE,op['id'],{'decision':'approve'})['state']=='applied'
    second=draft()
    assert second['text']=='Synthetic answer'
    assert 'single string field named reply' in model.call_args.kwargs['instructions']
    assert model.call_count==2
    assert model.call_args.kwargs['extra_context']['related_crm_documents']==[
        {'kind':'task','text':'Synthetic linked task','status':'open'}]
    row=workspace.execute('SELECT result FROM saas_ai_tool_operations WHERE id=%s',(op['id'],))[0]
    assert row['result']=={'document_count':1}
    audit=workspace.execute("SELECT context,result FROM saas_ai_tool_operations WHERE tool_id='crm.documents' AND id<>%s",(op['id'],))[0]
    assert audit['context']['mode']=='approval'
    assert audit['context']['approved_operation']==op['id']
    assert audit['result']=={'document_count':1}


def test_customer_reply_invalidates_the_previous_approval(workspace):
    trigger=setup_approval(workspace)
    op,=proposals(workspace,ROUTE,'m1',trigger)
    runtime.resolve(PROFILE,op['id'],{'decision':'approve'})
    workspace.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,body,happened_at)
       VALUES(%s,%s,41,'m2',%s,'incoming','New synthetic message',now()+interval '1 minute')""",
       (str(uuid4()),A,'connect:'+CA))
    workspace.commit()
    assert read_context(workspace,source='m1') is None
    assert read_context(workspace,source='m2') is None


def test_revoking_rule_during_draft_prevents_model_result(workspace,monkeypatch):
    from tenant_linear_policy import TenantLinearError
    trigger=setup_approval(workspace)
    op,=proposals(workspace,ROUTE,'m1',trigger)
    runtime.resolve(PROFILE,op['id'],{'decision':'approve'})
    cipher=Fernet(Fernet.generate_key())
    secret=cipher.encrypt(runtime._json({'tenant_id':A,'provider':'chat_ai','api_key':'synthetic'}).encode())
    workspace.execute("""INSERT INTO saas_tenant_integrations(tenant_id,provider,status,secrets,metadata)
        VALUES(%s,'chat_ai','connected',%s,'{\"enabled\":true,\"consent\":true}')""",(A,secret))
    workspace.commit()
    monkeypatch.setattr(drafts,'_connect',lambda:workspace)
    monkeypatch.setattr(drafts,'_fernet',lambda:cipher)
    def revoke(*args,**kwargs):
        assert kwargs['extra_context']['related_crm_documents']
        workspace.execute('UPDATE saas_ai_agent_triggers SET enabled=FALSE WHERE tenant_id=%s AND id=%s',(A,trigger))
        workspace.commit()
        return 'Synthetic answer',{'input_tokens':20,'output_tokens':10,'total_tokens':30}
    monkeypatch.setattr('tenant_chat_ai_provider.generate',revoke)
    with pytest.raises(TenantLinearError,match='ai_configuration_changed'):
        drafts.generate_for_route(PROFILE,'connect',CA,'client',None,
            [{'external_id':'m1','direction':'incoming','body':'Internet is down'}],
            lambda cur:_route_context(cur,PROFILE,('connect',CA,'client',41)),review=True,tool_route=ROUTE)


def test_approval_never_transfers_to_another_employee_or_expired_receipt(workspace):
    trigger=setup_approval(workspace)
    op,=proposals(workspace,ROUTE,'m1',trigger)
    runtime.resolve(PROFILE,op['id'],{'decision':'approve'})
    with workspace.cursor() as cur:
        assert runtime.automatic_documents(cur,A,22,AGENT,ROUTE,'m1',None) is None
    workspace.execute("UPDATE saas_ai_tool_operations SET expires_at=now()-interval '1 second' WHERE id=%s",(op['id'],))
    workspace.commit()
    assert read_context(workspace) is None


def test_document_changes_invalidate_the_approved_snapshot(workspace):
    trigger=setup_approval(workspace)
    op,=proposals(workspace,ROUTE,'m1',trigger)
    runtime.resolve(PROFILE,op['id'],{'decision':'approve'})
    assert read_context(workspace)
    workspace.execute("UPDATE saas_crm_native_tasks SET text='Changed after approval' WHERE tenant_id=%s",(A,))
    workspace.commit()
    assert read_context(workspace) is None
    from tenant_linear_policy import TenantLinearError
    with workspace.cursor() as cur, pytest.raises(TenantLinearError,match='ai_tool_read_approval_changed'):
        runtime.automatic_documents(cur,A,11,AGENT,ROUTE,'m1',None,strict_stale=True)
    row=workspace.execute('SELECT result,context FROM saas_ai_tool_operations WHERE id=%s',(op['id'],))[0]
    assert row['result']=={'document_count':1}
    assert len(row['context']['approved_documents_digest'])==64
    assert 'Synthetic linked task' not in str(row)


def test_changed_documents_request_a_new_approval_without_model_call(workspace,monkeypatch):
    trigger=setup_approval(workspace)
    cipher=Fernet(Fernet.generate_key())
    secret=cipher.encrypt(runtime._json({'tenant_id':A,'provider':'chat_ai','api_key':'synthetic'}).encode())
    workspace.execute("""INSERT INTO saas_tenant_integrations(tenant_id,provider,status,secrets,metadata)
        VALUES(%s,'chat_ai','connected',%s,'{\"enabled\":true,\"consent\":true}')""",(A,secret))
    workspace.commit()
    monkeypatch.setattr(drafts,'_connect',lambda:workspace)
    monkeypatch.setattr(drafts,'_fernet',lambda:cipher)
    usage={'input_tokens':20,'output_tokens':10,'total_tokens':30}
    model=Mock(side_effect=[(runtime._json({'reply':'I will check','matched':[trigger]}),usage),(runtime._json({'reply':'New draft\nStaff note: internal only'}),usage)])
    monkeypatch.setattr('tenant_chat_ai_provider.generate',model)
    def draft():
        return drafts.generate_for_route(PROFILE,'connect',CA,'client',None,
            [{'external_id':'m1','direction':'incoming','body':'Internet is down'}],
            lambda cur:_route_context(cur,PROFILE,('connect',CA,'client',41)),review=True,tool_route=ROUTE)
    first=draft()
    original,=first['tool_operations']
    runtime.resolve(PROFILE,original['id'],{'decision':'approve'})
    workspace.execute("UPDATE saas_crm_native_tasks SET text='Changed after approval' WHERE tenant_id=%s",(A,))
    workspace.commit()
    renewed=draft()
    assert renewed['approval_required'] is True and not renewed.get('text')
    assert model.call_count==1
    pending,=renewed['tool_operations']
    assert pending['id']!=original['id'] and draft()==renewed
    assert model.call_count==1
    prior=workspace.execute('SELECT state,result FROM saas_ai_tool_operations WHERE id=%s',(original['id'],))[0]
    assert prior=={'state':'applied','result':{'document_count':1}}
    assert runtime.resolve(PROFILE,pending['id'],{'decision':'approve'})['state']=='applied'
    answer=draft()
    assert answer['text']=='New draft' and model.call_count==2
    assert model.call_args.kwargs['extra_context']['related_crm_documents']==[
        {'kind':'task','text':'Changed after approval','status':'open'}]
    audit=workspace.execute("SELECT context FROM saas_ai_tool_operations WHERE context->>'approved_operation'=%s",(pending['id'],))[0]
    assert audit['context']['mode']=='approval'


def test_declined_renewal_is_not_automatically_recreated(workspace):
    from tenant_linear_policy import TenantLinearError
    trigger=setup_approval(workspace)
    original,=proposals(workspace,ROUTE,'m1',trigger)
    runtime.resolve(PROFILE,original['id'],{'decision':'approve'})
    workspace.execute("UPDATE saas_crm_native_tasks SET text='Changed after approval' WHERE tenant_id=%s",(A,))
    workspace.commit()
    metadata={}
    with workspace.cursor() as cur:
        assert runtime.automatic_documents(cur,A,11,AGENT,ROUTE,'m1',None,metadata=metadata,strict_stale=True) is None
    workspace.commit()
    pending=metadata['renewal']
    assert runtime.resolve(PROFILE,pending['id'],{'decision':'cancel'})['state']=='cancelled'
    with workspace.cursor() as cur, pytest.raises(TenantLinearError,match='ai_tool_read_approval_changed'):
        runtime.automatic_documents(cur,A,11,AGENT,ROUTE,'m1',None,metadata={},strict_stale=True)


def test_each_new_manual_draft_needs_a_separate_document_approval(workspace,monkeypatch):
    trigger=setup_approval(workspace)
    op,=proposals(workspace,ROUTE,'m1',trigger)
    runtime.resolve(PROFILE,op['id'],{'decision':'approve'})
    cipher=Fernet(Fernet.generate_key())
    secret=cipher.encrypt(runtime._json({'tenant_id':A,'provider':'chat_ai','api_key':'synthetic'}).encode())
    workspace.execute("""INSERT INTO saas_tenant_integrations(tenant_id,provider,status,secrets,metadata)
        VALUES(%s,'chat_ai','connected',%s,'{\"enabled\":true,\"consent\":true}')""",(A,secret))
    workspace.commit()
    monkeypatch.setattr(drafts,'_connect',lambda:workspace)
    monkeypatch.setattr(drafts,'_fernet',lambda:cipher)
    usage={'input_tokens':20,'output_tokens':10,'total_tokens':30}
    model=Mock(side_effect=[('First draft',usage),('Second draft',usage)])
    monkeypatch.setattr('tenant_chat_ai_provider.generate',model)
    def draft(request):
        return drafts.generate_for_route(PROFILE,'connect',CA,'client',request,
            [{'external_id':'m1','direction':'incoming','body':'Internet is down'}],
            lambda cur:_route_context(cur,PROFILE,('connect',CA,'client',41)),review=False,tool_route=ROUTE)
    first_request=str(uuid4())
    first=draft(first_request)
    assert first['text']=='First draft' and model.call_count==1
    assert draft(first_request)==first and model.call_count==1
    second_request=str(uuid4())
    renewal=draft(second_request)
    assert renewal['approval_required'] and model.call_count==1
    new_op,=renewal['tool_operations']
    assert new_op['id']!=op['id']
    runtime.resolve(PROFILE,new_op['id'],{'decision':'approve'})
    # Even if clocks/order place the older consumed receipt first, use the
    # new unconsumed confirmation for the new request.
    workspace.execute("UPDATE saas_ai_tool_operations SET resolved_at=now()+interval '1 minute' WHERE id=%s",(op['id'],))
    workspace.commit()
    assert draft(second_request)['text']=='Second draft' and model.call_count==2


def test_changed_documents_cannot_be_approved_under_old_renewal(workspace):
    from tenant_linear_policy import TenantLinearError
    trigger=setup_approval(workspace)
    original,=proposals(workspace,ROUTE,'m1',trigger)
    runtime.resolve(PROFILE,original['id'],{'decision':'approve'})
    workspace.execute("UPDATE saas_crm_native_tasks SET text='First change' WHERE tenant_id=%s",(A,))
    workspace.commit()
    metadata={}
    with workspace.cursor() as cur:
        runtime.automatic_documents(cur,A,11,AGENT,ROUTE,'m1',None,metadata=metadata,strict_stale=True)
    workspace.commit()
    first=metadata['renewal']
    workspace.execute("UPDATE saas_crm_native_tasks SET text='Second change' WHERE tenant_id=%s",(A,))
    workspace.commit()
    with pytest.raises(TenantLinearError,match='ai_tool_read_approval_changed'):
        runtime.resolve(PROFILE,first['id'],{'decision':'approve'})
    metadata={}
    with workspace.cursor() as cur:
        runtime.automatic_documents(cur,A,11,AGENT,ROUTE,'m1',None,metadata=metadata,strict_stale=True)
    workspace.commit()
    second=metadata['renewal']
    assert first['id']!=second['id']
    approved=runtime.resolve(PROFILE,second['id'],{'decision':'approve'})
    assert approved['result']['documents']==[{'kind':'task','text':'Second change','status':'open'}]


def test_expired_confirmation_can_be_renewed_without_using_stale_data(workspace):
    trigger=setup_approval(workspace)
    original,=proposals(workspace,ROUTE,'m1',trigger)
    runtime.resolve(PROFILE,original['id'],{'decision':'approve'})
    workspace.execute("UPDATE saas_ai_tool_operations SET expires_at=now()-interval '1 second' WHERE id=%s",(original['id'],))
    workspace.commit()
    assert read_context(workspace) is None
    metadata={}
    with workspace.cursor() as cur:
        assert runtime.automatic_documents(cur,A,11,AGENT,ROUTE,'m1',None,metadata=metadata,strict_stale=True) is None
    workspace.commit()
    first=metadata['renewal']
    assert first['id']!=original['id']
    workspace.execute("UPDATE saas_ai_tool_operations SET expires_at=now()-interval '1 second' WHERE id=%s",(first['id'],))
    workspace.commit()
    metadata={}
    with workspace.cursor() as cur:
        runtime.automatic_documents(cur,A,11,AGENT,ROUTE,'m1',None,metadata=metadata,strict_stale=True)
    workspace.commit()
    second=metadata['renewal']
    assert second['id'] not in (first['id'],original['id'])
    assert runtime.resolve(PROFILE,second['id'],{'decision':'approve'})['state']=='applied'
    assert read_context(workspace)
