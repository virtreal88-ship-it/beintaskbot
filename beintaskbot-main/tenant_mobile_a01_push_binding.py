"""Own-installation FCM binding for ordinary A01 login; no delivery side effects."""
import base64
import hashlib
import hmac
import os
import re
from dataclasses import dataclass
from uuid import UUID

from aiohttp import web
from cryptography.fernet import Fernet
from psycopg.errors import UniqueViolation

from tenant_mobile_a01_login import (Denied, HEADERS, PREFIX, TOKEN, bearer, lock_session,
                                    require_current, require_member)
from worker_crm_capacity import session_io


FCM_TOKEN = re.compile(r'[A-Za-z0-9_:.~-]{32,4096}')
KEY_ENV = 'BEINONE_A01_PUSH_STORAGE_KEY'
ENABLED_ENV = 'BEINONE_A01_PUSH_ENABLED'


@dataclass(frozen=True)
class Storage:
    cipher: Fernet
    key: bytes

    def digest(self, purpose, *parts):
        data = ':'.join((purpose, *map(str, parts))).encode('ascii')
        return hmac.new(self.key, data, hashlib.sha256).digest()


def settings():
    if os.environ.get(ENABLED_ENV) != 'true':
        return None
    try:
        encoded = os.environ.get(KEY_ENV, '').encode('ascii')
        if not encoded:
            # Domain-separated key derived from the existing Worker at-rest
            # encryption secret. No new Firebase or signing credential.
            source = str(os.environ.get('TENANT_ENCRYPTION_KEY') or '').strip().encode('ascii')
            Fernet(source)
            key = hmac.digest(base64.urlsafe_b64decode(source), b'beinone-a01-push-storage-v1', 'sha256')
            encoded = base64.urlsafe_b64encode(key)
        cipher = Fernet(encoded)
        return Storage(cipher, base64.urlsafe_b64decode(encoded))
    except (ValueError, UnicodeError):
        return None


def installation_id(raw):
    try:
        value = UUID(raw)
        if value.version != 4 or str(value) != raw:
            raise ValueError
        return raw
    except (AttributeError, ValueError, TypeError):
        raise Denied(400) from None


