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
    db.execute('UPDATE saas_ai_agents SET enabled=FALSE WHERE id=%s',(agent,))
    db.commit()
    assert not drafts.availability(profile,source)['available']
