"""Tenant cookie authentication; current membership is never cached here."""
import hashlib
import hmac
import re
import time

import psycopg
from tenant_push_binding import BINDING_COOKIE, BINDING_TTL, DEVICE_COOKIE
from worker_crm_capacity import CapacityUnavailable, db_scope
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Protocol

COOKIE_NAME = "csa_tenant_session"
TTL_SECONDS = 8 * 60 * 60


class CookieRequest(Protocol):
    cookies: Mapping[str, str]


@dataclass(frozen=True)
class TenantBrowserSession:
    secret: Callable[[], str]
    member: Callable[[str, int], dict | None]
    identity_allowed: Callable[[str, int], bool]
    membership_error: type[Exception]
    clock: Callable[[], float] = time.time
    create_session: Callable[..., object] | None = None
    session_active: Callable[..., bool] | None = None
    legacy_session_allowed: Callable[..., bool] | None = None

    def _signature(self, payload: str) -> str:
        key = hashlib.sha256(f"tenant-session:{self.secret()}".encode("utf-8")).digest()
        return hmac.new(key, payload.encode("utf-8"), hashlib.sha256).hexdigest()

    def issue(self, tenant_id: str, chat_id: int, *, credential_fingerprint: str | None = None,
              source_session: dict | None = None, revoke_source: bool = False,
              previous_browser: dict | None = None, previous_device: dict | None = None,
              work_login: bool = False) -> str:
        """Issue a signed cookie; new production cookies are revocable by session ID."""
        expires_at = int(self.clock()) + TTL_SECONDS
        payload = f"{str(tenant_id)}.{int(chat_id)}.{expires_at}"
        if (credential_fingerprint is not None or source_session is not None or revoke_source) and (
                not self.create_session or int(chat_id) <= 0):
            raise self.membership_error('Giriş məlumatları dəyişib. Yenidən daxil olun.')
        if self.create_session:
            sid = str(uuid.uuid4())
            if int(chat_id) > 0:
                credentials = ({'credential_fingerprint': credential_fingerprint}
                               if credential_fingerprint is not None else {})
                if source_session is not None:
                    credentials['source_session'] = source_session
                if revoke_source:
                    credentials['revoke_source'] = True
                if previous_browser:
                    credentials['previous_browser'] = previous_browser
                if previous_device:
                    credentials['previous_device'] = previous_device
                if work_login:
                    credentials['work_login'] = True
                self.create_session(session_id=sid, tenant_id=str(tenant_id), actor_id=int(chat_id),
                                    expires_at=expires_at, **credentials)
            payload = f"{payload}.{sid}"
        return f"{payload}.{self._signature(payload)}"

    def signed_source(self, request: CookieRequest) -> dict | None:
        """Verify the cookie alone; session writes must also lock its live DB row."""
        parts = self._signed_identity(request)
        if not parts or parts[1] <= 0:
            return None
        tenant, actor, sid = parts
        return {'tenant_id': tenant, 'actor_id': actor, 'session_id': sid}

    def issue_push_binding(self, source: dict | None, device_id: str) -> str | None:
        """Remember the permission to display generic notices after CRM login expires."""
        if not source or not source.get('session_id') or not re.fullmatch(r'[0-9a-f]{64}', device_id):
            return None
        expires = int(self.clock()) + BINDING_TTL
        payload = f"{source['tenant_id']}.{source['actor_id']}.{source['session_id']}.{device_id}.{expires}"
        return f"{payload}.{self._signature('push-binding:' + payload)}"

    def push_binding(self, request: CookieRequest) -> dict | None:
        raw = request.cookies.get(BINDING_COOKIE) or ''
        if len(raw) > 250:
            return None
        try:
            payload, signature = raw.rsplit('.', 1)
            tenant, actor, session_id, device, expires = payload.split('.')
            if (device != request.cookies.get(DEVICE_COOKIE) or not re.fullmatch(r'[0-9a-f]{64}', device)
                    or not hmac.compare_digest(self._signature('push-binding:' + payload), signature)
                    or int(expires) <= int(self.clock()) or int(actor) <= 0):
                return None
            return {'tenant_id': str(uuid.UUID(tenant)), 'actor_id': int(actor),
                    'session_id': str(uuid.UUID(session_id)), 'device_id': device}
        except (TypeError, ValueError):
            return None

    def _signed_identity(self, request: CookieRequest) -> tuple[str, int, str] | None:
        raw = str(request.cookies.get(COOKIE_NAME) or "")
        try:
            parts = raw.rsplit(".", 4)
            if len(parts) == 5:
                tenant_id, chat_raw, expires_raw, sid, signature = parts
                payload = f"{tenant_id}.{chat_raw}.{expires_raw}.{sid}"
                uuid.UUID(sid)
            else:
                tenant_id, chat_raw, expires_raw, signature = raw.rsplit(".", 3)
                sid = ""
                payload = f"{tenant_id}.{chat_raw}.{expires_raw}"
            uuid.UUID(tenant_id)
            if not hmac.compare_digest(self._signature(payload), signature):
                return None
            if int(expires_raw) < int(self.clock()):
                return None
            chat_id = int(chat_raw)
            return (tenant_id, chat_id, str(uuid.UUID(sid)) if sid else '') if chat_id else None
        except (TypeError, ValueError):
            return None

    def identity(self, request: CookieRequest) -> tuple[str, int] | None:
        parts = self._signed_identity(request)
        if not parts:
            return None
        tenant_id, chat_id, sid = parts
        # Both cookie formats check current global account eligibility.
        # Legacy cookies additionally respect the actor-specific recovery
        # fence; Telegram-only identities retain their existing access.
        if chat_id > 0 and not sid and self.legacy_session_allowed:
            try:
                if not self.legacy_session_allowed(actor_id=chat_id):
                    return None
            except psycopg.OperationalError as exc:
                if db_scope.get():
                    raise CapacityUnavailable() from exc
                return None
            except Exception:
                return None
        if chat_id <= 0 and not self.identity_allowed(tenant_id, chat_id):
            return None
        if sid and chat_id > 0 and self.session_active:
            try:
                if not self.session_active(session_id=sid, tenant_id=tenant_id, actor_id=chat_id):
                    return None
            except psycopg.OperationalError as exc:
                if db_scope.get():
                    raise CapacityUnavailable() from exc
                return None
            except Exception:
                # A failed status/revocation lookup cannot fall back to a
                # signed-cookie identity or expose backend error details.
                return None
        return (tenant_id, chat_id) if chat_id else None

    def session_id(self, request: CookieRequest) -> str | None:
        identity = self.identity(request)
        if not identity: return None
        try:
            parts = str(request.cookies.get(COOKIE_NAME) or "").rsplit(".", 4)
            return str(uuid.UUID(parts[3])) if len(parts) == 5 else None
        except (TypeError, ValueError, IndexError):
            return None

    def source(self, request: CookieRequest) -> dict | None:
        """An internal proof for atomically rechecking session-based actions."""
        identity = self.identity(request)
        if not identity or identity[1] <= 0:
            return None
        return self.signed_source(request)

    def profile(self, request: CookieRequest, *, owner_only: bool = False) -> dict | None:
        identity = self.identity(request)
        if not identity:
            return None
        try:
            profile = self.member(*identity)
        except self.membership_error:
            return None
        if not profile or (owner_only and profile.get("role") != "owner"):
            return None
        return profile
