"""Authorization and wire projection for Android WhatsApp notices.

Uses the existing accepted PWA incoming-event identity. Provider data is an
opaque handle, never message content or a route. No worker is installed here.
"""
import re
import secrets
from uuid import UUID

from aiohttp import web
from cryptography.fernet import InvalidToken

from tenant_linear_policy import TenantLinearError
from tenant_mobile_a01_dialog import DIRECT_ADDRESS, authorized
from tenant_mobile_a01_login import Denied, HEADERS, PREFIX, bearer, lock_session
from tenant_mobile_a01_push_binding import installation_id, lock_preview_device, settings
from worker_crm_capacity import dialog_io

HANDLE = re.compile(r'[A-Za-z0-9_-]{32}')


def migrate(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_a01_push_wa_notices (
        handle TEXT PRIMARY KEY,
        installation UUID NOT NULL REFERENCES saas_a01_push_installations(installation) ON DELETE CASCADE,
        generation UUID NOT NULL,
        tenant_id UUID NOT NULL,
        recipient BIGINT NOT NULL,
        event_id UUID NOT NULL,
        channel UUID NOT NULL,
        address TEXT NOT NULL,
        lead BIGINT NOT NULL,
        external_id TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','sending','delivered','skipped','unknown')),
        created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
        claimed_at TIMESTAMPTZ,
        UNIQUE(installation,event_id)
    )""")
    cur.execute("""CREATE INDEX IF NOT EXISTS saas_a01_push_wa_pending
        ON saas_a01_push_wa_notices(created_at,handle) WHERE status='pending'""")


def _same_route(cur, tenant, actor, channel, address, lead):
    from tenant_connect_dialog_equivalence import canonical
    from tenant_connect_identity import conflicted
    from tenant_operator_access import access, assert_route

    if not DIRECT_ADDRESS.fullmatch(address):
        raise Denied(404)
    principal={'tenant_id':tenant,'telegram_id':actor}
    _,_,policy=access(cur,principal,'dialogs','view')
    route=assert_route(cur,tenant,policy,'connect',address,channel,lead)
    if (str(route['connect_channel_id']),route['conversation_id'],route['lead_id']) != (channel,address,lead):
        raise Denied(404)
    if canonical(cur,tenant,channel,address)!=address or conflicted(cur,tenant,channel,address):
        raise Denied(404)
    return route


def _current(cur, notice, *, must_be_unread):
    """Exact PWA recipient, policy, route and original message. No read writes."""
    from tenant_crm_notice_store import profiles, source_eligible

    tenant, actor = str(notice['tenant_id']), int(notice['recipient'])
    channel, address, lead = str(notice['channel']), notice['address'], int(notice['lead'])
    route = _same_route(cur,tenant,actor,channel,address,lead)
    cur.execute('''SELECT 1 FROM saas_connect_channels c
        JOIN saas_tenant_integrations i ON i.tenant_id=c.tenant_id AND i.provider='connect' AND i.status='connected'
        WHERE c.tenant_id=%s AND c.connect_channel_id=%s AND c.active
        FOR SHARE OF c,i''', (tenant,channel))
    if not cur.fetchone():
        raise Denied(404)
    cur.execute('''SELECT policy_key FROM saas_tenant_workflow_policies
        WHERE tenant_id=%s AND policy_key IN ('members','notifications') ORDER BY policy_key FOR SHARE''', (tenant,))
    cur.fetchall()
    member = next((row for row in profiles(cur,tenant) if row['telegram_id']==actor),None)
    cur.execute("""SELECT m.*,
         (rc.last_read_at IS NOT NULL AND (m.created_at,m.id) <=
          (rc.last_read_at,COALESCE(rc.last_read_message_id,'00000000-0000-0000-0000-000000000000'::uuid))) AS already_read
         FROM saas_crm_messages m
         LEFT JOIN saas_operator_dialog_reads rc ON rc.tenant_id=m.tenant_id AND rc.telegram_id=%s
           AND rc.provider='connect' AND rc.channel_id::text=%s AND rc.conversation_id=%s AND rc.lead_id=%s
         WHERE m.tenant_id=%s AND m.kommo_lead_id=%s AND m.channel=%s AND m.external_id=%s
           AND m.raw->>'conversationId'=%s AND m.direction='incoming'
           AND COALESCE(m.raw->'message_deleted','false'::jsonb)<>'true'::jsonb
         FOR SHARE OF m""", (actor,channel,address,lead,tenant,lead,'connect:'+channel,notice['external_id'],address))
    rows=cur.fetchall()
    if not member or len(rows)!=1:
        raise Denied(404)
    message={**rows[0],'tenant_id':tenant}
    if (must_be_unread and message['already_read']) or not source_eligible(cur,member,'incoming_message',message,'push'):
        raise Denied(404)
    return route,message


def _profile_matches(device, notice):
    return (str(device['tenant_id']),int(device['actor_id']),str(device['installation'])) == (
        str(notice['tenant_id']),int(notice['recipient']),str(notice['installation']))


def plan_whatsapp(cur, scope, event_id, member, row):
    """Call once beside the existing accepted PWA incoming-message outbox insert."""
    from tenant_crm_notice_store import connect_dialog_route, source_eligible
    if settings() is None:
        return
    route=connect_dialog_route(row)
    if (not route or not DIRECT_ADDRESS.fullmatch(route['conversation_id'])
            or not source_eligible(cur,member,'incoming_message',row,'push')):
        return
    tenant, actor = str(member['tenant_id']), int(member['telegram_id'])
    cur.execute("""SELECT p.installation FROM saas_a01_push_installations p
      JOIN saas_tenant_browser_sessions b ON b.id=p.browser_id AND b.tenant_id=p.tenant_id AND b.actor_id=p.actor_id
      WHERE p.generation=%s AND p.tenant_id=%s AND p.actor_id=%s AND p.revoked_at IS NULL
        AND p.expires_at>clock_timestamp() AND b.revoked_at IS NULL AND b.expires_at>clock_timestamp()""",
        (scope.generation,tenant,actor))
    for item in cur.fetchall():
        cur.execute("""INSERT INTO saas_a01_push_wa_notices
            (handle,installation,generation,tenant_id,recipient,event_id,channel,address,lead,external_id)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(installation,event_id) DO NOTHING""",
            (secrets.token_urlsafe(24),item['installation'],scope.generation,tenant,actor,event_id,
             route['channel_id'],route['conversation_id'],route['lead_id'],str(row['external_id'])))


def _notice(cur, scope, installation, handle):
    if not HANDLE.fullmatch(handle):
        raise Denied(404)
    cur.execute("""SELECT * FROM saas_a01_push_wa_notices WHERE handle=%s AND installation=%s AND generation=%s
        AND status IN ('sending','delivered','unknown')
        AND created_at>clock_timestamp()-interval '24 hours' FOR SHARE""",
        (handle,installation,scope.generation))
    value=cur.fetchone()
    if not value:
        raise Denied(404)
    return value


def open_notice(connect, scope, native_token, installation, handle):
    if settings() is None:
        raise Denied(404)
    with connect() as conn, conn.cursor() as cur:
        principal=lock_session(cur,scope,native_token)
        notice=_notice(cur,scope,installation,handle)
        cur.execute("""SELECT * FROM saas_a01_push_installations WHERE installation=%s AND generation=%s
                       AND revoked_at IS NULL AND expires_at>clock_timestamp() FOR SHARE""", (installation,scope.generation))
        device=cur.fetchone()
        if (not device or not _profile_matches(device,notice)
                or (principal['tenant_id'],principal['telegram_id'])!=(str(device['tenant_id']),device['actor_id'])):
            raise Denied(404)
        _current(cur,notice,must_be_unread=False)
        _, route, _=authorized(cur,scope,native_token,int(notice['lead']),'view')
        if route[1:3] != (str(notice['channel']),notice['address']):
            raise Denied(404)
        return {'source':'whatsapp','dialog_id':str(notice['lead'])}


def preview_notice(connect, scope, preview_token, installation, handle):
    from tenant_push_payload import _notification_text
    store=settings()
    if store is None:
        raise Denied(404)
    with connect() as conn, conn.cursor() as cur:
        device=lock_preview_device(cur,scope,installation,preview_token)
        notice=_notice(cur,scope,installation,handle)
        if not _profile_matches(device,notice):
            raise Denied(404)
        route,msg=_current(cur,notice,must_be_unread=True)
        raw_kind=str(msg.get('message_type') or '').lower()
        kind=next((name for name,types in (
             ('photo',('image','photo','image_message','sticker')),
             ('voice',('voice','audio','audio_message','ptt','voice_note')),
             ('video',('video','video_message')),
             ('document',('document','document_message','file')),
        ) if raw_kind in types),'text')
        title=route.get('manual_display_name') or route.get('contact_name') or route.get('display_name') or msg.get('author_name')
        stamp=msg.get('happened_at') or msg['created_at']
        group=store.digest('card-group',installation,notice['tenant_id'],notice['channel'],notice['lead']).hex()
        return {'source':'whatsapp','sender':_notification_text(title,80,display_label=True),
                'kind':kind,'text':_notification_text(msg.get('body'),180) if kind=='text' else '',
                'at':stamp.isoformat(),'group':group}


def register_notices(app, *, gate, connect):
    def endpoint(fn):
        @gate
        async def handle(request, scope):
            if (request.query or request.content_type!='application/json' or request.content_length is None
                    or not 0<request.content_length<=128):
                raise Denied(400)
            token=bearer(request)
            try:
                data=await request.json()
            except (ValueError,UnicodeError):
                raise Denied(400) from None
            if not isinstance(data,dict) or set(data)!={'installation'}:
                raise Denied(400)
            try:
                installation=installation_id(data['installation'])
                handle=request.match_info['handle']
                try:
                    result=await dialog_io.run(fn,connect,scope,token,installation,handle)
                except Denied as error:
                    from tenant_mobile_a01_push_instagram import enabled as ig_enabled, resolve as resolve_ig
                    if error.status!=404 or not ig_enabled():
                        raise
                    result=await resolve_ig(connect,scope,token,installation,handle,preview=fn is preview_notice)
            except TenantLinearError as error:
                raise Denied(404 if error.status in (403,404,409) else error.status) from None
            return web.json_response(result,headers=HEADERS)
        return handle

    path=PREFIX+'/push/notices/{handle}'
    app.router.add_post(path,endpoint(open_notice))
    app.router.add_post(path+'/preview',endpoint(preview_notice))


def provider_payload(handle):
    if not HANDLE.fullmatch(handle):
        raise ValueError('Invalid notice handle')
    # No notification block or collapse key: preserve each separate inbound.
    return {'data':{'native_preview':'1','notice':handle},'android':{'priority':'high','ttl':'600s'}}


def send_once(connect, scope, transport):
    """One injected provider attempt with a current membership and exact notice."""
    from tenant_mobile_a01_login import require_member
    store=settings()
    if store is None:
        return False
    with connect() as conn, conn.cursor() as cur:
        cur.execute("""UPDATE saas_a01_push_wa_notices SET status='unknown'
             WHERE generation=%s AND status='sending' AND claimed_at<clock_timestamp()-interval '5 minutes'""",
            (scope.generation,))
        cur.execute("""UPDATE saas_a01_push_wa_notices SET status='skipped'
             WHERE generation=%s AND status='pending' AND created_at<=clock_timestamp()-interval '10 minutes'""",
            (scope.generation,))
        cur.execute("""SELECT handle,installation FROM saas_a01_push_wa_notices
           WHERE generation=%s AND status='pending'
           ORDER BY created_at,handle LIMIT 1 FOR UPDATE SKIP LOCKED""", (scope.generation,))
        candidate=cur.fetchone()
        if not candidate:
            return False
        cur.execute("""UPDATE saas_a01_push_wa_notices SET status='sending',claimed_at=clock_timestamp()
                      WHERE handle=%s""", (candidate['handle'],))
    with connect() as conn, conn.cursor() as cur:
        cur.execute("""SELECT * FROM saas_a01_push_installations WHERE installation=%s AND generation=%s
                       AND revoked_at IS NULL AND expires_at>clock_timestamp() FOR UPDATE""",
                    (candidate['installation'],scope.generation))
        device=cur.fetchone()
        cur.execute("""SELECT * FROM saas_a01_push_wa_notices WHERE handle=%s AND status='sending'
                       AND created_at>clock_timestamp()-interval '10 minutes' FOR UPDATE""", (candidate['handle'],))
        notice=cur.fetchone()
        if not notice:
            return True
        status='skipped'
        try:
            if not device or not _profile_matches(device,notice):
                raise Denied(404)
            current=require_member(cur,scope,device['browser_id'])
            if (current['tenant_id'],current['actor_id'])!=(str(device['tenant_id']),device['actor_id']):
                raise Denied(403)
            _current(cur,notice,must_be_unread=True)
            token=store.cipher.decrypt(bytes(device['encrypted_token'])).decode('ascii')
        except (Denied,TenantLinearError,InvalidToken):
            pass
        else:
            # Provider I/O is injected and must have a bounded timeout; keep
            # the exact account/route grant locked through acceptance.
            try:
                result=transport(token,provider_payload(notice['handle']))
            except Exception:
                result='unknown'
            if result=='unregistered':
                cur.execute("""UPDATE saas_a01_push_installations SET revoked_at=clock_timestamp()
                               WHERE installation=%s AND token_digest=%s""",
                            (device['installation'],device['token_digest']))
            status='delivered' if result=='accepted' else 'unknown'
        cur.execute("""UPDATE saas_a01_push_wa_notices SET status=%s WHERE handle=%s""",(status,notice['handle']))
    return True
