"""A01 sign-in bound to a current BeinOne browser session and membership."""
import base64
import hashlib
import hmac
import os
import re
import secrets
from dataclasses import dataclass
from functools import wraps
from html import escape
from urllib.parse import urlencode
from uuid import UUID

from aiohttp import web
from aiohttp.web_log import AccessLogger
from psycopg.errors import UndefinedTable

from tenant_linear_policy import TenantLinearError
from tenant_scoped_access import ACTIVE_TENANT_STATUSES
from worker_crm_capacity import CapacityUnavailable, session_io

ORIGIN = 'https://crm.pro.az'
PACKAGE = 'az.pro.beinone.a01'
CERTIFICATE = ('38:A0:07:B4:B1:8E:03:FF:2C:B0:4F:C4:CA:EC:EE:0C:'
               '1C:AF:05:26:7D:1B:D9:52:B9:B2:0C:D1:E5:58:A1:4A')
ADDITIONAL_RELEASE_CERT_ENV = 'BEINONE_A01_ADDITIONAL_CERTIFICATE_SHA256'
CERT_PATTERN = re.compile(r'(?:[0-9A-F]{2}:){31}[0-9A-F]{2}', re.ASCII)
PREFIX = '/api/platform/mobile-native/a01'
CALLBACK = '/mobile-native/a01/oauth/callback'
TOKEN = re.compile(r'[A-Za-z0-9_-]{43}')
STATE = re.compile(r'[A-Za-z0-9_-]{32,128}')
VERIFIER = re.compile(r'[A-Za-z0-9._~-]{43,128}')
HEADERS = {'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer'}
HTML_HEADERS = {**HEADERS, 'Content-Security-Policy':
                "default-src 'none'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"}
# Chromium serializes a form POST's Origin as "null" under no-referrer.
# Send only the origin from consent, never the query containing PKCE state.
CONSENT_HEADERS = {**HTML_HEADERS, 'Referrer-Policy': 'strict-origin'}


def browser_unavailable():
    return web.Response(status=503, content_type='text/html', headers=HTML_HEADERS,
                        text='<!doctype html><html lang="ru"><meta charset="utf-8">'
                             '<title>Вход в BeinOne</title><h1>Вход временно недоступен</h1>'
                             '<p>Вернитесь в приложение BeinOne и повторите вход позже.</p></html>')


class A01AccessLogger(AccessLogger):
    def log(self, request, response, time):
        if (request.path == CALLBACK or request.path.startswith(PREFIX + '/')
                or (request.path == '/login' and request.query.get('next', '').startswith(PREFIX + '/'))):
            self.logger.info('%s %s HTTP %s %.3fs', request.method, request.path, response.status, time)
            return
        super().log(request, response, time)


@dataclass(frozen=True)
class Scope:
    generation: str

    def digest(self, kind, value):
        data = f'beinone-a01-login:{self.generation}:{kind}:{value}'
        return hashlib.sha256(data.encode('ascii')).hexdigest()


def configured():
    if os.environ.get('BEINONE_A01_LOGIN_ENABLED') != 'true':
        return None
    try:
        epoch = UUID(os.environ.get('BEINONE_A01_LOGIN_GENERATION', ''))
        if epoch.version != 4:
            return None
        return Scope(str(epoch))
    except ValueError:
        return None


class Denied(Exception):
    def __init__(self, status):
        self.status = status


def require_current(scope):
    if configured() != scope:
        raise Denied(404)


