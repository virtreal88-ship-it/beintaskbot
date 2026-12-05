"""Company budget policy and one balance across model IDs and AI modes."""
import asyncio
import json
import logging
from unittest.mock import Mock

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

import tenant_ai_spend_budget as budget
import tenant_chat_ai_settings as settings
from tenant_chat_ai_api import handler
from tenant_linear_policy import TenantLinearError
from test_instagram_ai import A, PROFILE, database, db, workspace


@pytest.fixture
def company(workspace,monkeypatch):
    monkeypatch.setattr(budget,'_connect',lambda:workspace)
    monkeypatch.setattr(settings,'_connect',lambda:workspace)
    monkeypatch.setenv('AI_TENANT_SPEND_LIMITS_MICROUSD',json.dumps({A:1000}))
    monkeypatch.setenv('AI_MODEL_PRICES_MICROUSD_PER_MILLION',json.dumps({
        'a': {'input':1_000_000,'output':1_000_000},
        'b': {'input':2_000_000,'output':2_000_000},
        'gpt-6.2-sol': None,
    }))
    budget.ensure_schema(workspace)
    return workspace


def test_owner_updates_one_limit_and_models_modes_share_balance(company):
    with company.cursor() as cur:
        assert budget.company_limit_status(cur,A)=={
            'cap_microusd':1000,'remaining_microusd':1000,'ceiling_microusd':1000,'revision':''}
        for amount in (0,True,-1,1001):
            with pytest.raises(TenantLinearError,match='outside_company_ceiling'):
                budget.set_company_limit(cur,A,11,amount,'')
        saved=budget.set_company_limit(cur,A,11,800,'')
        with pytest.raises(TenantLinearError,match='ai_spend_limit_changed'):
            budget.set_company_limit(cur,A,11,990,'')
        assert budget.reserve(cur,A,'manual-a','operator_copilot','a',400)
    budget.settle(A,'manual-a',{'input_tokens':400,'output_tokens':0,'total_tokens':400})
    with company.cursor() as cur:
        assert budget.company_limit_status(cur,A)['remaining_microusd']==400
        with pytest.raises(TenantLinearError,match='ai_spend_budget_exhausted'):
            budget.reserve(cur,A,'auto-over','instagram_automatic','b',201)
        assert budget.reserve(cur,A,'auto-b','instagram_automatic','b',200)
        assert budget.company_limit_status(cur,A)=={**saved,'remaining_microusd':0}
        with pytest.raises(TenantLinearError,match='ai_spend_budget_exhausted'):
            budget.reserve(cur,A,'review-over','operator_copilot','a',1)
    provider=Mock(side_effect=AssertionError('blocked work must not use provider'))
    for model in ('gpt-6.2-sol','unknown-model'):
        with pytest.raises(TenantLinearError,match='ai_spend_price_unknown'):
            budget.account_response(A,'same-'+model,'operator_copilot',provider,'synthetic',model,'reply',[],'')
    provider.assert_not_called()


