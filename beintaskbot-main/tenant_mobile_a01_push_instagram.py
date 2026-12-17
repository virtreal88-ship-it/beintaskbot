"""Native Instagram notices reuse the PWA arrival, preferences and exact route."""
from datetime import datetime, timezone
import secrets
import os
from cryptography.fernet import InvalidToken

from tenant_linear_policy import TenantLinearError
from tenant_mobile_a01_login import Denied, lock_session, require_member
from tenant_mobile_a01_push_binding import lock_preview_device, settings
from tenant_mobile_a01_push_notices import HANDLE, _profile_matches, provider_payload
from worker_crm_capacity import dialog_io


def enabled():
    return settings() is not None and os.environ.get('BEINONE_A01_PUSH_INSTAGRAM')=='true'


def migrate(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_a01_push_ig_notices (
        handle TEXT PRIMARY KEY,
        installation UUID NOT NULL REFERENCES saas_a01_push_installations(installation) ON DELETE CASCADE,
        generation UUID NOT NULL,
        tenant_id UUID NOT NULL,
        recipient BIGINT NOT NULL,
        event_id UUID NOT NULL REFERENCES saas_crm_notice_events(id) ON DELETE CASCADE,
        message TEXT NOT NULL,
        stamp_us BIGINT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','sending','delivered','skipped','unknown')),
        created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
        claimed_at TIMESTAMPTZ,
        UNIQUE(installation,event_id)
    )""")
    cur.execute("""CREATE INDEX IF NOT EXISTS saas_a01_push_ig_pending ON
          saas_a01_push_ig_notices(created_at,handle) WHERE status='pending'""")


def plan_instagram(cur, scope, event_id, tenant, actor, arrival):
    """Called only within the PWA ingest's existing actor-specific push branch."""
    if not enabled():
        return
    msg,stamp=arrival['mid'],arrival['ts']
    if not isinstance(msg,str) or not 1<=len(msg)<=1024 or type(stamp) is not int or not 0<stamp<2**63:
        return
    cur.execute("""SELECT p.installation FROM saas_a01_push_installations p
      JOIN saas_tenant_browser_sessions b ON b.id=p.browser_id AND b.tenant_id=p.tenant_id AND b.actor_id=p.actor_id
      WHERE p.generation=%s AND p.tenant_id=%s AND p.actor_id=%s AND p.revoked_at IS NULL
        AND p.expires_at>clock_timestamp() AND b.revoked_at IS NULL AND b.expires_at>clock_timestamp()""",
        (scope.generation,tenant,actor))
    for item in cur.fetchall():
        cur.execute("""INSERT INTO saas_a01_push_ig_notices
            (handle,installation,generation,tenant_id,recipient,event_id,message,stamp_us)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(installation,event_id) DO NOTHING""",
            (secrets.token_urlsafe(24),item['installation'],scope.generation,tenant,actor,event_id,msg,stamp))


def _visible(cur, notice, device):
    from tenant_crm_notice_store import profiles
    from tenant_instagram_notices import _channels
    from tenant_member_access import hidden_module_pages
    from tenant_policy import TenantPolicy
    if not notice or not device or not _profile_matches(device,notice):
        raise Denied(404)
    tenant,actor=str(device['tenant_id']),device['actor_id']
    member=next((m for m in profiles(cur,tenant) if m['telegram_id']==actor),None)
    payload=notice['payload']
    if (not member or 'dialogs' in hidden_module_pages(TenantPolicy(member))
            or 'push' not in _channels(cur,member,payload)):
        raise Denied(404)
    return {'tenant_id':tenant,'telegram_id':actor}, payload


def _get(cur, scope, installation, handle):
    if not HANDLE.fullmatch(handle):
        raise Denied(404)
    cur.execute("""SELECT i.*, e.payload FROM saas_a01_push_ig_notices i JOIN saas_crm_notice_events e
        ON i.event_id=e.id AND i.tenant_id=e.tenant_id AND e.kind='instagram' AND e.event='incoming_message'
        WHERE i.handle=%s AND i.installation=%s AND i.generation=%s
          AND i.status IN ('sending','delivered','unknown') AND i.created_at>clock_timestamp()-interval '24 hours'
        FOR SHARE OF i,e""", (handle,installation,scope.generation))
    return cur.fetchone()


def _prepare(connect, scope, token, installation, handle, preview):
    with connect() as conn, conn.cursor() as cur:
        if preview:
            device=lock_preview_device(cur,scope,installation,token)
        else:
            principal=lock_session(cur,scope,token)
            cur.execute("""SELECT * FROM saas_a01_push_installations WHERE installation=%s AND generation=%s
                           AND revoked_at IS NULL AND expires_at>clock_timestamp() FOR SHARE""",
                        (installation,scope.generation))
            device=cur.fetchone()
            if not device or (principal['tenant_id'],principal['telegram_id'])!=(str(device['tenant_id']),device['actor_id']):
                raise Denied(404)
        notice=_get(cur,scope,installation,handle)
        profile,payload=_visible(cur,notice,device)
        return profile,payload,notice['message'],notice['stamp_us']


async def _proof(profile, payload, message, at, preview):
    from tenant_mobile_a01_sources import _instagram_request
    args={'notice_thread':payload['thread'],'notice_message':message,
          'notice_generation':payload['generation'],'notice_peer':payload['peer']} if preview else {'read_scope':payload['thread']}
    answer=await _instagram_request(profile,args)
    if (answer.get('thread'),answer.get('peer'),answer.get('generation')) != (
            payload['thread'],payload['peer'],payload['generation']):
        raise Denied(404)
    if preview and (answer.get('source'),answer.get('mid'),answer.get('ts')) != ('instagram',message,at):
        raise Denied(404)
    return answer


async def resolve(connect, scope, token, installation, handle, preview=False):
    from tenant_mobile_a01_sources import _seal
    from tenant_push_payload import _notification_text
    store=settings()
    if not enabled() or store is None:
        raise Denied(404)
    prepared=await dialog_io.run(_prepare,connect,scope,token,installation,handle,preview)
    profile,payload,message,at=prepared
    answer=await _proof(profile,payload,message,at,preview)
    if prepared!=await dialog_io.run(_prepare,connect,scope,token,installation,handle,preview):
        raise Denied(404)
    if not preview:
        return {'source':'instagram','dialog_id':_seal(scope,token,'instagram','dialog',
                    [payload['source'],payload['thread'],payload['source_revision']])}
    raw_kind=answer.get('kind')
    kind=next((name for name,values in (('photo',('image','sticker')),('voice',('audio','voice')),
             ('video',('video',)),('document',('file','attachment','share'))) if raw_kind in values),'text')
    try:
        stamp=datetime.fromtimestamp(at/1_000_000,timezone.utc).isoformat()
    except (ValueError,OSError,OverflowError):
        raise Denied(404) from None
    return {'source':'instagram','kind':kind,
            'sender':_notification_text(answer.get('sender'),80,display_label=True),
            'text':_notification_text(answer.get('text'),180) if kind=='text' else '',
            'at':stamp,'group':store.digest('ig-card-group',installation,payload['source'],
                       payload['thread'],payload['source_revision']).hex()}


def _claim(connect, scope):
    with connect() as conn, conn.cursor() as cur:
        cur.execute("""UPDATE saas_a01_push_ig_notices SET status='unknown'
             WHERE generation=%s AND status='sending' AND claimed_at<clock_timestamp()-interval '5 minutes'""",
            (scope.generation,))
        cur.execute("""UPDATE saas_a01_push_ig_notices SET status='skipped'
             WHERE generation=%s AND status='pending' AND created_at<=clock_timestamp()-interval '10 minutes'""",
            (scope.generation,))
        cur.execute("""SELECT handle,installation FROM saas_a01_push_ig_notices
           WHERE generation=%s AND status='pending' ORDER BY created_at,handle LIMIT 1 FOR UPDATE SKIP LOCKED""",
            (scope.generation,))
        candidate=cur.fetchone()
        if candidate:
            cur.execute("""UPDATE saas_a01_push_ig_notices SET status='sending',claimed_at=clock_timestamp()
                          WHERE handle=%s""",(candidate['handle'],))
        return candidate


def _delivery_context(cur,scope,candidate):
    cur.execute("""SELECT * FROM saas_a01_push_installations WHERE installation=%s AND generation=%s
                   AND revoked_at IS NULL AND expires_at>clock_timestamp() FOR UPDATE""",
                (candidate['installation'],scope.generation))
    device=cur.fetchone()
    notice=_get(cur,scope,candidate['installation'],candidate['handle'])
    profile,payload=_visible(cur,notice,device)
    current=require_member(cur,scope,device['browser_id'])
    if current['tenant_id']!=profile['tenant_id'] or current['actor_id']!=profile['telegram_id'] or notice['status']!='sending':
        raise Denied(404)
    return device,(profile,payload,notice['message'],notice['stamp_us'])


def _inspect(connect,scope,candidate):
    with connect() as conn,conn.cursor() as cur:
        return _delivery_context(cur,scope,candidate)[1]


def _finish(connect,scope,candidate,verified,transport):
    store=settings()
    with connect() as conn,conn.cursor() as cur:
        status='skipped'
        if store and verified:
            try:
                device,prepared=_delivery_context(cur,scope,candidate)
                if prepared!=verified:
                    raise Denied(404)
                token=store.cipher.decrypt(bytes(device['encrypted_token'])).decode('ascii')
            except (Denied,TenantLinearError,InvalidToken):
                pass
            else:
                try:
                    result=transport(token,provider_payload(candidate['handle']))
                except Exception:
                    result='unknown'
                if result=='unregistered':
                    cur.execute("""UPDATE saas_a01_push_installations SET revoked_at=clock_timestamp()
                                    WHERE installation=%s AND token_digest=%s""",
                                (device['installation'],device['token_digest']))
                status='delivered' if result=='accepted' else 'unknown'
        cur.execute("""UPDATE saas_a01_push_ig_notices SET status=%s WHERE handle=%s AND status='sending'""",
                    (status,candidate['handle']))


async def send_once(connect,scope,transport):
    if not enabled():
        return False
    candidate=await dialog_io.run(_claim,connect,scope)
    if not candidate:
        return False
    try:
        prepared=await dialog_io.run(_inspect,connect,scope,candidate)
        await _proof(*prepared,True)
    except (Denied,TenantLinearError):
        prepared=None
    await dialog_io.run(_finish,connect,scope,candidate,prepared,transport)
    return True
