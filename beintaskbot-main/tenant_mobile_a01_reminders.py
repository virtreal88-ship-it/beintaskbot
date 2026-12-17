"""Normal A01 bearer adapter for the existing CRM dialogue reminders."""
import json
import os
from uuid import UUID

from aiohttp import web
from psycopg.errors import LockNotAvailable, QueryCanceled

from tenant_linear_policy import TenantLinearError
from tenant_mobile_a01_login import Denied, HEADERS, PREFIX, bearer, lock_session
from tenant_operator_access import access
from worker_crm_capacity import dialog_io
import tenant_personal_dialog_reminders as personal
import tenant_shared_dialog_reminders as shared


def enabled():
    return os.environ.get('BEINONE_A01_DIALOG_REMINDERS_ENABLED') == 'true'


def _lead(value):
    if (not isinstance(value, str) or not 1 <= len(value) <= 19
            or not value.isascii() or not value.isdecimal()
            or not 0 < int(value) < 2**63 or str(int(value)) != value):
        raise Denied(400)
    return int(value)


def _route(cur, scope, token, lead):
    from tenant_mobile_a01_dialog import authorized
    profile = lock_session(cur, scope, token)
    cur.execute("""SELECT s.connect_channel_id::text AS channel FROM saas_connect_channels s
        JOIN saas_connect_conversations c ON (c.tenant_id,c.connect_channel_id)
                                               =(s.tenant_id,s.connect_channel_id)
        WHERE c.tenant_id=%s AND c.lead_id=%s AND s.active FOR SHARE OF s""",
        (profile['tenant_id'], lead))
    channels = cur.fetchall()
    if len(channels) != 1:
        raise Denied(404)
    _, route, _ = authorized(cur, scope, token, lead, 'view')
    if route[1] != channels[0]['channel']:
        raise Denied(409)
    return dict(zip(('provider','channel_id','conversation_id','lead_id'), route))


def _target(cur, scope, token, route):
    try:
        lead = int(route['lead_id'])
        if route != _route(cur, scope, token, lead):
            return None
        return str(lead)
    except (Denied, TenantLinearError) as error:
        if error.status not in (403,404,409):
            raise
        return None


def _personal_ready(cur, policy):
    if not personal.capability(policy):
        return False
    try:
        if os.environ.get(personal.LEGACY_ENABLE) == '1':
            personal._ready(cur)
        else:
            personal.verify_provisioned_schema(cur)
    except (RuntimeError, TenantLinearError):
        return False
    return True


def _execute(connect, scope, token, kind, *, command=None, lead=None):
    if not enabled():
        raise Denied(404)
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SET LOCAL lock_timeout='1500ms'")
        cur.execute("SET LOCAL statement_timeout='8s'")
        profile = lock_session(cur, scope, token)
        if kind == 'capabilities':
            tenant, actor, policy = access(cur, profile)
            shared_ready = bool(shared.creation_capability(policy)
                                and shared.lifecycle_enabled(cur, tenant) and shared.schema_ready(cur))
            result = {'personal': _personal_ready(cur, policy),
                      'shared': shared_ready and shared.capability(policy), 'shared_create': False}
            if shared_ready and lead is not None:
                route = _route(cur, scope, token, lead)
                state = shared._row(cur, tenant, route['channel_id'], route['conversation_id'])
                # Match the PWA exact history marker and accepted/closed/dismissed lifecycle.
                result['shared_create'] = bool(shared._may_schedule(policy, route)
                    and state and state['state'] in ('accepted','closed','dismissed'))
            return result
        store = personal if kind == 'personal' else shared
        if not store.enabled(profile.get('tenant_id')):
            raise Denied(404)
        data = None
        target = None
        if command is not None:
            data = dict(command)
            lead = data.pop('dialog_id', None)
            if lead is not None:
                data.update(_route(cur, scope, token, lead))
            if kind == 'shared':
                if data['action'] == 'create':
                    data['action'] = 'schedule'
        result = store.execute(profile, data, _transaction=(conn,cur))
        if command is None:
            if kind == 'shared':
                for row in result['reminders']:
                    route = row.pop('dialog', None)
                    target = _target(cur, scope, token, route) if route else None
                    if target:
                        row['dialog_id'] = target
            return result
        if data['action'] == 'open':
            if kind == 'personal':
                target = _target(cur, scope, token, result['dialog'])
                if not target:
                    raise Denied(404)
                return {'dialog_id': target}
            # The completed operation follows the PWA's card permission. A native
            # chat target is best-effort and requires a fresh exact A01 history grant.
            try:
                principal = lock_session(cur, scope, token)
                cur.execute("""SELECT r.channel_id::text,r.conversation_id,r.lead_id
                    FROM saas_shared_dialog_reminders r JOIN saas_dialog_workflows w
                      ON (w.tenant_id,w.channel_id,w.conversation_id)
                       = (r.tenant_id,r.channel_id,r.conversation_id)
                    WHERE r.tenant_id=%s AND r.id=%s AND w.state='accepted' AND w.operator_id=%s""",
                    (principal['tenant_id'], data['id'], principal['telegram_id']))
                row = cur.fetchone()
                target = _target(cur, scope, token, {'provider':'connect',**row}) if row else None
            except (Denied, TenantLinearError) as error:
                if error.status not in (403,404,409):
                    raise
                target = None
            if target:
                result['dialog_id'] = target
        return result


def _strict(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError
        result[key] = value
    return result


def _command(data, kind):
    if not isinstance(data, dict):
        raise Denied(400)
    action = data.get('action')
    allowed = ('create','open','complete') if kind == 'personal' else ('create','open')
    if action not in allowed:
        raise Denied(400)
    keys = {'id','action'}
    if action == 'create':
        keys |= {'note','due_at'}
        if kind == 'shared' or 'dialog_id' in data:
            keys.add('dialog_id')
    ident = data.get('id')
    if data.keys() != keys or not isinstance(ident,str) or str(UUID(ident)) != ident:
        raise Denied(400)
    if 'dialog_id' in keys:
        data['dialog_id'] = _lead(data['dialog_id'])
    return data


def register_reminders(app, *, gate, connect):
    @gate
    async def handle(request, scope):
        token = bearer(request)
        kind = request.match_info['kind']
        if not enabled() or kind not in ('capabilities','personal','shared'):
            raise Denied(404)
        lead = None
        command = None
        try:
            if request.method == 'POST':
                if kind == 'capabilities':
                    raise Denied(405)
                if (request.query or request.content_type != 'application/json'
                        or request.content_length is None or not 0 < request.content_length <= 4096):
                    raise Denied(400)
                command = _command(json.loads(await request.read(), object_pairs_hook=_strict), kind)
            else:
                if request.can_read_body:
                    raise Denied(400)
                if set(request.query) == {'dialog_id'} and kind == 'capabilities':
                    values = request.query.getall('dialog_id')
                    if len(values) != 1:
                        raise Denied(400)
                    lead = _lead(values[0])
                elif request.query:
                    raise Denied(400)
            result = await dialog_io.run(_execute, connect, scope, token, kind, command=command, lead=lead)
        except TenantLinearError:
            raise
        except (ValueError,TypeError,KeyError,OverflowError):
            raise Denied(400) from None
        except (LockNotAvailable,QueryCanceled):
            raise Denied(503) from None
        return web.json_response(result, headers=HEADERS)

    path = PREFIX+'/reminders/{kind}'
    app.router.add_get(path,handle,allow_head=False)
    app.router.add_post(path,handle)
