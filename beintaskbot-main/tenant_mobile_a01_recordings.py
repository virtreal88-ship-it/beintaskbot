"""Read-only playback of real retained browser-call audio on its exact A01 route."""
import os
from aiohttp import web

from tenant_mobile_a01_login import Denied, HEADERS
from tenant_linear_policy import TenantLinearError
from worker_crm_capacity import dialog_io

# Query only a genuine PWA browser-call recording linked by the existing
# call-recording system message. Imported test bundles cannot be promoted.
_actual_call = """JOIN saas_browser_calls c ON c.id=rec.browser_call_id AND c.tenant_id=rec.tenant_id
 AND c.recording_id=rec.id AND c.channel_id=rec.channel_id AND c.conversation_id=rec.conversation_id
 AND c.lead_id=rec.lead_id AND c.state='ended' AND c.consent IS TRUE"""
match_recording = """SELECT 1 FROM saas_test_call_recordings rec """ + _actual_call + """
 JOIN saas_connect_conversations source ON source.tenant_id=rec.tenant_id AND source.lead_id=rec.lead_id
    AND source.connect_channel_id=rec.channel_id AND source.conversation_id=rec.conversation_id
 WHERE rec.tenant_id=m.tenant_id AND rec.lead_id=m.kommo_lead_id
   AND 'connect:'||rec.channel_id::text=m.channel
   AND rec.id::text=m.raw->>'recording_id' AND m.external_id='internal:call-recording:'||rec.id::text
   AND m.raw->'message_deleted' IS DISTINCT FROM 'true'::jsonb"""


def enabled():
    return os.environ.get('BEINONE_A01_CALL_RECORDINGS_ENABLED')=='true'


def ready(cur):
    if not enabled():
        return False
    cur.execute("""SELECT EXISTS(SELECT 1 FROM pg_attribute
      WHERE attrelid=to_regclass('saas_test_call_recordings') AND attname='browser_call_id' AND NOT attisdropped)
      AND to_regclass('saas_browser_calls') IS NOT NULL AS ready""")
    return cur.fetchone()['ready']


def _linked(cur,profile,route,ids):
    cur.execute("""SELECT m.id::text AS message,rec.id::text AS recording,
      rec.complete,rec.duration_ms,rec.expires_at,rec.encrypted IS NOT NULL AND rec.expires_at>clock_timestamp() AS playable,
      c.direction
      FROM saas_crm_messages m JOIN saas_test_call_recordings rec
        ON rec.tenant_id=m.tenant_id AND rec.id::text=m.raw->>'recording_id'
        AND rec.lead_id=m.kommo_lead_id AND rec.channel_id::text=%s
        AND rec.conversation_id=%s AND m.external_id='internal:call-recording:'||rec.id::text
      """ + _actual_call + """
      WHERE m.tenant_id=%s::uuid AND m.channel=%s AND m.kommo_lead_id=%s AND m.id=ANY(%s::uuid[])
        AND m.message_type='call_recording' AND m.direction='system'
        AND m.raw->'message_deleted' IS DISTINCT FROM 'true'::jsonb""",
                (route[1],route[2],profile['tenant_id'],'connect:'+route[1],route[3],ids))
    return {item['message']:item for item in cur.fetchall()}


def project(cur,profile,route,messages):
    ids=[m['id'] for m in messages if m['direction']=='system' and m['kind']=='call_recording']
    if not ids:
        return
    items=_linked(cur,profile,route,ids)
    for message in messages:
        if message['id'] not in ids:
            continue
        item=items.get(message['id'])
        message['text']=''
        if not item:
            message['kind']='unavailable'
            continue
        direction=item.get('direction')
        message['kind']='audio' if item['playable'] else 'call_recording'
        message['media_available']=bool(item['playable'])
        message['call_recording']={'direction':direction if direction in ('inbound','outbound') else 'unknown',
                                   'complete':bool(item['complete']),'duration_ms':item['duration_ms'],
                                   'expires_at':item['expires_at'].isoformat()}


def _read(connect,scope,token,lead,message,head):
    from tenant_call_recordings import load
    from tenant_mobile_a01_dialog import authorized
    from tenant_mobile_a01_media import _hidden
    with connect() as conn,conn.cursor() as cur:
        profile,route,_=authorized(cur,scope,token,lead,'view')
        if _hidden(cur,profile):
            raise Denied(404)
        if not ready(cur):
            return None
        item=_linked(cur,profile,route,[message]).get(message)
    if item is None:
        return None

    def fence(cur,stored):
        current,actual,_=authorized(cur,scope,token,lead,'view')
        if current!=profile or actual!=route or _hidden(cur,current):
            raise Denied(404)
        fresh=_linked(cur,current,actual,[message]).get(message)
        if (not ready(cur) or fresh is None or fresh['recording']!=item['recording']
                or str(stored.get('id'))!=item['recording'] or not stored.get('browser_call_id')):
            raise Denied(404)

    return load(profile,item['recording'],with_type=True,native_guard=fence,metadata_only=head)


async def response(request,scope,connect,token,lead,message):
    if not enabled():
        return None
    from tenant_call_recordings_api import SLOTS, admit
    from tenant_chat_attachment_api import _byte_range

    # Play-only traffic shares the existing account limits and local serving
    # slots. Ordinary photo/audio media retains its separate existing budget.
    def candidate():
        from tenant_mobile_a01_dialog import authorized
        with connect() as conn,conn.cursor() as cur:
            try:
                profile,route,_=authorized(cur,scope,token,lead,'view')
            except (Denied,TenantLinearError) as error:
                if error.status not in (403,404,409):
                    raise
                return None
            if not ready(cur) or message not in _linked(cur,profile,route,[message]):
                return None
            return profile

    profile=await dialog_io.run(candidate)
    if profile is None:
        return None
    admit(profile)
    if SLOTS.locked():
        raise Denied(429)
    async with SLOTS:
        result=await dialog_io.run(_read,connect,scope,token,lead,message,request.method=='HEAD')
    if result is None:
        raise Denied(404)
    data,mime=result
    headers={**HEADERS,'X-Content-Type-Options':'nosniff','Accept-Ranges':'bytes'}
    if request.method=='HEAD':
        return web.Response(status=204,headers=headers)
    selected=_byte_range(request.headers.get('Range'),len(data))
    if selected is False:
        return web.Response(status=416,headers={**headers,'Content-Range':f'bytes */{len(data)}'})
    if selected:
        first,last=selected
        return web.Response(status=206,body=data[first:last+1],content_type=mime,
                            headers={**headers,'Content-Range':f'bytes {first}-{last}/{len(data)}'})
    return web.Response(body=data,content_type=mime,headers=headers)
