"""Existing CRM notification-center policy on the normal A01 bearer."""
import os
import re
from urllib.parse import parse_qsl, urlsplit
from uuid import UUID

from aiohttp import web

import tenant_notification_center as center
from tenant_mobile_a01_login import Denied, HEADERS, PREFIX, bearer, lock_session
from worker_crm_capacity import record_read_io


def enabled():
    return os.environ.get('BEINONE_A01_CRM_BELL_ENABLED')=='true'


def _candidate(row):
    if row.get('target_state')!='legacy':
        return None
    url=row.get('target_url') or ''
    if not isinstance(url,str) or len(url)>2000 or any(ord(ch)<32 for ch in url):
        return None
    try:
        parts=urlsplit(url)
        pairs=parse_qsl(parts.query,keep_blank_values=True,strict_parsing=True,errors='strict',max_num_fields=12)
    except (ValueError,UnicodeError):
        return None
    fields=dict(pairs)
    if (parts.scheme or parts.netloc or parts.fragment or parts.path!='/app'
            or len(fields)!=len(pairs) or fields.get('view')!='dialogs'):
        return None
    event=(row.get('event_key') or '').split(':')
    if len(event)==2 and re.fullmatch(r'[a-f0-9-]{36}',event[1]):
        if event[0]=='instagram_incoming' and fields=={'view':'dialogs','instagram_notice':event[1]}:
            return 'instagram',event[1]
        if event[0]=='tiktok_incoming' and fields=={'view':'dialogs'} and event[1]==str(row['id']):
            return 'tiktok',event[1]
    if (set(fields)-{'view','provider','channel_id','conversation_id','lead_id','open_dialog'}
            or fields.get('provider','connect')!='connect' or fields.get('open_dialog','1')!='1'):
        return None
    lead,channel,address=(fields.get(k,'') for k in ('lead_id','channel_id','conversation_id'))
    from tenant_mobile_a01_dialog import DIRECT_ADDRESS
    if (not re.fullmatch(r'[1-9][0-9]{0,18}',lead) or int(lead)>=2**63
            or not re.fullmatch(r'[a-f0-9-]{36}',channel) or not DIRECT_ADDRESS.fullmatch(address)):
        return None
    return 'whatsapp',(int(lead),channel,address)


def _profile(cur,scope,token):
    cur.execute("SET LOCAL lock_timeout='1500ms'")
    cur.execute("SET LOCAL statement_timeout='8s'")
    if not enabled():
        raise Denied(404)
    return lock_session(cur,scope,token)


def listing(connect,scope,token,status,limit,before):
    # Hold the native browser and membership grants while existing PWA code
    # applies the same recipient filters, counts and continuation.
    with connect() as conn,conn.cursor() as cur:
        principal=_profile(cur,scope,token)
        data=center.listing(principal,status,limit,before)
        result={key:data[key] for key in ('unread_count','next_before','status')}
        if data.get('priority_available'):
            result['priority_available']=True
        result['notifications']=[{**{k:row[k] for k in ('id','created_at','read_at','title','body','kind')},
                              'can_open_dialog':bool(_candidate(row))} for row in data['notifications']]
        return result


def mark(connect,scope,token,ident):
    # Unlike open/resolve, this is a separate explicit one-item user action.
    with connect() as conn,conn.cursor() as cur:
        return center.mark_read(_profile(cur,scope,token),ident)


def _route(connect,scope,token,ident):
    from tenant_mobile_a01_dialog import authorized
    with connect() as conn,conn.cursor() as cur:
        principal=_profile(cur,scope,token)
        tenant,actor,policy=center._access(cur,principal)
        sql,params=center._eligible(cur,tenant,actor,policy)
        cur.execute(sql+'SELECT * FROM eligible WHERE id=%s::uuid',(*params,ident))
        row=cur.fetchone()
        candidate=_candidate(center._public(row)) if row else None
        if not candidate:
            raise Denied(404)
        source,ref=candidate
        if source=='whatsapp':
            lead,channel,address=ref
            _,route,_=authorized(cur,scope,token,lead,'view')
            if route[1:]!=(channel,address,lead):
                raise Denied(404)
            return principal,source,str(lead)
        if source=='tiktok':
            from tenant_new_company_bell import focus_owner,resolve_tiktok
            if not focus_owner(policy,tenant) or policy.action_scope('dialogs','view')=='none' or not policy.allows('dialogs'):
                raise Denied(404)
            route=resolve_tiktok(cur,policy.profile,ref)
            return principal,source,[route['channel_id'],route['conversation_id'],route['source_revision']]
        from tenant_instagram_notices import _authorized
        cur.execute("""SELECT payload FROM saas_crm_notice_events
                       WHERE tenant_id=%s AND id=%s AND kind='instagram' AND event='incoming_message'""",(tenant,ref))
        event=cur.fetchone()
        if not event or not _authorized(cur,principal,event['payload']):
            raise Denied(404)
        payload=event['payload']
        return principal,source,[payload['source'],payload['thread'],payload['source_revision'],payload['peer'],payload['generation']]


async def target(connect,scope,token,ident):
    from tenant_mobile_a01_sources import _context,_instagram_request,_seal,_marker
    initial=await record_read_io.run(_route,connect,scope,token,ident)
    principal,source,proof=initial
    if source=='whatsapp':
        return {'source':source,'id':proof}
    channel,thread,revision=proof[:3]
    owner,binding=await record_read_io.run(_context,connect,scope,token,source)
    if owner!=principal or (binding[0] if source=='tiktok' else binding)!=channel:
        raise Denied(404)
    if source=='instagram':
        peer,generation=proof[3:]
        route=await _instagram_request(principal,{'read_scope':thread})
        if (route.get('thread'),route.get('peer'),route.get('generation'))!=(thread,peer,generation):
            raise Denied(404)
        key=proof[:3]
    else:
        key=[*binding,thread,revision]
    if initial!=await record_read_io.run(_route,connect,scope,token,ident):
        raise Denied(404)
    return {'source':source,'id':_seal(scope,token,source,'dialog',key),'row_key':_marker(scope,token,source,key)}


def register_bell(app, *, gate, connect):
    @gate
    async def handle(request,scope):
        if not enabled():
            raise Denied(404)
        token=bearer(request)
        ident=request.match_info.get('notice')
        if len(request.query)!=len(set(request.query)):
            raise Denied(400)
        if ident is None:
            if set(request.query)-{'status','limit','before'}:
                raise Denied(400)
            result=await record_read_io.run(listing,connect,scope,token,request.query.get('status','unread'),
                request.query.get('limit',20),request.query.get('before',''))
        else:
            if request.query or request.can_read_body:
                raise Denied(400)
            try:
                if str(UUID(ident))!=ident:
                    raise ValueError
            except (ValueError,TypeError,AttributeError):
                raise Denied(404) from None
            result=(await record_read_io.run(mark,connect,scope,token,ident) if request.method=='POST'
                    else await target(connect,scope,token,ident))
        return web.json_response(result,headers=HEADERS)

    path=PREFIX+'/notifications'
    app.router.add_get(path,handle,allow_head=False)
    app.router.add_get(path+'/{notice}/dialog',handle,allow_head=False)
    app.router.add_post(path+'/{notice}/read',handle)
