"""No paid calls: News uses the platform key, common spend, and fresh admission."""
import json
import logging
from unittest.mock import Mock
from uuid import uuid4

import pytest

import tenant_ai_spend_budget as budget
import tenant_news_ai_platform as platform
import tenant_news_ai_worker as worker
from test_internal_ai_tools import A, B, workspace, db, database


MODEL='gpt-6-luna'
ITEM={'title':'New CRM function','summary':'A synthetic entry.','category':'feature','confidence':.9,'excluded':False}


def seed(workspace,tenant,*,updated='2026-12-05 00:00:00+00',secrets=None):
    news_id=str(uuid4())
    workspace.execute("""INSERT INTO saas_tenant_integrations(tenant_id,provider,status,secrets,metadata)
        VALUES(%s,'news_ai','configured',%s,%s::jsonb) ON CONFLICT(tenant_id,provider) DO NOTHING""",
        (tenant,secrets,json.dumps({'enabled':True,'consent':True,'daily_limit':0,'model':MODEL})))
    workspace.execute("""INSERT INTO saas_linear_news(tenant_id,id,issue_id,identifier,project_name,title,summary,source,updated_at)
      VALUES(%s,%s,%s,'FIX-1','Synthetic','Sample task','Synthetic staged summary','{}',%s::timestamptz)""",
      (tenant,news_id,str(uuid4()),updated))
    workspace.commit()
    return news_id


@pytest.fixture
def env(workspace,monkeypatch):
    monkeypatch.setenv('AI_PLATFORM_DYNAMIC_CATALOG','1')
    monkeypatch.setenv('AI_AGENTS_PLATFORM_ENABLED','1')
    monkeypatch.setenv('OPENAI_API_KEY','synthetic-platform-credential')
    monkeypatch.setenv('AI_MODEL_PRICES_MICROUSD_PER_MILLION',json.dumps({MODEL:{'input':100000,'output':200000}}))
    monkeypatch.setenv('AI_TENANT_SPEND_LIMITS_MICROUSD',json.dumps({A:2_000_000,B:1}))
    monkeypatch.setattr(platform,'current',lambda:(MODEL,))
    monkeypatch.setattr('tenant_platform_model_catalog.current',lambda:(MODEL,))
    monkeypatch.setattr(platform,'revision',lambda:8)
    monkeypatch.setattr(worker,'_connect',lambda:workspace)
    monkeypatch.setattr(budget,'_connect',lambda:workspace)
    monkeypatch.setattr(worker,'_fernet',Mock(side_effect=AssertionError('Legacy key was read')))
    worker.ensure_ai_schema(workspace)
    budget.ensure_schema(workspace)
    workspace.commit()
    return workspace


def test_news_is_billed_to_same_cap_and_only_uses_platform_key(env,monkeypatch):
    first=seed(env,B)
    second=seed(env,A)
    seed(env,A,secrets=b'not-needed')
    classify=Mock(return_value=(ITEM,{'input_tokens':30,'output_tokens':10,'total_tokens':40}))
    monkeypatch.setattr(worker,'classify',classify)
    with env.cursor() as cur:
        budget.reserve(cur,A,'copilot-stub','operator_copilot',MODEL,1,1)
    env.commit()
    budget.settle(A,'copilot-stub',{'input_tokens':1,'output_tokens':1,'total_tokens':2})
    worker.process_one(logging.getLogger(__name__))
    classify.assert_called_once()
    assert classify.call_args.args[:2]==('synthetic-platform-credential',MODEL)
    assert classify.call_args.kwargs=={'with_usage':True,'service_tier':'default'}
    assert env.execute("SELECT news_id,status FROM saas_news_ai_runs WHERE news_id IN (%s,%s)",(first,second))==[{'news_id':second,'status':'completed'}]
    assert env.execute('SELECT status FROM saas_linear_news WHERE id=%s',(second,))==[{'status':'pending'}]
    with env.cursor() as cur:
        report=budget.monthly_breakdown(cur,A)
        assert {row['function'] for row in report['functions']}=={'news_ai','copilot'}
        spent=sum(x['actual_microusd'] for x in report['models'])
        assert budget.company_limit_status(cur,A)['remaining_microusd']==2_000_000-spent
    assert not env.execute("SELECT 1 FROM saas_ai_spend_reservations WHERE tenant_id=%s",(B,))


def test_catalogue_rotation_before_send_releases_exact_reserve(env,monkeypatch):
    ident=seed(env,A,secrets=b'do-not-decrypt')
    original=worker.claim
    def claim_then_rotate():
        item=original()
        assert item
        monkeypatch.setattr(platform,'revision',lambda:9)
        return item
    monkeypatch.setattr(worker,'claim',claim_then_rotate)
    classify=Mock(side_effect=AssertionError('Revoked credential must not dispatch'))
    monkeypatch.setattr(worker,'classify',classify)
    worker.process_one(logging.getLogger(__name__))
    classify.assert_not_called()
    assert env.execute("SELECT state FROM saas_ai_spend_reservations WHERE call_key=%s",('platform-news:'+ident,))==[{'state':'released'}]
    assert env.execute("SELECT status FROM saas_news_ai_runs WHERE news_id=%s",(ident,))==[{'status':'skipped'}]
