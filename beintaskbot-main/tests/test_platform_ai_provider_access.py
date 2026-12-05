import asyncio
import json
from unittest.mock import Mock

import pytest
from aiohttp import web

from tenant_linear_policy import TenantLinearError
from tenant_platform_ai_access import platform_catalog,private_handler,provider_admin

TENANT='00000000-0000-4000-8000-000000000100'


@pytest.mark.parametrize('role',['owner','admin','employee'])
def test_private_provider_routes_deny_customer_roles_before_read_or_write(monkeypatch,role):
    monkeypatch.setenv('AI_PLATFORM_PROVIDER_ADMIN_IDS','90')
    call=Mock()
    async def implementation(request):
        call(request)
        return web.json_response({'success':True})
    profile={'tenant_id':TENANT,'role':role,'telegram_id':91,'active':True}
    request=object()
    denied=asyncio.run(private_handler(lambda _:profile,implementation)(request))
    assert denied.status==403
    assert json.loads(denied.text)['error']=='platform_provider_admin_required'
    assert denied.headers['Cache-Control']=='no-store'
    call.assert_not_called()


def test_platform_admin_is_explicit_and_revocable(monkeypatch):
    monkeypatch.setenv('AI_PLATFORM_PROVIDER_ADMIN_IDS','90')
    assert not provider_admin({'tenant_id':TENANT,'telegram_id':90,'active':False})
    assert provider_admin({'tenant_id':TENANT,'telegram_id':90,'active':True,'role':'worker'})
    assert not provider_admin({'tenant_id':TENANT,'telegram_id':91,'active':True,'role':'owner','platform_provider_admin':True})
    monkeypatch.delenv('AI_PLATFORM_PROVIDER_ADMIN_IDS')
    assert not provider_admin({'telegram_id':90,'active':True,'role':'owner'})


def test_platform_model_diagnostic_is_list_only_and_never_returns_key(monkeypatch):
    monkeypatch.setenv('AI_PLATFORM_PROVIDER_ADMIN_IDS','90')
    monkeypatch.setenv('AI_AGENTS_PLATFORM_ENABLED','1')
    monkeypatch.setenv('AI_AGENTS_PLATFORM_MODELS','["gpt-4.1-2025-04-14"]')
    monkeypatch.setenv('OPENAI_API_KEY','synthetic-not-a-real-key')
    monkeypatch.setenv('AI_AGENTS_PLATFORM_DEFAULT_TOKEN_LIMIT','2300')
    monkeypatch.setenv('AI_AGENTS_PLATFORM_TENANT_TOKEN_LIMITS','{}')
    list_only=Mock(return_value=['gpt-4.1-2025-04-14','gpt-6.2-sol'])
    monkeypatch.setattr('tenant_chat_ai_provider.list_models',list_only)
    refused={'tenant_id':TENANT,'telegram_id':91,'role':'owner','active':True}
    with pytest.raises(TenantLinearError,match='platform_provider_admin_required'):
        platform_catalog(refused)
    list_only.assert_not_called()
    result=platform_catalog({**refused,'telegram_id':90})
    assert result['status']=='listed'
    assert result['model_ids']==['gpt-4.1-2025-04-14','gpt-6.2-sol']
    assert 'gpt-6.2-sol' not in {option['id'] for option in result['configured_models']}
    assert not result['generation_access_verified'] and result['tenant_token_cap']==2300
    assert 'synthetic-not-a-real-key' not in json.dumps(result)
    list_only.assert_called_once_with('synthetic-not-a-real-key')
