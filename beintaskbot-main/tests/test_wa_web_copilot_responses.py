"""Synthetic Responses HTTP + real local accounting; never calls any provider."""
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
from requests import Response

import tenant_ai_spend_budget as budget
from tenant_chat_ai_provider import generate
from tenant_linear_policy import TenantLinearError
from tenant_operator_copilot import _provider_failure_message
from tenant_wa_copilot_response import WaCopilotResponseError, account_wa_response
from test_company_ai_spend_limit import A, company, workspace, db, database  # noqa: F401
from test_tenant_operator_copilot import identity_policy_boundary  # noqa: F401

PRIVATE='synthetic content which must not enter the exception or the logs'
KNOWN={'input_tokens':10,'output_tokens':20,'total_tokens':30}
UNKNOWN={'input_tokens':10,'output_tokens':20,'total_tokens':31}


def message(*parts):
    return {'type':'message','role':'assistant','status':'completed','content':list(parts)}


def fake_http(monkeypatch,payload,*,invalid=False):
    response=Response()
    response.status_code=200
    response._content=(b'{invalid' if invalid else json.dumps(payload).encode())
    provider=Mock(return_value=response)
    monkeypatch.setattr('tenant_chat_ai_provider.requests.post',provider)
    return provider


@pytest.mark.parametrize(('payload','outcome','deterministic_usage'),[
    ({'status':'incomplete','incomplete_details':{'reason':'max_output_tokens'},'output':[message({'type':'output_text','text':PRIVATE})],'usage':KNOWN},'output_limit',None),
    ({'status':'incomplete','incomplete_details':{'reason':'content_filter'},'usage':KNOWN},'content_filter',None),
    ({'status':'incomplete','incomplete_details':{'reason':PRIVATE},'usage':UNKNOWN},'not_completed',None),
    ({'status':'completed','output':[message({'type':'refusal','refusal':PRIVATE})],'usage':KNOWN},'refusal',KNOWN),
    ({'status':'completed','output':[message({'type':'output_text','text':'  '})],'usage':KNOWN},'empty_output',KNOWN),
    ({'status':'completed','output':[{'type':'message','role':'assistant','status':'incomplete','content':[]}],'usage':KNOWN},'invalid_shape',None),
    ({'status':'completed','output':{'opaque':PRIVATE}},'invalid_shape',None),
    ({'status':'failed','error':{'code':PRIVATE},'usage':KNOWN},'not_completed',None),
])
def test_one_provider_call_no_partial_text_or_sensitive_error(monkeypatch,payload,outcome,deterministic_usage):
    provider=fake_http(monkeypatch,payload)
    with pytest.raises(WaCopilotResponseError) as error:
        generate('fixture-key','fixture-model','reply',[],'',with_usage=True,max_output_tokens=900,wa_manual_outcome=True)
    assert error.value.outcome==outcome and error.value.usage==deterministic_usage
    assert PRIVATE not in str(error.value) and PRIVATE not in _provider_failure_message(error.value)
    assert 'автоматически' in _provider_failure_message(error.value)
    provider.assert_called_once()
    assert provider.call_args.kwargs['json']['max_output_tokens']==900
    assert provider.call_args.kwargs['allow_redirects'] is False


def test_valid_response_draft_and_invalid_json(monkeypatch):
    provider=fake_http(monkeypatch,{'status':'completed','output':[{'type':'reasoning'},
        message({'type':'output_text','text':'Draft.'})],'usage':KNOWN})
    assert generate('fixture-key','fixture-model','reply',[],'',with_usage=True,wa_manual_outcome=True)==('Draft.',KNOWN)
    provider.assert_called_once()
    malformed=fake_http(monkeypatch,None,invalid=True)
    with pytest.raises(WaCopilotResponseError) as error:
        generate('fixture-key','fixture-model','reply',[],'',with_usage=True,wa_manual_outcome=True)
    assert error.value.outcome=='invalid_shape' and error.value.usage is None
    malformed.assert_called_once()


def test_unusable_drafts_account_known_tokens_and_keep_unknown_reservation(company,monkeypatch):
    monkeypatch.setenv('AI_TENANT_SPEND_LIMITS_MICROUSD',json.dumps({A:100000}))
    for name,payload,state,reason in [
        ('completed-refusal',{'status':'completed','output':[message({'type':'refusal','refusal':PRIVATE})],'usage':KNOWN},'settled','refusal'),
        ('incomplete',{'status':'incomplete','incomplete_details':{'reason':'max_output_tokens'},'usage':KNOWN},'unknown','output_limit'),
        ('invalid-usage',{'status':'completed','output':[],'usage':UNKNOWN},'unknown','empty_output'),
    ]:
        request='fixture-wa-'+name
        provider=fake_http(monkeypatch,payload)
        with pytest.raises(WaCopilotResponseError,match=reason):
            account_wa_response(A,request,'operator_copilot',generate,'fixture-key','a','reply',[],'',
                                with_usage=True,max_output_tokens=900)
        with pytest.raises(TenantLinearError,match='ai_spend_request_already_used'):
            account_wa_response(A,request,'operator_copilot',generate,'fixture-key','a','reply',[],'',
                                with_usage=True,max_output_tokens=900)
        provider.assert_called_once()
        row=company.execute("SELECT state,actual_microusd,reserved_microusd FROM saas_ai_spend_reservations WHERE tenant_id=%s AND call_key=%s",(A,request))[0]
        assert row['state']==state and row['reserved_microusd']>30
        assert row['actual_microusd']==(30 if state=='settled' else None)


