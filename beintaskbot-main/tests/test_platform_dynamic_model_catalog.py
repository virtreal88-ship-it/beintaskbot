from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import Mock

import pytest

import tenant_platform_model_catalog as catalog
import tenant_ai_agent_key_policy as policy
from tenant_chat_ai_provider import ChatAIProviderError

TENANT='00000000-0000-4000-8000-000000000100'


@pytest.fixture
def platform(monkeypatch):
    for attr,value in {'_signature':None,'_model_ids':(),'_audio_ids':(),'_deadline':0.0,
        '_next_attempt':0.0,'_busy':False,'_revision':0}.items():
        monkeypatch.setattr(catalog,attr,value)
    clock=[1000.0]
    monkeypatch.setattr(catalog,'monotonic',lambda:clock[0])
    env={'AI_PLATFORM_DYNAMIC_CATALOG':'1','AI_AGENTS_PLATFORM_ENABLED':'true',
         'OPENAI_API_KEY':'synthetic-platform','AI_AGENTS_PLATFORM_MODELS':'["gpt-4.1-2025-04-14"]',
         'AI_AGENTS_PLATFORM_DEFAULT_MODEL':'gpt-4.1-2025-04-14',
         'AI_TENANT_SPEND_LIMITS_MICROUSD':'{"'+TENANT+'":10000000}'}
    for key,value in env.items():
        monkeypatch.setenv(key,value)
    discover=Mock(return_value=['gpt-6.2-sol','gpt-realtime-2.1','gpt-56-new-unpriced'])
    monkeypatch.setattr('tenant_chat_ai_provider.list_models',discover)
    return clock,discover


def test_catalog_is_discovered_without_manual_server_model_entry(platform):
    _,get=platform
    assert not catalog.available()
    assert not policy.platform_model_allowed('gpt-4.1-2025-04-14')
    assert policy.choose_api_credential(TENANT,'synthetic','instagram','old-byok','gpt-6.2-sol')==('','platform')
    get.assert_not_called()
    assert catalog.refresh()==('gpt-6.2-sol',)
    assert catalog.available() and catalog.revision() is not None
    assert policy.platform_model_allowed('gpt-6.2-sol') and not policy.platform_model_allowed('gpt-56-new-unpriced')
    assert {x['id'] for x in policy.platform_model_choices()}=={'gpt-6.2-sol'}
    for route in ('connect','instagram','tiktok','operator_widget'):
        assert policy.choose_api_credential(TENANT,'synthetic',route,'old-byok','gpt-6.2-sol')==('synthetic-platform','platform')
        assert policy.choose_api_credential('no-tariff','synthetic',route,'old-byok','gpt-6.2-sol')==('','platform')
        assert policy.choose_api_credential(TENANT,'synthetic',route,'old-byok','gpt-4.1-2025-04-14')==('','platform')
    get.assert_called_once_with('synthetic-platform',max_models=2000,include_audio=True)


def test_snapshot_expires_and_revocation_or_key_rotation_fails_closed(platform,monkeypatch):
    clock,get=platform
    catalog.refresh()
    valid=catalog.revision()
    clock[0]+=catalog.REFRESH_SECONDS+1
    get.side_effect=TimeoutError()
    assert catalog.refresh()==('gpt-6.2-sol',) and catalog.revision()==valid
    clock[0]+=catalog.TTL_SECONDS+1
    assert not catalog.available() and catalog.refresh()==()
    get.side_effect=None
    monkeypatch.setenv('OPENAI_API_KEY','rotated-key')
    assert not catalog.available()
    assert catalog.refresh()==('gpt-6.2-sol',) and catalog.revision()!=valid
    clock[0]+=catalog.REFRESH_SECONDS+1
    get.side_effect=ChatAIProviderError(403,'project_access')
    assert not catalog.refresh() and catalog.revision() is None
    monkeypatch.setenv('AI_AGENTS_PLATFORM_ENABLED','false')
    assert catalog.enabled() and policy.choose_api_credential(TENANT,'agent','instagram','legacy','gpt-6.2-sol')==('','platform')


def test_refresh_single_flight_and_empty_result_is_authoritative(platform):
    clock,get=platform
    entered=Event();release=Event()
    def list_models(*args,**kwargs):
        entered.set()
        assert release.wait(5)
        return []
    get.side_effect=list_models
    with ThreadPoolExecutor(max_workers=2) as pool:
        worker=pool.submit(catalog.refresh)
        assert entered.wait(5)
        assert pool.submit(catalog.refresh).result(5)==()
        assert not catalog.available()
        release.set()
        assert worker.result(5)==()
    assert catalog.available()
    assert not policy.platform_service_ready()
    get.assert_called_once()
    before=catalog.revision()
    clock[0]+=catalog.REFRESH_SECONDS+1
    get.side_effect=None
    catalog.refresh()
    assert catalog.revision()!=before


def test_existing_rollout_off_keeps_legacy_behavior(platform,monkeypatch):
    _,get=platform
    monkeypatch.setenv('AI_PLATFORM_DYNAMIC_CATALOG','false')
    assert policy.platform_model_allowed('gpt-4.1-2025-04-14')
    assert not policy.platform_model_allowed('gpt-6.2-sol')
    assert policy.choose_api_credential(TENANT,'agent','instagram','legacy','gpt-6.2-sol')==('legacy','company')
    get.assert_not_called()


def test_refresh_does_not_silently_change_an_existing_default_agent(platform):
    clock,get=platform
    get.return_value=['gpt-6.2-sol','gpt-4.1-2025-04-14','gpt-6-luna']
    catalog.refresh()
    assert policy.platform_model()=='gpt-4.1-2025-04-14'
    assert policy.choose_api_credential(TENANT,'agent','connect','legacy','')==('synthetic-platform','platform')
    clock[0]+=catalog.REFRESH_SECONDS+1
    get.return_value=['gpt-6.2-sol','gpt-6-luna']
    catalog.refresh()
    assert policy.platform_service_ready()
    assert policy.platform_model()==''
    assert policy.choose_api_credential(TENANT,'agent','connect','legacy','')==('','platform')
    assert policy.choose_api_credential(TENANT,'agent','connect','legacy','gpt-6.2-sol')==('synthetic-platform','platform')

def test_audio_capability_has_own_fresh_catalogue_and_is_not_a_text_choice(platform,monkeypatch):
    _,discover=platform
    discover.return_value=['gpt-6.2-sol','whisper-1','gpt-4o-mini-transcribe','arbitrary']
    catalog.refresh()
    assert catalog.current()==('gpt-6.2-sol',)
    assert catalog.audio_models()==('gpt-4o-mini-transcribe','whisper-1')
    monkeypatch.setenv('OPENAI_API_KEY','new-synthetic-key')
    assert catalog.audio_models()==()
