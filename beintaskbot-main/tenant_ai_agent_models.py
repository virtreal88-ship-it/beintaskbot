"""Project-scoped OpenAI catalogue for AI Agents."""
from collections import OrderedDict
from hashlib import sha256
import json
import re
from threading import Lock
from time import monotonic

import requests

from tenant_chat_ai_provider import ChatAIProviderError, list_models
from tenant_platform import _fernet


_TTL = 900
_RETRY = 45
_MAX_KEYS = 128
_cache = OrderedDict()
_lock = Lock()
_specialized = re.compile(r'(?:^|[-_.])(audio|realtime|transcribe|tts|image|search|computer|cyber|rosalind)(?:$|[-_.])')
_reasoning = {'gpt-6-luna': 'none, low, medium, high, xhigh, max',
              'gpt-6.1-terra': 'none, low, medium, high, xhigh, max',
              'gpt-6.2-sol': 'low, medium, high, xhigh, max',
              'gpt-6.2-astra': 'low, medium, high, xhigh, max'}


def legacy(model):
    return model == 'gpt-4o' or model.startswith('gpt-4o-')


def company_ready(integration):
    meta = integration.get('metadata') or {}
    return bool(integration.get('secrets') and meta.get('enabled') is True and meta.get('consent') is True)


def _identity(tenant, integration):
    return str(tenant), sha256(bytes(integration['secrets'])).digest()


def _supported(model):
    return (not legacy(model) and not _specialized.search(model)
            and bool(re.match(r'^(gpt-[45](?:[.-]|$)|gpt-[6-9][0-9]*(?:[.-]|$)|o[134](?:-|$))', model)))


def _choice(model):
    label = re.sub(r'^gpt-([0-9.]+)-?(.*)$',
                   lambda match: ('GPT-' + match[1].rstrip('.') + ' ' + match[2].replace('-', ' ').title()).strip(), model)
    return {'id': model, 'label': label, 'source': 'company',
            **({'reasoning_levels': _reasoning[model].split(', ')} if model in _reasoning else {})}


def company_catalog(tenant, integration):
    if not company_ready(integration):
        return []
    identity = _identity(tenant, integration)
    with _lock:
        now = monotonic()
        cached, until = _cache.get(identity, ((), 0))
        if until > now:
            return [_choice(model) for model in cached]
        # Concurrent editor requests use the last result while this one refreshes.
        _cache[identity] = (cached, now + _RETRY)
        _cache.move_to_end(identity)
        while len(_cache) > _MAX_KEYS:
            _cache.popitem(last=False)
    try:
        secret = json.loads(_fernet().decrypt(bytes(integration['secrets'])))
        if str(secret.get('tenant_id')) != str(tenant) or secret.get('provider') != 'chat_ai':
            raise ValueError('Wrong integration identity')
        models = tuple(model for model in list_models(secret['api_key']) if _supported(model))
        ttl = _TTL
    except (requests.RequestException, ChatAIProviderError, ValueError, KeyError):
        models, ttl = (), _RETRY
    except Exception:
        # Invalid or no longer decryptable stored credentials.
        models, ttl = (), _RETRY
    with _lock:
        if identity in _cache:
            _cache[identity] = (models, monotonic() + ttl)
    return [_choice(model) for model in models]


def validate_cached(tenant, integration, model):
    if not company_ready(integration):
        return False
    with _lock:
        models, expiry = _cache.get(_identity(tenant, integration), ((), 0))
        return monotonic() < expiry and model in models
