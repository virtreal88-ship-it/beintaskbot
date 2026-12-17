"""Exact account and assignee checks against a disposable SQL workspace."""
import json
from unittest.mock import Mock
from uuid import uuid4

from cryptography.fernet import Fernet
import pytest

from test_tenant_support_inbox import A, db, database
from tenant_linear_policy import TenantLinearError
import tenant_tiktok_ai_draft as drafts


def test_tiktok_draft_binds_agent_source_assignee_and_request(db, monkeypatch):
    source, other = str(uuid4()), str(uuid4())
    profile = {'tenant_id':A, 'telegram_id':11, 'role':'owner'}
    for key,value in {'TIKTOK_PILOT_ENABLED':'1','TIKTOK_PILOT_TENANT_ID':A,
                      'TIKTOK_PILOT_ACCOUNT_ID':source,'AI_AGENTS_ENABLED':'true'}.items():
        monkeypatch.setenv(key,value)
    cipher=Fernet(Fernet.generate_key())
    key=cipher.encrypt(json.dumps({'tenant_id':A,'provider':'chat_ai','api_key':'test-only'}).encode())
    db.execute("INSERT INTO saas_tenant_integrations(tenant_id,provider,status,secrets,metadata) VALUES(%s,'chat_ai','connected',%s,%s::jsonb)",
               (A,key,json.dumps({'enabled':True,'consent':True})))
    db.execute("INSERT INTO saas_ai_agent_settings(tenant_id,enabled) VALUES(%s,TRUE)", (A,))
    agent=str(uuid4())
    db.execute("""INSERT INTO saas_ai_agents(tenant_id,id,name,created_by,scopeS,model,enabled)
        VALUES(%s,%s,'TikTok Test',11,%s::jsonb,'gpt-6-luna',TRUE)""",
        (A,agent,json.dumps([{'provider':'tiktok','channel_id':source}])))
    db.commit()
    monkeypatch.setattr(drafts,'_connect',lambda:db)
    monkeypatch.setattr('tenant_ai_spend_budget._connect',lambda:db)
    monkeypatch.setattr(drafts,'_fernet',lambda:cipher)
    provider=Mock(return_value=('Draft to review',{'input_tokens':20,'output_tokens':10,'total_tokens':30}))
    monkeypatch.setattr('tenant_chat_ai_provider.generate',provider)
    assert drafts.availability(profile,source)=={'available':True,'agent_name':'TikTok Test'}
    assert not drafts.availability(profile,other)['available']
    history={'messages':[{'body':'Synthetic incoming','outgoing':False}],
             'work':{'state':'accepted','operator':'12'}}
    with pytest.raises(TenantLinearError, match='ai_dialog_assignment_required'):
        drafts.generate_draft(profile,source,'thread',str(uuid4()),history)
    provider.assert_not_called()
    history['work']['operator']='11'
    request=str(uuid4())
    for _ in range(2):
        assert drafts.generate_draft(profile,source,'thread',request,history)['text']=='Draft to review'
    provider.assert_called_once()
    assert provider.call_args.args[1]=='gpt-6-luna'
    for mode in ('manual','review','automatic'):
        db.execute('UPDATE saas_ai_agents SET mode=%s WHERE id=%s',(mode,agent));db.commit()
        monkeypatch.setattr('tenant_ai_agent_schedule.is_open',lambda _:False)
        assert drafts.availability(profile,source)['available'] is True
        assert drafts.generate_draft(profile,source,'thread',str(uuid4()),history)['text']=='Draft to review'
    media={'messages':[{'message':'attachment-only','body':'do not infer this payload','media_kind':'unsupported','outgoing':False}],
           'work':{'state':'accepted','operator':'11'}}
    assert drafts.generate_draft(profile,source,'thread',str(uuid4()),media)['text']=='Draft to review'
    sent=json.dumps(provider.call_args.args,default=str)
    assert 'NOT been read or analyzed' in sent
    assert 'do not infer this payload' not in sent
    monkeypatch.setattr('tenant_ai_agent_schedule.is_open',lambda _:True)
    db.execute("UPDATE saas_ai_agents SET mode='review',scopes='[{\"provider\":\"all_channels\"}]'::jsonb WHERE id=%s",(agent,))
    db.commit()
    assert drafts.availability(profile,source)['review'] is True
    history['messages']=[{'message':'new-incoming','body':'Synthetic upcoming source','outgoing':False}]
    provider.reset_mock()
    first=drafts.generate_draft(profile,source,'thread',None,history,review=True)
    assert first['source_message_id']=='new-incoming'
    assert first==drafts.generate_draft(profile,source,'thread',None,history,review=True)
    provider.assert_called_once()
    history['messages'].append({'message':'operator','outgoing':True,'body':'Already sent'})
    assert drafts.generate_draft(profile,source,'thread',None,history,review=True)=={'available':False}
    # Same tenant/day already exceeds this deliberately low request ceiling.
    db.execute("""UPDATE saas_tenant_integrations SET metadata=jsonb_set(metadata,'{daily_limit}','1')
                  WHERE tenant_id=%s::uuid AND provider='chat_ai'""",(A,));db.commit()
    provider.reset_mock()
    def staff(diagnostic=None):
        return drafts.generate_for_route(profile,'tiktok',source,'thread',str(uuid4()),history['messages'],
              lambda cur: drafts._context(cur,profile,source,respect_schedule=False),
              zernio_continuity=True,staff_web_shared_budget=True,staff_web_diagnostic=diagnostic)
    monkeypatch.delenv('AI_TENANT_SPEND_LIMITS_MICROUSD',raising=False)
    with pytest.raises(drafts.DraftDailyLimit) as no_budget:
        staff()
    assert no_budget.value.quota=='requests'
    provider.assert_not_called()

    monkeypatch.setenv('AI_TENANT_SPEND_LIMITS_MICROUSD',json.dumps({A:5_000_000}))
    # Existing caller (including native) did not opt in.
    with pytest.raises(drafts.DraftDailyLimit) as old_path:
        drafts.generate_draft(profile,source,'thread',str(uuid4()),history)
    assert old_path.value.quota=='requests'
    provider.assert_not_called()
    with monkeypatch.context() as overrides:
        overrides.setattr('tenant_ai_spend_budget.reserve',lambda *_a,**_k:None)
        with pytest.raises(drafts.DraftDailyLimit):
            staff()
    provider.assert_not_called()
    assert staff()['text']=='Draft to review'
    provider.assert_called_once()
    assert db.query("""SELECT count(*) AS n FROM saas_ai_spend_reservations
        WHERE tenant_id=%s::uuid AND kind='operator_copilot' AND state='settled'""",(A,))[0]['n']==1
    assert db.query("""SELECT count(*) AS n FROM saas_chat_ai_runs
        WHERE tenant_id=%s::uuid AND status='completed' AND reserved_calls=0""",(A,))[0]['n']==1
    anomalies=[]
    with monkeypatch.context() as provider_context:
        from tenant_chat_ai_provider import ChatAIProviderError
        def emit(stage,code):
            anomalies.append((stage,code))
        for error,code in ((ValueError('Incomplete chat AI response'),'incomplete_output'),
                           (ChatAIProviderError(429,'rate_limit'),'provider_http_429_rate_limit')):
            provider_context.setattr('tenant_chat_ai_provider.generate',Mock(side_effect=error))
            with pytest.raises(TenantLinearError,match='ai_draft_unavailable') as failure:
                staff(emit)
            assert failure.value.status==503 and anomalies.pop()==('provider',code)
        provider_context.setattr('tenant_chat_ai_provider.generate',Mock(return_value=('Draft without usage',None)))
        assert staff(emit)['text']=='Draft without usage'
        assert anomalies==[('accounting','usage_unconfirmed')]
    provider.reset_mock()
    run=str(uuid4())
    db.execute("INSERT INTO saas_tenant_webhook_events(tenant_id,fingerprint,provider) VALUES(%s::uuid,'quota-fixture','tiktok')",(A,))
    db.execute("""INSERT INTO saas_ai_agent_jobs(tenant_id,agent_id,provider,conversation_id,chat_id,channel_id,
                   lead_id,event_fingerprint,talk_id,due_at)
               VALUES(%s::uuid,%s::uuid,'tiktok','synthetic','synthetic',%s,0,'quota-fixture','',now())""",(A,agent,source))
    db.execute("""INSERT INTO saas_ai_agent_runs(tenant_id,id,agent_id,event_fingerprint,revision,model,state)
               VALUES(%s::uuid,%s::uuid,%s::uuid,'quota-fixture',1,'gpt-6-luna','completed')""",(A,run,agent))
    db.execute("""INSERT INTO saas_ai_agent_token_usage(tenant_id,id,run_id,agent_id,model,total_tokens)
               VALUES(%s::uuid,%s::uuid,%s::uuid,%s::uuid,'gpt-6-luna',10)""",(A,str(uuid4()),run,agent));db.commit()
    with monkeypatch.context() as overrides:
        overrides.setattr('tenant_ai_agent_key_policy.choose_api_credential',lambda *_:('synthetic','platform'))
        overrides.setattr('tenant_ai_agent_key_policy.platform_model_allowed',lambda *_:True)
        overrides.setattr('tenant_ai_agent_key_policy.platform_token_limit',lambda *_:10)
        with pytest.raises(drafts.DraftDailyLimit) as platform:
            staff()
        assert platform.value.quota=='tokens'
    provider.assert_not_called()
    db.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value,updated_by)
               VALUES(%s::uuid,'company_ai_spend_limit','{"cap_microusd":1}'::jsonb,11)""",(A,));db.commit()
    with pytest.raises(TenantLinearError,match='ai_spend_budget_exhausted') as cap:
        staff()
    assert cap.value.status==429
    provider.assert_not_called()
    db.execute('UPDATE saas_ai_agents SET enabled=FALSE WHERE id=%s',(agent,))
    db.commit()
    assert not drafts.availability(profile,source)['available']