def require_member(cur, scope, browser_id):
    require_current(scope)
    cur.execute("""SELECT b.tenant_id::text AS tenant_id, b.actor_id
        FROM saas_tenant_browser_sessions b
        JOIN saas_tenant_members m ON m.tenant_id=b.tenant_id AND m.telegram_id=b.actor_id
        JOIN saas_tenants t ON t.id=b.tenant_id
        WHERE b.id=%s AND b.revoked_at IS NULL AND b.expires_at>clock_timestamp()
          AND m.active AND t.status=ANY(%s::text[]) FOR SHARE OF b,m,t""",
                (browser_id, sorted(ACTIVE_TENANT_STATUSES)))
    member = cur.fetchone()
    if not member:
        raise Denied(403)
    cur.execute("""SELECT status, verified_at, disabled_at, force_password_change
        FROM saas_auth_users WHERE actor_id=%s FOR SHARE""", (member['actor_id'],))
    account = cur.fetchone()
    if account and (account['status'] != 'active' or account['verified_at'] is None
                    or account['disabled_at'] is not None or account['force_password_change']):
        raise Denied(403)
    return dict(member)


def proof(source):
    if not source:
        raise Denied(403)
    try:
        return str(UUID(source['session_id']))
    except (KeyError, ValueError, TypeError, AttributeError):
        raise Denied(403) from None


def check_browser(cur, scope, source):
    browser_id = proof(source)
    member = require_member(cur, scope, browser_id)
    if member['tenant_id'] != source.get('tenant_id') or member['actor_id'] != source.get('actor_id'):
        raise Denied(403)
    return browser_id


def validate_browser(connect, scope, source):
    with connect() as conn, conn.cursor() as cur:
        check_browser(cur, scope, source)


def issue(connect, scope, source, challenge):
    code = secrets.token_urlsafe(32)
    with connect() as conn, conn.cursor() as cur:
        browser_id = check_browser(cur, scope, source)
        cur.execute("DELETE FROM saas_a01_mobile_auth WHERE expires_at<=clock_timestamp()")
        cur.execute("""INSERT INTO saas_a01_mobile_auth(digest, browser_id, challenge, expires_at)
            VALUES (%s,%s,%s,clock_timestamp()+interval '90 seconds')""",
                    (scope.digest('code', code), browser_id, challenge))
        require_current(scope)
    return code


def exchange(connect, scope, code, verifier):
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode('ascii')).digest()).rstrip(b'=').decode('ascii')
    token = secrets.token_urlsafe(32)
    digest = scope.digest('code', code)
    with connect() as conn, conn.cursor() as cur:
        cur.execute("""SELECT browser_id,challenge FROM saas_a01_mobile_auth
            WHERE digest=%s AND challenge IS NOT NULL AND expires_at>clock_timestamp() FOR UPDATE""", (digest,))
        row = cur.fetchone()
        if not row or not hmac.compare_digest(row['challenge'], challenge):
            raise Denied(401)
        require_member(cur, scope, row['browser_id'])
        cur.execute("DELETE FROM saas_a01_mobile_auth WHERE digest=%s", (digest,))
        cur.execute("""INSERT INTO saas_a01_mobile_auth(digest,browser_id,expires_at)
            VALUES (%s,%s,clock_timestamp()+interval '30 minutes')""",
                    (scope.digest('session', token), row['browser_id']))
        require_current(scope)
    return {'token': token, 'expires_in': 1800}


def lock_session(cur, scope, token):
    cur.execute("""SELECT browser_id FROM saas_a01_mobile_auth
        WHERE digest=%s AND challenge IS NULL AND expires_at>clock_timestamp() FOR SHARE""",
                (scope.digest('session', token),))
    row = cur.fetchone()
    if not row:
        raise Denied(401)
    member = require_member(cur, scope, row['browser_id'])
    require_current(scope)
    return {'tenant_id': member['tenant_id'], 'telegram_id': member['actor_id']}


def revoke(connect, scope, token):
    with connect() as conn, conn.cursor() as cur:
        require_current(scope)
        cur.execute("DELETE FROM saas_a01_mobile_auth WHERE digest=%s AND challenge IS NULL",
                    (scope.digest('session', token),))
        # Retire the scoped background lease even if push was turned off;
        # preserve the existing revoke path on unprovisioned Workers.
        cur.execute("SELECT to_regclass('saas_a01_push_installations') IS NOT NULL AS ready")
        if cur.fetchone()['ready']:
            from tenant_mobile_a01_push_binding import retire_session
            retire_session(cur,scope,token)