def test_company_budget_endpoint_rechecks_owner_and_only_changes_budget(company,monkeypatch):
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
    company.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,permissions)
                       VALUES(%s,77,'admin','["dialogs"]')""",(A,))
    company.commit()
    origin='https://crm.test'
    app=web.Application()
    app.router.add_route('*','/settings',handler(
        lambda r:{**PROFILE,'role':'owner','telegram_id':int(r.headers.get('X-Synthetic-Actor','11'))},
        origin,logging.getLogger(__name__),settings=True))
    async def flow():
        async with TestClient(TestServer(app)) as client:
            data={'action':'save_spend_limit','cap_microusd':900,'revision':'','expected_tenant_id':A,'expected_user_id':11}
            response=await client.post('/settings',json={**data,'expected_user_id':77},
                                       headers={'Origin':origin,'X-Synthetic-Actor':'77'})
            assert response.status==403
            response=await client.post('/settings',json={**data,'model':'unexpected'},headers={'Origin':origin})
            assert response.status==400
            response=await client.post('/settings',json=data,headers={'Origin':'https://unrelated.test'})
            assert response.status==403
            response=await client.post('/settings',json=data,headers={'Origin':origin})
            assert response.status==200
            json_result=await response.json()
            assert json_result['company_spend_limit']['cap_microusd']==900
            assert (await (await client.get('/settings')).json())['company_spend_limit']==json_result['company_spend_limit']
            assert not company.execute("SELECT tenant_id FROM saas_tenant_integrations WHERE provider='chat_ai'")
    asyncio.run(flow())


def test_standard_catalog_covers_all_confirmed_models(company,monkeypatch):
    monkeypatch.delenv('AI_MODEL_PRICES_MICROUSD_PER_MILLION')
    ids={'gpt-4.1','gpt-4.1-2025-04-14','gpt-5.4','gpt-5.4-mini','gpt-5.4-nano','gpt-5.4-pro',
         'gpt-5.5','gpt-5.5-pro','gpt-5.6-luna','gpt-5.6-sol','gpt-5.6-terra','gpt-6-astra','gpt-6-luna',
         'gpt-6-sol','gpt-6.1-sol','gpt-6.1-terra','gpt-6.2-astra','gpt-6.2-sol'}
    for model in ids:
        input_rate,output_rate=budget.standard_response_fallback(model)
        assert 0 < input_rate <= output_rate
    assert budget.standard_response_fallback('gpt-6.2-sol-new-snapshot') is None


def test_paid_response_pins_standard_and_releases_proven_pre_send_refusal(company,monkeypatch):
    monkeypatch.setenv('AI_TENANT_SPEND_LIMITS_MICROUSD',json.dumps({A:10_000_000}))
    provider=Mock(return_value=('Test draft',{'input_tokens':10,'output_tokens':5,'total_tokens':15}))
    assert budget.account_response(A,'op','operator_copilot',provider,'key','gpt-6-luna','reply',[],'')=='Test draft'
    assert provider.call_args.kwargs['service_tier']=='default'
    with pytest.raises(TenantLinearError,match='ai_spend_request_already_used'):
        budget.account_response(A,'op','operator_copilot',provider,'key','gpt-6-luna','reply',[],'')
    provider.assert_called_once()
    def no_dispatch(*args,**kwargs):
        kwargs['before_dispatch']({})
        pytest.fail('Guard failure must prevent dispatch')
    with pytest.raises(TenantLinearError,match='synthetic_denied'):
        def guard(_wire):
            raise TenantLinearError('synthetic_denied',403)
        budget.account_response(A,'stale','active_primary',no_dispatch,'key','gpt-6-luna','reply',[],'',before_dispatch=guard)
    observed=company.execute("SELECT call_key,state FROM saas_ai_spend_reservations ORDER BY call_key")
    assert observed==[{'call_key':'op','state':'settled'},{'call_key':'stale','state':'released'}]


def test_one_monthly_balance_and_actual_model_breakdown(company,monkeypatch):
    monkeypatch.setenv('AI_TENANT_MONTHLY_SPEND',json.dumps({A:True}))
    with company.cursor() as cur:
        start,end=budget.month_bounds(cur)
        assert start<end
        assert budget.reserve(cur,A,'prior-month','instagram_automatic','a',800)
        cur.execute("""UPDATE saas_ai_spend_reservations SET created_at=%s::timestamptz-interval '1 second'
            WHERE tenant_id=%s::uuid AND call_key='prior-month'""",(start,A))
        with pytest.raises(TenantLinearError,match='ai_spend_budget_exhausted'):
            budget.reserve(cur,A,'cross-boundary','instagram_automatic','b',101)
    budget.settle(A,'prior-month',{'input_tokens':800,'output_tokens':0,'total_tokens':800})
    with company.cursor() as cur:
        assert budget.reserve(cur,A,'this-period-manual','operator_copilot','a',100)
        assert budget.reserve(cur,A,'this-period-auto','instagram_automatic','b',200)
    budget.settle(A,'this-period-manual',{'input_tokens':60,'output_tokens':0,'total_tokens':60})
    company.commit()
    with company.cursor() as cur:
        assert budget.company_limit_status(cur,A)['remaining_microusd']==540
        assert budget.monthly_breakdown(cur,A)=={'period_start':start.isoformat(),'period_end':end.isoformat(),
            'basis':'settled_crm_charge','models':[{'model':'a','actual_microusd':60}],
            'functions':[{'function':'copilot','actual_microusd':60,'models':[{'model':'a','actual_microusd':60}]}]}
        with pytest.raises(TenantLinearError,match='ai_spend_budget_exhausted'):
            budget.reserve(cur,A,'any-model-denied','operator_copilot','a',541)
    budget.settle(A,'this-period-auto',{'input_tokens':100,'output_tokens':0,'total_tokens':100})
    with company.cursor() as cur:
        assert budget.company_limit_status(cur,A)['remaining_microusd']==740
        assert budget.monthly_breakdown(cur,A)['models']==[
            {'model':'b','actual_microusd':200},{'model':'a','actual_microusd':60}]
        assert budget.monthly_breakdown(cur,A)['functions']==[
            {'function':'automatic_replies','actual_microusd':200,'models':[{'model':'b','actual_microusd':200}]},
            {'function':'copilot','actual_microusd':60,'models':[{'model':'a','actual_microusd':60}]}]
        assert budget.reserve(cur,A,'legacy-chat:example','operator_copilot','a',30)
    budget.settle(A,'legacy-chat:example',{'input_tokens':20,'output_tokens':0,'total_tokens':20})
    with company.cursor() as cur:
        report=budget.monthly_breakdown(cur,A)
        assert sum(row['actual_microusd'] for row in report['models']) == sum(
            row['actual_microusd'] for row in report['functions']) == 280
        assert [r['function'] for r in report['functions']]==['automatic_replies','copilot','chat_ai']
        assert 'legacy-chat' not in repr(report)


def test_monthly_cutover_is_exact_and_never_releases_unknown_history(company,monkeypatch):
    with company.cursor() as cur:
        start,_=budget.month_bounds(cur)
        assert budget.reserve(cur,A,'old-charge','operator_copilot','a',700)
        assert budget.reserve(cur,A,'old-unknown','instagram_automatic','a',290)
        cur.execute("""UPDATE saas_ai_spend_reservations SET created_at=%s::timestamptz-interval '1 second',
            state=CASE WHEN call_key='old-unknown' THEN 'unknown' ELSE 'settled' END,
            actual_microusd=CASE WHEN call_key='old-charge' THEN 700 ELSE NULL END
            WHERE tenant_id=%s::uuid""",(start,A))
        for setting in ('{}',json.dumps({A:"true"}),json.dumps({'other':True})):
            monkeypatch.setenv('AI_TENANT_MONTHLY_SPEND',setting)
            assert budget.company_limit_status(cur,A)['remaining_microusd']==10
            with pytest.raises(TenantLinearError,match='ai_spend_budget_exhausted'):
                budget.reserve(cur,A,'new-charge','instagram_automatic','a',11)
        monkeypatch.setenv('AI_TENANT_MONTHLY_SPEND',json.dumps({A:True}))
        assert budget.company_limit_status(cur,A)['remaining_microusd']==710
        with pytest.raises(TenantLinearError,match='ai_spend_budget_exhausted'):
            budget.reserve(cur,A,'new-charge','instagram_automatic','a',711)
        assert budget.reserve(cur,A,'new-charge','instagram_automatic','a',100)
        assert budget.monthly_breakdown(cur,A)['models']==[]
        monkeypatch.delenv('AI_TENANT_MONTHLY_SPEND')
        assert budget.company_limit_status(cur,A)['remaining_microusd']==0
