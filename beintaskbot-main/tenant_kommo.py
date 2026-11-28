"""Tenant-scoped Kommo OAuth, token refresh and connection HTTP API."""
import asyncio
import logging
import os
import re
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import requests


def _observe_auth(tenant_id: str, failed: bool) -> None:
    # Best effort and non-blocking: the original Kommo result is never changed.
    try:
        from tenant_owner_integration_auth import submit
        submit(tenant_id, 'kommo', failed=failed)
    except Exception:
        return


_rate_lock = threading.Lock()
_next_request: dict[str, float] = {}


def oauth_settings(origin: str, environ: Mapping[str, str] | None = None,
                   error: type[Exception] = ValueError) -> tuple[str, str, str]:
    values = environ if environ is not None else os.environ

    def first(*names: str) -> str:
        for name in names:
            value = str(values.get(name) or "").strip()
            if value:
                return value
        return ""

    client_id = first("KOMMO_OAUTH_CLIENT_ID", "KOMMO_CLIENT_ID", "KOMMO_PUBLIC_CLIENT_ID",
                      "KOMMO_INTEGRATION_CLIENT_ID", "KOMMO_INTEGRATION_ID")
    client_secret = first("KOMMO_OAUTH_CLIENT_SECRET", "KOMMO_CLIENT_SECRET", "KOMMO_PUBLIC_CLIENT_SECRET",
                          "KOMMO_INTEGRATION_CLIENT_SECRET", "KOMMO_SECRET_KEY")
    redirect_uri = first("KOMMO_OAUTH_REDIRECT_URI", "KOMMO_REDIRECT_URI",
                         "KOMMO_OAUTH_REDIRECT_URL", "KOMMO_REDIRECT_URL") \
        or f"{origin}/api/platform/integrations/kommo/callback"
    if not client_id or not client_secret:
        missing = []
        if not client_id:
            missing.append("KOMMO_OAUTH_CLIENT_ID")
        if not client_secret:
            missing.append("KOMMO_OAUTH_CLIENT_SECRET")
        raise error(
            "Kommo bağlantısı hələ aktiv deyil. Railway-də public Kommo inteqrasiyasının "
            f"{', '.join(missing)} dəyişənini əlavə edin və deploy edin."
        )
    return client_id, client_secret, redirect_uri