def migrate(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_a01_push_installations (
        installation UUID PRIMARY KEY,
        tenant_id UUID NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
        actor_id BIGINT NOT NULL,
        browser_id UUID NOT NULL REFERENCES saas_tenant_browser_sessions(id) ON DELETE CASCADE,
        session_digest TEXT NOT NULL,
        generation UUID NOT NULL,
        encrypted_token BYTEA NOT NULL,
        token_digest BYTEA NOT NULL UNIQUE,
        revoked_at TIMESTAMPTZ,
        expires_at TIMESTAMPTZ NOT NULL
    )""")
    cur.execute("""CREATE INDEX IF NOT EXISTS saas_a01_push_installations_recipient
                   ON saas_a01_push_installations(tenant_id, actor_id) WHERE revoked_at IS NULL""")
    cur.execute("""CREATE INDEX IF NOT EXISTS saas_a01_push_installations_session
                   ON saas_a01_push_installations(session_digest) WHERE revoked_at IS NULL""")


def _preview_secret(store, scope, device):
    key = store.digest('preview', scope.generation, device['installation'], device['tenant_id'],
                       device['actor_id'], device['browser_id'], device['session_digest'],
                       bytes(device['token_digest']).hex())
    return base64.urlsafe_b64encode(key).rstrip(b'=').decode('ascii')


def bind(connect, scope, token, installation, device_token):
    # Account, tenant and browser identity are never accepted from the device.
    store = settings()
    if store is None:
        raise Denied(404)
    installation_id(installation)
    if not isinstance(device_token, str) or not FCM_TOKEN.fullmatch(device_token):
        raise Denied(400)
    digest = scope.digest('session', token)
    fingerprint = store.digest('fcm-registration', device_token)
    with connect() as conn, conn.cursor() as cur:
        actor = lock_session(cur, scope, token)
        cur.execute("""SELECT a.browser_id, b.expires_at FROM saas_a01_mobile_auth a
            JOIN saas_tenant_browser_sessions b ON b.id=a.browser_id WHERE a.digest=%s""", (digest,))
        browser = cur.fetchone()
        if not browser:
            raise Denied(401)
        cur.execute("""SELECT *,expires_at>clock_timestamp() AS current
            FROM saas_a01_push_installations WHERE installation=%s FOR UPDATE""", (installation,))
        old = cur.fetchone()
        if old and (str(old['tenant_id']), int(old['actor_id'])) != (actor['tenant_id'], actor['telegram_id']):
            raise Denied(409)
        if (old and old['current'] and old['revoked_at'] is None and old['session_digest'] == digest
                and hmac.compare_digest(old['token_digest'], fingerprint)):
            return {'preview_token': _preview_secret(store, scope, old)}
        # A previously retired token can be used by the successor app
        # installation only after its old lease was explicitly retired/expired.
        cur.execute("""DELETE FROM saas_a01_push_installations
            WHERE token_digest=%s AND installation<>%s AND (revoked_at IS NOT NULL
              OR expires_at<=clock_timestamp() OR (generation<>%s AND tenant_id=%s AND actor_id=%s))""",
            (fingerprint, installation,scope.generation,actor['tenant_id'],actor['telegram_id']))
        try:
            cur.execute("""INSERT INTO saas_a01_push_installations(
                installation, tenant_id, actor_id, browser_id, session_digest, generation, encrypted_token,
                token_digest, expires_at) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,
                least(%s, clock_timestamp()+interval '7 days'))
                ON CONFLICT (installation) DO UPDATE SET browser_id=EXCLUDED.browser_id,
                  session_digest=EXCLUDED.session_digest,generation=EXCLUDED.generation,encrypted_token=EXCLUDED.encrypted_token,
                  token_digest=EXCLUDED.token_digest,revoked_at=NULL,expires_at=EXCLUDED.expires_at
                WHERE saas_a01_push_installations.tenant_id=EXCLUDED.tenant_id
                  AND saas_a01_push_installations.actor_id=EXCLUDED.actor_id
                RETURNING *""",
                (installation, actor['tenant_id'], actor['telegram_id'], browser['browser_id'], digest,
                 scope.generation, store.cipher.encrypt(device_token.encode('ascii')), fingerprint, browser['expires_at']))
        except UniqueViolation:
            raise Denied(409) from None
        row = cur.fetchone()
        if not row:
            raise Denied(409)
        require_current(scope)
        return {'preview_token': _preview_secret(store, scope, row)}


def retire_session(cur, scope, native_token):
    """Call before committing an explicit native logout, even with push off."""
    cur.execute("""UPDATE saas_a01_push_installations SET revoked_at=clock_timestamp()
        WHERE session_digest=%s AND revoked_at IS NULL""", (scope.digest('session', native_token),))


def lock_preview_device(cur, scope, installation, preview_token):
    """Only for a notice preview (never equivalent to the ordinary bearer).

    Caller must still join the exact notice to this installation, recheck
    current source/dialog/opt-in under lock, and return only display fields.
    """
    store = settings()
    if store is None:
        raise Denied(404)
    installation_id(installation)
    if not isinstance(preview_token, str) or not TOKEN.fullmatch(preview_token):
        raise Denied(401)
    cur.execute("""SELECT * FROM saas_a01_push_installations
        WHERE installation=%s AND generation=%s AND revoked_at IS NULL
          AND expires_at>clock_timestamp() FOR SHARE""", (installation, scope.generation))
    device = cur.fetchone()
    if not device or not hmac.compare_digest(_preview_secret(store, scope, device), preview_token):
        raise Denied(401)
    member = require_member(cur, scope, device['browser_id'])
    if (str(device['tenant_id']), int(device['actor_id'])) != (member['tenant_id'], member['actor_id']):
        raise Denied(403)
    return device


def register_device(app, *, gate, connect, available=None):
    @gate
    async def bind_handler(request, scope):
        if settings() is None or (available is not None and not available(request.app)):
            raise Denied(404)
        if (request.query or request.content_type != 'application/json' or request.content_length is None
                or not 0 < request.content_length <= 4352):
            raise Denied(400)
        token = bearer(request)
        try:
            data = await request.json()
        except (ValueError, UnicodeError):
            raise Denied(400) from None
        if not isinstance(data, dict) or set(data) != {'installation', 'token', 'preview'} or data['preview'] is not True:
            raise Denied(400)
        result = await session_io.run(bind, connect, scope, token, data['installation'], data['token'])
        return web.json_response(result, headers=HEADERS)

    app.router.add_put(PREFIX + '/push/device', bind_handler)