def fields(data, requirements):
    if (not isinstance(data, dict) and not hasattr(data, 'getall')) or sorted(data) != sorted(requirements):
        raise Denied(400)
    for field, pattern in requirements.items():
        if not isinstance(data[field], str) or not pattern.fullmatch(data[field]):
            raise Denied(400)


def lead_id(raw):
    if not re.fullmatch(r'[1-9][0-9]{0,18}', raw) or int(raw) >= 2**63:
        raise Denied(404)
    return int(raw)


def bearer(request):
    scheme, _, token = request.headers.get('Authorization', '').partition(' ')
    if scheme.lower() != 'bearer' or not TOKEN.fullmatch(token):
        raise Denied(401)
    return token


def body_allowed(request, content_type):
    if (request.query or request.content_type != content_type or request.content_length is None
            or not 0 < request.content_length <= 1024):
        raise Denied(400)


def register(app, *, origin, connect, browser_source):
    if origin != ORIGIN:
        return
    query_fields = {'challenge': TOKEN, 'state': STATE}

    def gate(handler):
        @wraps(handler)
        async def guarded(request):
            try:
                scope = configured()
                if not scope:
                    if request.method == 'GET' and request.path == PREFIX + '/authorize':
                        return browser_unavailable()
                    raise Denied(404)
                return await handler(request, scope)
            except (Denied, TenantLinearError) as error:
                return web.json_response({'error': 'a01_login_unavailable'}, status=error.status, headers=HEADERS)
            except (CapacityUnavailable, UndefinedTable):
                return web.json_response({'error': 'a01_login_unavailable'}, status=503, headers=HEADERS)
        return guarded

    from tenant_mobile_a01_reminders import register_reminders
    register_reminders(app, gate=gate, connect=connect)
    from tenant_mobile_a01_sources import register_sources
    register_sources(app, gate=gate, connect=connect)
    from tenant_mobile_a01_filters import register_options
    register_options(app,gate=gate,connect=connect)
    from tenant_mobile_a01_filter_preferences import register_preferences
    register_preferences(app,gate=gate,connect=connect)
    from tenant_mobile_a01_push_binding import register_device
    from tenant_mobile_a01_push_notices import register_notices
    from tenant_mobile_a01_push_runtime import install as install_push, ready as push_ready
    register_device(app,gate=gate,connect=connect,available=push_ready)
    register_notices(app,gate=gate,connect=connect)
    install_push(app,connect)
    from tenant_mobile_a01_comments import register_comments
    register_comments(app, gate=gate, connect=connect)
    from tenant_mobile_a01_media import register_media
    register_media(app, gate=gate, connect=connect)
    from tenant_mobile_a01_message_actions import register_actions
    register_actions(app, gate=gate, connect=connect)
    from tenant_mobile_a01_crm import register_crm
    register_crm(app, gate=gate, connect=connect)
    from tenant_mobile_a01_upload import register_uploads
    register_uploads(app, gate=gate, connect=connect)
    from tenant_mobile_a01_groups import register_groups
    register_groups(app, gate=gate, connect=connect)
    from tenant_mobile_a01_menu import register_menu
    register_menu(app, gate=gate, connect=connect)
    from tenant_mobile_a01_bell import register_bell
    register_bell(app,gate=gate,connect=connect)

    @gate
    async def authorize(request, scope):
        fields(request.query, query_fields)
        challenge, state = request.query['challenge'], request.query['state']
        continuation = PREFIX + '/authorize?' + urlencode({'challenge': challenge, 'state': state})
        login = '/login?' + urlencode({'next': continuation})
        source = await session_io.run(browser_source, request)
        if not source:
            raise web.HTTPFound(login, headers=HEADERS)
        try:
            await session_io.run(validate_browser, connect, scope, source)
        except Denied as error:
            if error.status != 403:
                raise
            return web.Response(status=403, content_type='text/html', headers=HTML_HEADERS,
                                text=f'<p>Войдите в активное рабочее пространство BeinOne.</p><a href="{escape(login)}">Сменить аккаунт</a>')
        return web.Response(content_type='text/html', headers=CONSENT_HEADERS,
                            text=f'''<!doctype html><html lang="ru"><meta charset="utf-8">
<title>Вход в BeinOne</title><h1>Вход в BeinOne</h1>
<p>Подтвердите вход, если начали его в приложении.</p>
<form method="post" action="{PREFIX}/authorize">
<input type="hidden" name="challenge" value="{challenge}">
<input type="hidden" name="state" value="{state}">
<button type="submit">Продолжить в BeinOne</button></form></html>''')

    @gate
    async def approve(request, scope):
        if request.headers.get('Origin') != ORIGIN:
            raise Denied(403)
        body_allowed(request, 'application/x-www-form-urlencoded')
        data = await request.post()
        fields(data, query_fields)
        source = await session_io.run(browser_source, request)
        code = await session_io.run(issue, connect, scope, source, data['challenge'])
        url = ORIGIN + CALLBACK + '?' + urlencode({'code': code, 'state': data['state']})
        return web.Response(content_type='text/html', headers=HTML_HEADERS,
                            text=f'<!doctype html><meta charset="utf-8"><h1>Вход подтверждён</h1><a href="{escape(url)}">Открыть BeinOne</a>')

    @gate
    async def exchange_code(request, scope):
        body_allowed(request, 'application/json')
        try:
            data = await request.json()
        except ValueError:
            raise Denied(400) from None
        fields(data, {'code': TOKEN, 'verifier': VERIFIER})
        result = await session_io.run(exchange, connect, scope, data['code'], data['verifier'])
        return web.json_response(result, headers=HEADERS)

    async def association(_request):
        fingerprints = [CERTIFICATE]
        # Keep the existing installed release trusted during a planned rollover.
        # Accept a single SHA-256 certificate, not an arbitrary statement or host.
        additional = os.environ.get(ADDITIONAL_RELEASE_CERT_ENV, '')
        if CERT_PATTERN.fullmatch(additional) and additional != CERTIFICATE:
            fingerprints.append(additional)
        return web.json_response([{'relation': ['delegate_permission/common.handle_all_urls'],
            'target': {'namespace': 'android_app', 'package_name': PACKAGE,
                       'sha256_cert_fingerprints': fingerprints}}], headers=HEADERS)

    async def callback(_request):
        return web.Response(text='Откройте ссылку в установленном BeinOne.', headers=HEADERS)

    @gate
    async def dialogs(request, scope):
        from tenant_mobile_a01_dialog import list_dialogs
        from tenant_mobile_a01_filters import local_authority, open_page, parse, SOURCE_FIELDS
        from tenant_mobile_a01_sources import _numeric
        from worker_crm_capacity import dialog_io

        keys=list(request.query)
        if len(keys)!=len(set(keys)) or set(keys)-({'offset','before'}|SOURCE_FIELDS['whatsapp']):
            raise Denied(400)
        token=bearer(request)
        if set(keys)<={'offset'}:
            offset=_numeric(request.query.get('offset','0'))
            result=await dialog_io.run(list_dialogs,connect,scope,token,offset)
        else:
            if 'offset' in request.query:
                raise Denied(400)
            filters=parse('whatsapp',{k:request.query[k] for k in keys if k!='before'})
            profile=await dialog_io.run(local_authority,connect,scope,token,filters,'whatsapp')
            before=request.query.get('before')
            from tenant_mobile_a01_groups import enabled as groups_enabled
            group_scope=groups_enabled()
            offset=(open_page(scope,token,'whatsapp',[profile['tenant_id'],profile['telegram_id'],group_scope],filters,before)
                    if before is not None else 0)
            if type(offset) is not int or not 0<=offset<=10**6:
                raise Denied(400)
            result=await dialog_io.run(list_dialogs,connect,scope,token,offset,filters,group_scope)
        return web.json_response(result,headers=HEADERS)

    @gate
    async def dialog_history(request, scope):
        from tenant_mobile_a01_dialog import history
        from tenant_mobile_a01_groups import physical_if_group
        from worker_crm_capacity import dialog_io

        lead = lead_id(request.match_info['lead'])
        if request.query and list(request.query) != ['before']:
            raise Denied(400)
        before,token=request.query.get('before'),bearer(request)
        page=await dialog_io.run(physical_if_group,connect,scope,token,lead,before)
        if page is not None:
            return web.json_response(page,headers=HEADERS)
        if before is not None:
            try:
                before = str(UUID(before))
            except ValueError:
                raise Denied(400) from None
        page = await dialog_io.run(history, connect, scope, token, lead, before)
        return web.json_response(page, headers=HEADERS)

    @gate
    async def dialog_draft(request, scope):
        from tenant_mobile_a01_dialog import draft_enabled, prepare_draft
        from worker_crm_capacity import dialog_io

        if not draft_enabled():
            raise Denied(404)
        lead = lead_id(request.match_info['lead'])
        body_allowed(request, 'application/json')
        try:
            data = await request.json()
            if (not isinstance(data, dict) or set(data) != {'request_id','episode','revision'}
                    or type(data['revision']) is not int or not 0 <= data['revision'] < 2**63):
                raise Denied(400)
            request_id = UUID(data['request_id'])
            if request_id.version != 4:
                raise Denied(400)
            payload = {'request_id':str(request_id),'episode':str(UUID(data['episode'])),'revision':data['revision']}
        except (ValueError, TypeError, AttributeError):
            raise Denied(400) from None
        result = await dialog_io.run(prepare_draft, connect, scope, bearer(request), lead, payload)
        return web.json_response(result, headers=HEADERS)

    async def work_body(request, *, reply):
        from tenant_mobile_a01_work import enabled, parse_command
        if not enabled():
            raise Denied(404)
        if request.headers.get('Origin') not in (None,ORIGIN) or request.headers.get('Content-Encoding'):
            raise Denied(403)
        maximum=49152 if reply else 1024
        if (request.query or request.content_type!='application/json' or request.content_length is None
                or not 0<request.content_length<=maximum):
            raise Denied(400)
        try:
            return parse_command(await request.json(),reply=reply)
        except (ValueError,TypeError):
            raise Denied(400) from None

    @gate
    async def dialog_work(request, scope):
        from tenant_mobile_a01_work import transition
        from worker_crm_capacity import dialog_io
        token,lead=bearer(request),lead_id(request.match_info['lead'])
        data=await work_body(request,reply=False)
        result=await dialog_io.run(transition,connect,scope,token,lead,data)
        return web.json_response(result,headers=HEADERS)

    @gate
    async def dialog_reply(request, scope):
        from tenant_mobile_a01_work import reply
        token,lead=bearer(request),lead_id(request.match_info['lead'])
        data=await work_body(request,reply=True)
        result=await reply(connect,scope,token,lead,data)
        return web.json_response(result,headers=HEADERS)

    @gate
    async def logout(request, scope):
        await session_io.run(revoke, connect, scope, bearer(request))
        return web.Response(status=204, headers=HEADERS)

    app.router.add_get('/.well-known/assetlinks.json', association)
    app.router.add_get(CALLBACK, callback, allow_head=False)
    app.router.add_get(PREFIX + '/authorize', authorize, allow_head=False)
    app.router.add_post(PREFIX + '/authorize', approve)
    app.router.add_post(PREFIX + '/exchange', exchange_code)
    app.router.add_get(PREFIX + '/dialogs', dialogs, allow_head=False)
    app.router.add_get(PREFIX + '/dialogs/{lead}/history', dialog_history, allow_head=False)
    app.router.add_post(PREFIX + '/dialogs/{lead}/ai-draft', dialog_draft)
    app.router.add_post(PREFIX + '/dialogs/{lead}/work', dialog_work)
    app.router.add_post(PREFIX + '/dialogs/{lead}/reply', dialog_reply)
    app.router.add_delete(PREFIX + '/session', logout)