def callback_domain(value: str, error: type[Exception] = ValueError) -> str:
    raw = str(value or "").strip().lower()
    if not raw:
        raise error("Kommo hesab ünvanı cavabda yoxdur.")
    parsed = urlparse(raw if "://" in raw else f"https://{raw}")
    try:
        hostname = parsed.hostname or ""
        has_credentials = parsed.username is not None or parsed.password is not None
        has_port = parsed.port is not None
    except ValueError as exc:
        raise error("Kommo hesab ünvanı etibarlı deyil.") from exc
    if (has_credentials or has_port or len(hostname) > 253
            or not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+kommo\.com", hostname)):
        raise error("Kommo hesab ünvanı etibarlı deyil.")
    return hostname


def token_is_expiring(value: str, *, now: datetime | None = None) -> bool:
    try:
        expires_at = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        return expires_at <= (now or datetime.now(timezone.utc)) + timedelta(minutes=3)
    except (TypeError, ValueError):
        return True


def wait_slot(account_domain: str) -> None:
    """Serialize each account below Kommo's seven requests per second limit."""
    with _rate_lock:
        now = time.monotonic()
        available_at = _next_request.get(account_domain, now)
        _next_request[account_domain] = max(now, available_at) + (1 / 6)
    delay = max(0.0, available_at - now)
    if delay:
        time.sleep(delay)


@dataclass(frozen=True)
class KommoContext:
    member: Callable[..., dict | None]
    origin: str
    logger: logging.Logger
    platform_error: type[Exception]
    begin_oauth: Callable[..., str]
    consume_oauth_state: Callable[[str], dict | str]
    disconnect_integration: Callable[..., dict]
    credentials: Callable[..., dict]
    replace_tokens: Callable[..., object]
    request_connection: Callable[..., dict]
    save_tokens: Callable[..., object]
    save_workflow: Callable[..., dict]
    update_onboarding: Callable[..., dict]
    append_audit: Callable[..., object]


class TenantKommo:
    def __init__(self, context: KommoContext):
        self.context = context

    def settings(self) -> tuple[str, str, str]:
        return oauth_settings(self.context.origin, error=self.context.platform_error)

    async def request_bound(self, binding, method: str, path: str, *, json_body=None, params=None):
        """Single-attempt transport for a caller holding integration/access locks.

        Never refresh or retry here: token persistence could deadlock those locks,
        and replay after a lost PATCH response could overwrite a newer edit.
        """
        scalar = bool(re.fullmatch(r'(contacts|leads|tasks)/[1-9][0-9]*', path))
        notes = bool(re.fullmatch(r'leads/[1-9][0-9]*/notes', path))
        note = bool(re.fullmatch(r'leads/[1-9][0-9]*/notes/[1-9][0-9]*', path))
        users = (path == 'users' and isinstance(params, dict) and set(params) == {'page', 'limit'}
                 and type(params['page']) is int and 1 <= params['page'] <= 8 and params['limit'] == 250)
        events = (path == 'events' and isinstance(params, dict)
                  and set(params) == {'filter[entity]', 'filter[entity_id]', 'filter[type]', 'limit'}
                  and params['filter[entity]'] == 'lead' and params['filter[type]'] == 'lead_status_changed'
                  and re.fullmatch(r'[1-9][0-9]*', str(params['filter[entity_id]'])) and params['limit'] == 100)
        if binding.provider != 'kommo' or not ((method in ('GET', 'PATCH') and scalar)
                or (method == 'GET' and (notes or note or users or events)) or (method == 'POST' and notes)):
            raise self.context.platform_error('Scalar CRM request is invalid.')
        if params is not None and not (users or events):
            raise self.context.platform_error('Scalar CRM query is invalid.')
        if method == 'POST':
            if (not isinstance(json_body, list) or len(json_body) != 1
                    or not isinstance(json_body[0], dict) or set(json_body[0]) != {'note_type', 'params'}
                    or json_body[0]['note_type'] != 'common' or not isinstance(json_body[0]['params'], dict)
                    or set(json_body[0]['params']) != {'text'}):
                raise self.context.platform_error('CRM note fields are invalid.')
            text = json_body[0]['params']['text']
            if not isinstance(text, str) or not text.strip() or len(text) > 10000 or '\x00' in text:
                raise self.context.platform_error('CRM note text is invalid.')
        fields=set(json_body) if isinstance(json_body,dict) else set()
        if path.startswith('tasks/'):
            allowed={'text'} if fields=={'text'} else {'complete_till'}
        elif path.startswith('leads/') and fields in ({'status_id'},{'pipeline_id','status_id'}):
            # Pipeline moves must carry one explicit mapped stage, never a
            # pipeline alone or mixed text/contact/ownership changes.
            allowed=fields
        else:
            allowed={'name','custom_fields_values'}
        if method == 'PATCH' and (not isinstance(json_body,dict) or not json_body
                or set(json_body)-allowed or any(type(json_body[key]) is not int or json_body[key] <= 0 for key in set(json_body)&{'complete_till','status_id','pipeline_id'})):
            raise self.context.platform_error('Scalar CRM fields are invalid.')
        if method == 'PATCH' and path.startswith('tasks/') and 'text' in json_body and (not isinstance(json_body['text'],str) or len(json_body['text'])>4000 or '\x00' in json_body['text']):
            raise self.context.platform_error('Scalar CRM task text is invalid.')
        def run():
            credentials=self.context.credentials(tenant_id=binding.tenant_id)
            expected_mode='manual' if binding.connection_generation.startswith('kommo_manual:') else 'oauth'
            if (credentials.get('account_domain') != binding.account_id
                    or credentials.get('auth_mode') != expected_mode):
                raise self.context.platform_error('Scalar CRM connection changed.')
            if expected_mode != 'manual' and token_is_expiring(credentials.get('token_expires_at') or ''):
                raise self.context.platform_error('Scalar CRM token requires refresh before delivery.')
            wait_slot(binding.account_id)
            query = {'params': params} if params is not None else {}
            response=requests.request(method, f"https://{binding.account_id}/api/v4/{path}", **query,
                json=json_body, headers={'Authorization':f"Bearer {credentials['access_token']}",
                                         'Accept':'application/json'}, timeout=20, allow_redirects=False)
            if response.status_code == 401:
                _observe_auth(binding.tenant_id, True)
            elif 200 <= response.status_code < 300:
                _observe_auth(binding.tenant_id, False)
            # A redirect is not the authorized exact record, and 307/308 would
            # replay a PATCH automatically. Never follow or accept one here.
            if response.status_code < 200 or response.status_code >= 300:
                # Fixed categories only: never log account, record IDs, URL,
                # credentials, request/response bodies or provider error text.
                category = 'notes' if path.endswith('/notes') else path.split('/', 1)[0]
                logging.getLogger(__name__).warning(
                    'Kommo bound request rejected: status=%s category=%s',
                    response.status_code, category)
                error = self.context.platform_error('Scalar CRM request was not accepted.')
                error.provider_status = response.status_code
                raise error
            payload=response.json() if response.content else {}
            if not isinstance(payload,dict):
                raise self.context.platform_error('Scalar CRM response is invalid.')
            return payload
        return await asyncio.to_thread(run)

    async def request(self, tenant_id: str, method: str, path: str, *,
                      params: dict | None = None, json_body: dict | list | None = None) -> dict:
        def refresh(credentials: dict) -> dict:
            client_id, client_secret, redirect_uri = self.settings()
            response = requests.post(
                f"https://{credentials['account_domain']}/oauth2/access_token",
                json={"client_id": client_id, "client_secret": client_secret,
                      "grant_type": "refresh_token", "refresh_token": credentials["refresh_token"],
                      "redirect_uri": redirect_uri}, timeout=15,
            )
            if response.status_code != 200:
                self.context.logger.warning("Kommo OAuth refresh failed: status=%s", response.status_code)
                if response.status_code == 401:
                    _observe_auth(tenant_id, True)
                raise self.context.platform_error("Kommo bağlantısının vaxtı bitib. Yenidən qoşulun.")
            payload = response.json()
            if not isinstance(payload, dict):
                raise self.context.platform_error("Kommo token cavabı düzgün deyil.")
            self.context.replace_tokens(tenant_id=tenant_id, account_domain=credentials["account_domain"],
                                        token_payload=payload)
            return self.context.credentials(tenant_id=tenant_id)

        def run() -> dict:
            credentials = self.context.credentials(tenant_id=tenant_id)
            message_send = method.upper() == "POST" and path.strip("/").startswith("talks/") and path.strip("/").endswith("/send_message")
            if credentials.get("auth_mode") != "manual" and token_is_expiring(credentials.get("token_expires_at") or ""):
                credentials = refresh(credentials)

            def send(active: dict):
                wait_slot(active["account_domain"])
                return requests.request(
                    method.upper(), f"https://{active['account_domain']}/api/v4/{path.lstrip('/')}",
                    params=params, json=json_body,
                    headers={"Authorization": f"Bearer {active['access_token']}", "Accept": "application/json"},
                    timeout=20,
                )

            response = send(credentials)
            if response.status_code == 401 and credentials.get("auth_mode") != "manual":
                credentials = refresh(credentials)
                response = send(credentials)
            # Only the final result counts: a first 401 followed by a successful
            # token refresh and retry is a recovery/valid connection, not failure.
            if response.status_code == 401:
                _observe_auth(tenant_id, True)
            elif 200 <= response.status_code < 300:
                _observe_auth(tenant_id, False)
            # The chat send endpoint is accepted only on HTTP 202. A generic
            # successful JSON response must never be recorded as a delivered AI reply.
            if message_send and response.status_code != 202:
                self.context.logger.warning("Tenant Kommo send not accepted: tenant=%s status=%s",
                                            tenant_id, response.status_code)
                raise self.context.platform_error("Kommo mesajı qəbul edilmədi. Vəziyyəti yoxlayın.")
            if response.status_code >= 400:
                self.context.logger.warning("Tenant Kommo request failed: tenant=%s status=%s path=%s",
                                            tenant_id, response.status_code, path)
                error = self.context.platform_error("Kommo məlumatları yüklənmədi. Bir az sonra yenidən cəhd edin.")
                error.provider_status = response.status_code
                raise error
            if response.status_code == 204 or not response.content:
                return {}
            payload = response.json()
            if not isinstance(payload, dict):
                return {}
            # Preserve the source of this existing read without adding requests,
            # changing payloads, or trusting provider-supplied metadata. Redirects
            # are compatible with legacy callers but never identity evidence.
            if (method.upper() == 'GET' and path.lstrip('/') in ('contacts', 'leads', 'tasks', 'leads/pipelines')
                    and 200 <= response.status_code < 300
                    and getattr(response, 'history', None) == []):
                from tenant_crm_import_provenance import observe_page
                return observe_page(tenant_id, path.rsplit('/', 1)[-1], credentials, payload)
            return payload

        return await asyncio.to_thread(run)
