"""Bounded provider metadata cache shared by model selection and execution.

Refreshes perform GET only, outside hot request or database lock paths.
A model needs both current provider visibility and a known charge estimate;
that is catalogue capability, not a customer or channel permission.
"""
import asyncio
import hashlib
import os
from threading import Lock
from time import monotonic

REFRESH_SECONDS=60
TTL_SECONDS=15*60
_guard=Lock()
_signature=None
_model_ids=()
_audio_ids=()
_deadline=0.0
_next_attempt=0.0
_busy=False
_revision=0


def enabled():
    return str(os.environ.get('AI_PLATFORM_DYNAMIC_CATALOG') or '').strip().lower() in {'1','true','yes','on'}


def _key():
    platform=str(os.environ.get('AI_AGENTS_PLATFORM_ENABLED') or '').strip().lower() in {'1','true','yes','on'}
    return (os.environ.get('OPENAI_API_KEY') or '') if platform else ''


def _identity(key):
    return hashlib.sha256(key.encode()).digest() if key else None


def current():
    """A read-only in-process snapshot; never performs provider I/O."""
    if not enabled():
        return ()
    key=_key()
    identity=_identity(key)
    with _guard:
        return _model_ids if identity and identity==_signature and monotonic()<_deadline else ()


def audio_models():
    """Current credential-bound discovery, separate from selectable text models."""
    identity=_identity(_key()) if enabled() else None
    with _guard:
        return _audio_ids if identity and identity==_signature and monotonic()<_deadline else ()


def revision():
    identity=_identity(_key()) if enabled() else None
    with _guard:
        return _revision if identity and identity==_signature and monotonic()<_deadline else None


def available():
    return revision() is not None


def _candidates(ids):
    from tenant_ai_agent_models import _supported
    from tenant_ai_spend_budget import price,standard_response_fallback
    return tuple(sorted({ident for ident in ids if isinstance(ident,str) and _supported(ident)
                         and (price(ident) or standard_response_fallback(ident))}))


def refresh():
    """Single flight. Dropping or rotating credentials invalidates the cached IDs."""
    from tenant_chat_ai_provider import ChatAIProviderError,list_models
    global _signature,_model_ids,_audio_ids,_deadline,_next_attempt,_busy,_revision
    if not enabled():
        return ()
    key=_key()
    identity=_identity(key)
    if not identity:
        return ()
    with _guard:
        now=monotonic()
        if identity!=_signature:
            _signature,_model_ids,_audio_ids,_deadline,_next_attempt=identity,(),(),0.0,0.0
            _revision+=1
        if _busy or now<_next_attempt:
            return _model_ids if now<_deadline else ()
        _busy=True
    try:
        from tenant_ai_asr_model import MODELS
        models=list_models(key,max_models=2000,include_audio=True)
        ids=_candidates(models)
        audio=tuple(sorted(set(models)&set(MODELS)))
    except ChatAIProviderError as error:
        with _guard:
            if _signature==identity and error.status_code in (401,403):
                _model_ids,_audio_ids,_deadline=(),(),0.0
                _revision+=1
        return current()
    except Exception:
        return current()
    else:
        with _guard:
            if _signature==identity and _identity(_key())==identity:
                if ids!=_model_ids or audio!=_audio_ids or monotonic()>=_deadline:
                    _revision+=1
                _model_ids,_audio_ids,_deadline=ids,audio,monotonic()+TTL_SECONDS
        return current()
    finally:
        with _guard:
            if _signature==identity:
                _next_attempt=monotonic()+REFRESH_SECONDS
            _busy=False


def registered_choices():
    from tenant_ai_agent_models import _choice
    return [{**_choice(ident),'source':'platform'} for ident in current()]



async def deliver():
    if enabled():
        await asyncio.to_thread(refresh)