def test_web_copilot_marks_request_terminal_and_never_publishes_refusal(monkeypatch,caplog):
    import tenant_operator_copilot as copilot
    from test_tenant_operator_copilot import request
    tenant='aaaaaaaa-aaaa-4aaa-aaaa-aaaaaaaaaaaa'; actor=22
    monkeypatch.delenv('AI_TENANT_SPEND_LIMITS_MICROUSD',raising=False)
    connection={'secrets':b'cipher','metadata':{'enabled':True,'consent':True,'model':'agent-chat-model',
        'copilot_enabled':True,'copilot_model':'dedicated-copilot-model','daily_limit':100,'copilot_daily_limit':8},
        'updated_at':'v1'}
    conn=MagicMock();conn.__enter__.return_value=conn;conn.__exit__.return_value=False
    cur=conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect=[connection,{'agent_id':'bbbbbbbb-bbbb-4bbb-abbb-bbbbbbbbbbbb','version':1,'model':'assigned-model','instructions':'Assigned support agent rules'},None,{'used':0},{'used':0},{'used':0},{'turns':[]},{}]
    cur.fetchall.side_effect=[[
        {'external_id':'m1','direction':'incoming','body':'Salam','message_type':'text','happened_at':'now'}
    ],[]]
    monkeypatch.setattr(copilot,'_connect',lambda:conn)
    monkeypatch.setattr(copilot,'ensure_schema',Mock())
    monkeypatch.setattr(copilot,'access',Mock(return_value=(tenant,actor,SimpleNamespace(can_use_chat_ai=lambda:True))))
    monkeypatch.setattr(copilot,'assert_route',Mock(return_value={'lead_id':17}))
    monkeypatch.setattr(copilot,'_fernet',lambda:SimpleNamespace(decrypt=lambda _:json.dumps({'tenant_id':tenant,'provider':'chat_ai','api_key':'test-key'}).encode()))
    monkeypatch.setattr(copilot.MediaCoverage,'validate',Mock())
    monkeypatch.setattr('tenant_episode_media.ManualExecution.check_sources',Mock())
    finish=Mock();monkeypatch.setattr(copilot,'_finish',finish)
    provider=fake_http(monkeypatch,{'status':'completed','output':[message({'type':'refusal','refusal':PRIVATE})],'usage':KNOWN})
    with pytest.raises(TenantLinearError,match='отказался') as error:
        copilot.run_web_dialog({'tenant_id':tenant,'telegram_id':actor},request())
    assert error.value.status==503 and error.value.keep_request is True
    assert finish.call_count==1 and finish.call_args.args[3] is None and finish.call_args.args[6]==''
    provider.assert_called_once()
    assert 'outcome=refusal' in caplog.text and PRIVATE not in caplog.text and 'test-key' not in caplog.text


def test_shared_provider_legacy_branch_does_not_classify(monkeypatch):
    provider=fake_http(monkeypatch,{'status':'incomplete','incomplete_details':{'reason':'max_output_tokens'},'usage':KNOWN})
    with pytest.raises(ValueError,match='Incomplete chat AI response') as unchanged:
        generate('fixture-key','fixture-model','reply',[],'',with_usage=True,strict_usage=True)
    assert type(unchanged.value) is ValueError
    provider.assert_called_once()


def test_commentary_never_becomes_a_draft(monkeypatch):
    preliminary={**message({'type':'output_text','text':PRIVATE}),'phase':'commentary'}
    final={**message({'type':'output_text','text':'Final draft only'}),'phase':'final_answer'}
    provider=fake_http(monkeypatch,{'status':'completed','output':[preliminary,final],'usage':KNOWN})
    assert generate('fixture-key','fixture-model','reply',[],'',with_usage=True,wa_manual_outcome=True)==('Final draft only',KNOWN)
    provider.assert_called_once()
    provider=fake_http(monkeypatch,{'status':'completed','output':[preliminary],'usage':KNOWN})
    with pytest.raises(WaCopilotResponseError,match='empty_output'):
        generate('fixture-key','fixture-model','reply',[],'',with_usage=True,wa_manual_outcome=True)
    provider.assert_called_once()
