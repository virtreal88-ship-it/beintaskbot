"""A01 bearer-only, read-only projections for additional authorized sources."""
import base64
from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
import re

from aiohttp import ClientError, ClientSession, ClientTimeout, web
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from psycopg import Error as PostgresError

from tenant_linear_policy import TenantLinearError
from tenant_mobile_a01_login import Denied, HEADERS, PREFIX, bearer, lock_session
from tenant_scoped_access_store import read_access_profile
from worker_crm_capacity import dialog_io, session_io

SOURCES = ('site', 'tiktok', 'instagram')
NAMES = {'site':'Website chat', 'tiktok':'TikTok', 'instagram':'Instagram'}
OPAQUE = re.compile(r'[A-Za-z0-9_-]{40,2048}')
DECIMAL = re.compile(r'[0-9]{1,19}')
PAGE = 20
MAX_REMOTE = 4 * 1024 * 1024


def _raw(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf-8')


def _key(scope, token, purpose):
    return hmac.digest(token.encode('ascii'), _raw(['a01-read-v1', scope.generation, purpose]), 'sha256')


def _seal(scope, token, source, purpose, value):
    nonce = os.urandom(12)
    encrypted = AESGCM(_key(scope, token, purpose)).encrypt(nonce, _raw(value), _raw(source))
    handle = base64.urlsafe_b64encode(nonce + encrypted).decode('ascii').rstrip('=')
    if not OPAQUE.fullmatch(handle):
        raise Denied(503)
    return handle


def _open(scope, token, source, purpose, handle):
    if not OPAQUE.fullmatch(handle):
        raise Denied(404)
    try:
        data = base64.urlsafe_b64decode(handle + '=' * (-len(handle) % 4))
        if base64.urlsafe_b64encode(data).decode('ascii').rstrip('=') != handle:
            raise ValueError
        decoded = AESGCM(_key(scope,token,purpose)).decrypt(data[:12],data[12:],_raw(source))
        return json.loads(decoded)
    except (ValueError, InvalidTag):
        raise Denied(404) from None


def _marker(scope, token, source, key):
    return hmac.digest(_key(scope,token,'stable-row'), _raw([source,key]), 'sha256').hex()


def _numeric(value, maximum=10**6):
    if not DECIMAL.fullmatch(value) or int(value) > maximum:
        raise Denied(400)
    return int(value)


def _time(value):
    if isinstance(value, datetime):
        obj = value
    else:
        try:
            if isinstance(value,str):
                obj = datetime.fromisoformat(value)
            elif type(value) is int:
                scale = 10**6 if value >= 10**14 else 1000 if value >= 10**11 else 1
                obj = datetime.fromtimestamp(value / scale, timezone.utc)
            else:
                return None
        except (ValueError, OverflowError, OSError):
            return None
    if obj.tzinfo is None:
        return None
    return obj.isoformat()


def _title(row, source):
    return str(row.get('title') or row.get('customer_name') or row.get('username') or NAMES[source])[:240]


def _unread(value):
    return min(max(value,0), 10**6) if type(value) is int else 0


def _row(scope, token, source, key, row, *, stamp, preview=None, unread=None):
    return {'id':_seal(scope,token,source,'dialog',key), 'row_key':_marker(scope,token,source,key),
            'title':_title(row,source), 'source':source, 'source_name':NAMES[source],
            'at':_time(stamp), 'preview':preview[:300] if isinstance(preview,str) else '',
            'unread':_unread(unread)}


def _message(scope, token, source, key, index, direction, text, at, kind):
    if not isinstance(index,(str,int)) or direction not in {'incoming','outgoing'}:
        return None
    deleted = kind == 'deleted'
    attachment = kind == 'attachment'
    display_text = text[:4000] if isinstance(text,str) and not deleted else ''
    if not display_text and not deleted and not attachment:
        return None
    return {'id':_marker(scope,token,source,[key,str(index)]), 'direction':direction,
            'text':display_text, 'kind':'deleted' if deleted else 'attachment' if attachment else 'text',
            'at':_time(at)}


def _validated_member(connect, scope, token):
    with connect() as conn, conn.cursor() as cur:
        profile = lock_session(cur,scope,token)
    return profile


def _profile(cur, session):
    current=read_access_profile(cur,session['tenant_id'],session['telegram_id'],lock=False)
    if not current:
        raise Denied(403)
    return current


def _site_binding(cur, session):
    from tenant_dialog_rollout import guard
    from tenant_operator_access import access
    from tenant_operator_widget_queue import source
    tenant,_,policy=access(cur,session)
    rollout=guard(cur,tenant)
    binding=source(cur,policy.profile)
    if not binding or not rollout.enforced:
        raise Denied(404)
    return binding[0],policy,rollout


def _tiktok_binding(cur, session):
    from tenant_zernio_dialog_api import ENABLED, staff_receiver
    from tenant_zernio_webhook import configured_receiver
    from tenant_zernio_staff_access import principal
    from tenant_zernio_dialog_read import _staff
    current=_profile(cur,session)
    owner=current.get('role')=='owner'
    cfg=configured_receiver(os.environ) if owner and os.getenv(ENABLED)=='1' else staff_receiver(os.environ) if not owner else None
    if not cfg or cfg.tenant_id!=session['tenant_id']:
        raise Denied(404)
    if owner:
        # Current exact active incarnation and owner rather than stale client capability.
        if not principal(cur,session,cfg.source_id,cfg.account_id,cfg.incarnation,receiver=cfg).owner:
            raise Denied(404)
    else:
        _staff(cur,session,cfg)
    return cfg,owner


def _instagram_binding(cur, session):
    from tenant_instagram_work import principal
    from tenant_instagram_source import source_for
    _,_,current=principal(cur,session)
    return source_for(session['tenant_id']),current


def _context(connect, scope, token, source):
    session=_validated_member(connect,scope,token)
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SET LOCAL lock_timeout='1s'")
        cur.execute("SET LOCAL statement_timeout='5s'")
        # Native source screens are direct navigation into Dialogs, not an
        # operation embedded in another module. Preserve the profile's fence.
        from tenant_member_access import hidden_module_pages
        from tenant_policy import TenantPolicy
        if 'dialogs' in hidden_module_pages(TenantPolicy(_profile(cur,session))):
            raise Denied(404)
        if source=='site':
            return session, _site_binding(cur,session)[0]
        if source=='tiktok':
            cfg,_=_tiktok_binding(cur,session)
            return session, [cfg.source_id,cfg.incarnation]
        if source=='instagram':
            return session, _instagram_binding(cur,session)[0]
    raise Denied(404)


async def _instagram_request(session, params):
    from tenant_instagram_api import target
    try:
        endpoint,headers=target(session,'dialogs')
        async with ClientSession(timeout=ClientTimeout(total=8),trust_env=False) as client:
            async with client.get(endpoint,params=params,headers=headers,allow_redirects=False) as response:
                if response.status in (403,404):
                    raise Denied(404)
                if response.status!=200 or response.content_type!='application/json':
                    raise Denied(503)
                raw=bytearray()
                async for part in response.content.iter_chunked(65536):
                    raw.extend(part)
                    if len(raw)>MAX_REMOTE:
                        raise Denied(503)
                page=json.loads(raw)
                if not isinstance(page,dict):
                    raise Denied(503)
                return page
    except (ClientError, TimeoutError, KeyError, ValueError):
        raise Denied(503) from None


def _local_page(connect, source, session, boundary, key):
    with connect() as conn,conn.cursor() as cur:
        cur.execute("SET LOCAL lock_timeout='1s'")
        cur.execute("SET LOCAL statement_timeout='5s'")
        if source=='tiktok':
            from tenant_zernio_dialog_read import history,list_dialogs,staff_history,staff_list_dialogs
            from tenant_zernio_direct_info import enrich_authorized_result,info_enabled
            cfg,owner=_tiktok_binding(cur,session)
            binding=[cfg.source_id,cfg.incarnation]
            if key is not None:
                if not isinstance(key,list) or len(key)!=4 or binding!=key[:2]:
                    raise Denied(404)
                args=dict(thread=key[2],expected_revision=key[3],before=boundary,limit=PAGE)
                page=(history(cur,session,cfg.source_id,cfg.account_id,cfg.incarnation,fresh_scope=cfg,**args)
                      if owner else staff_history(cur,session,cfg,**args))
            else:
                args=dict(before=boundary,limit=PAGE)
                page=(list_dialogs(cur,session,cfg.source_id,cfg.account_id,cfg.incarnation,fresh_scope=cfg,**args)
                      if owner else staff_list_dialogs(cur,session,cfg,**args))
            if info_enabled(os.environ):
                page=enrich_authorized_result(cur,cfg,page,detail=key is not None,include_preview=owner)
            return page,binding
        instance,policy,rollout=_site_binding(cur,session)
        if key is None:
            from tenant_operator_widget_queue import cards
            cards_page,_=cards(cur,policy,'all',rollout)
            end=boundary+PAGE
            return {'dialogs':cards_page[boundary:end],'next_offset':end if end<len(cards_page) else None},instance
    if not isinstance(key,list) or len(key)!=3 or key[0]!=instance:
        raise Denied(404)
    from tenant_operator_widget_queue import history
    params=dict(provider='operator_widget', channel_id=key[0], lead_id=key[1], conversation_id=key[2])
    return history(session,params,boundary),instance


def _instagram_page(connect, session, page, key, offset):
    from tenant_instagram_work import require_route, route_key
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SET LOCAL lock_timeout='1s'")
        cur.execute("SET LOCAL statement_timeout='5s'")
        source,current=_instagram_binding(cur,session)
        # Use the exact same current route visibility predicate as the browser,
        # without _observe(), staff admissions, chronology writes, or actions.
        if key is not None:
            d=page.get('dialog') or {}
            if (not isinstance(key,list) or len(key)!=3 or key[0]!=source or d.get('provider')!='instagram'
                    or d.get('id')!=key[1] or not d.get('peer')):
                raise Denied(404)
            route=route_key(current,key[1],d['peer'],d.get('generation'))
            if route[-1]!=key[2]:
                raise Denied(404)
            require_route(cur,current,key[1],d['peer'],d.get('generation'))
            return page,source
        if page.get('provider')!='instagram' or not isinstance(page.get('dialogs'),list) or len(page['dialogs'])>PAGE:
            raise Denied(503)
        dialogs=[]
        for d in sorted(page['dialogs'],key=lambda row:row['id']):
            if not d.get('peer'):
                continue
            route=route_key(current,d['id'],d['peer'],page.get('generation'))
            try:
                work=require_route(cur,current,d['id'],d['peer'],page.get('generation'))
            except TenantLinearError as exc:
                if exc.status!=404:
                    raise
                continue
            dialogs.append({**d,'native_revision':route[-1],'unread':0 if work.get('state')=='closed' else d.get('unread')})
        order={row['id']:i for i,row in enumerate(page['dialogs'])}
        return {'dialogs':sorted(dialogs,key=lambda row:order[row['id']]),
                'next_offset':offset+PAGE if len(page['dialogs'])==PAGE else None},source


def _queries(request, allowed):
    if not set(request.query)<=allowed or any(len(request.query.getall(k))!=1 for k in request.query):
        raise Denied(400)


def _list_view(scope,token,source,page,binding):
    result=[]
    for row in page['dialogs']:
        if source=='site':
            key=[binding,row['lead_id'],row['conversation_id']]
            stamp,preview,unread=row['last_message_at'],row.get('last_message_preview'),row.get('unread_count')
        elif source=='tiktok':
            key=[*binding,row['thread'],row['journal_source_revision']]
            stamp,preview,unread=row.get('last_message_at'),row.get('preview'),row.get('unread_count')
        else:
            key=[binding,row['id'],row['native_revision']]
            stamp,preview,unread=row.get('updated'),row.get('preview'),row.get('unread')
        result.append(_row(scope,token,source,key,row,stamp=stamp,preview=preview,unread=unread))
    payload={'read_only':True, 'dialogs':result}
    if source=='site':
        payload['next_offset']=page['next_offset']
    else:
        cursor=page.get('next_before') if source=='tiktok' else page.get('next_offset')
        payload['next_before']=_seal(scope,token,source,'page',[binding,cursor]) if cursor is not None else None
    return payload


def _history_view(scope,token,source,key,handle,page):
    rows=page.get('messages')
    if not isinstance(rows,list) or len(rows)>(50 if source=='site' else PAGE):
        raise Denied(503)
    messages=[]
    for m in rows:
        if source=='tiktok':
            ident=m.get('message')
            direction='outgoing' if m.get('outgoing')==1 else 'incoming'
            stamp=m.get('sent_at')
            kind='attachment' if m.get('attachments') else 'text'
        else:
            ident=m.get('id')
            direction=m.get('direction')
            stamp=m.get('ts') if source=='instagram' else m.get('happened_at')
            kind=m.get('kind') if source=='instagram' else 'attachment' if m.get('widget_attachment') else 'text'
            if source=='instagram' and kind in {'audio','image','file','video','voice','sticker','share'}:
                kind='attachment'
        value=_message(scope,token,source,key,ident,direction,m.get('body'),stamp,kind)
        if value:
            if source=='instagram':
                from tenant_mobile_a01_source_media import attachments
                media=attachments(scope,token,key,m)
                if media:
                    value['attachments']=media
            messages.append(value)
    cursor=page.get('next_before')
    if source=='instagram':
        cursor=rows[0].get('id') if rows and page.get('more') is True else None
    return {
        'read_only':True,
        'dialog':{'id':handle,'source':source,'source_name':NAMES[source],'title':_title(page.get('dialog',page),source)},
        'messages':messages,
        'next_before':_seal(scope,token,source,'history',[_marker(scope,token,source,key),cursor]) if source!='site' and cursor is not None else cursor,
    }


def register_sources(app, *, gate, connect):
    """Add three GET-only routes to the existing configured A01 bearer shell."""
    response_headers={**HEADERS,'Cross-Origin-Resource-Policy':'same-origin','X-Content-Type-Options':'nosniff'}

    @gate
    async def capabilities(request, scope):
        _queries(request,set())
        token=bearer(request)
        session=await session_io.run(_validated_member,connect,scope,token)
        authorized=[]
        for source in SOURCES:
            try:
                await dialog_io.run(_context,connect,scope,token,source)
            except (Denied,TenantLinearError) as exc:
                if exc.status not in (403,404,409):
                    raise
                # Do not let one unassigned/disabled source suppress another.
                continue
            except PostgresError:
                continue
            authorized.append(source)
        if await session_io.run(_validated_member,connect,scope,token)!=session:
            raise Denied(403)
        from tenant_mobile_a01_bell import enabled as bell_enabled
        result={'sources':authorized}
        if bell_enabled():
            result['crm_bell']=True
        return web.json_response(result,headers=response_headers)

    async def project(request, scope, detail):
        source=request.match_info.get('source')
        if source not in SOURCES:
            raise Denied(404)
        _queries(request,{'before'} if detail or source!='site' else {'offset'})
        token=bearer(request)
        handle=request.match_info.get('handle') if detail else None
        key=_open(scope,token,source,'dialog',handle) if handle else None
        raw=request.query.get('before')
        session,binding=await dialog_io.run(_context,connect,scope,token,source)
        if detail:
            if not isinstance(key,list) or len(key)!=(4 if source=='tiktok' else 3):
                raise Denied(404)
            if (key[:2] if source=='tiktok' else key[0])!=binding:
                raise Denied(404)
        if source=='site':
            boundary=(_numeric(raw,2**63-1) if raw else None) if detail else _numeric(request.query.get('offset','0'))
        elif raw is not None:
            opened=_open(scope,token,source,'history' if detail else 'page',raw)
            expected = _marker(scope,token,source,key) if detail else binding
            if not isinstance(opened,list) or len(opened)!=2 or opened[0]!=expected:
                raise Denied(404)
            boundary=opened[1]
            if source=='instagram':
                if detail and (not isinstance(boundary,str) or not 1<=len(boundary)<=1024):
                    raise Denied(400)
                if not detail and (type(boundary) is not int or not 0<=boundary<=10**6):
                    raise Denied(400)
        else:
            boundary=0 if source=='instagram' and not detail else None
        if source=='instagram':
            params={'limit':str(PAGE)}
            if detail:
                params['thread']=key[1]
                if boundary:
                    params['before']=boundary
            else:
                params['offset']=str(boundary)
            raw_page=await _instagram_request(session,params)
            page,source_after=await dialog_io.run(_instagram_page,connect,session,raw_page,key,boundary)
        else:
            page,source_after=await dialog_io.run(_local_page,connect,source,session,boundary,key)
        # Fence current bearer/browser and provider/account binding after slow
        # reads. A bearer cannot carry visibility across rebind or revocation.
        if source_after!=binding or await dialog_io.run(_context,connect,scope,token,source)!=(session,binding):
            raise Denied(404)
        view=_history_view(scope,token,source,key,handle,page) if detail else _list_view(scope,token,source,page,binding)
        if detail and raw is None:
            from tenant_mobile_a01_source_crm import _enabled as crm_enabled
            if crm_enabled() and (source != 'site' or (page.get('dialog') or {}).get('widget_history_scope') == 'full'):
                view['crm_panel'] = True
            from tenant_mobile_a01_source_actions import capability
            work=await dialog_io.run(capability,connect,scope,token,source,session,key,page)
            if work:
                from tenant_mobile_a01_source_ai import draft_capability, review_capability
                draft=await dialog_io.run(draft_capability,connect,scope,token,source,session,key,page,work)
                review=(await dialog_io.run(review_capability,connect,scope,token,session,key,work)
                        if source=='tiktok' else {})
                view.update(work={**work,**draft,**review},read_only=not any(value is True for value in work.values()))
            if await dialog_io.run(_context,connect,scope,token,source)!=(session,binding):
                raise Denied(404)
            from tenant_mobile_a01_source_reads import receipt
            reference=receipt(scope,token,source,key,page)
            if reference:
                view['read_receipt']=reference
        return web.json_response(view,headers=response_headers)

    async def filtered(request,scope,source):
        from tenant_mobile_a01_filters import (SOURCE_FIELDS,instagram_page,local_site,local_tiktok,
                                              next_page,open_page,parse)
        if source not in SOURCES or 'offset' in request.query:
            raise Denied(400)
        _queries(request,{'before'}|SOURCE_FIELDS[source])
        token=bearer(request)
        q=parse(source,{k:request.query[k] for k in request.query if k!='before'})
        session,binding=await dialog_io.run(_context,connect,scope,token,source)
        before=request.query.get('before')
        boundary=(open_page(scope,token,source,binding,q,before) if before is not None
                  else 0 if source=='site' else None)
        if source=='site' and (type(boundary) is not int or not 0<=boundary<=10**6):
            raise Denied(400)
        if source=='site':
            page=await dialog_io.run(local_site,connect,scope,token,session,binding,q,boundary)
        elif source=='tiktok':
            page=await dialog_io.run(local_tiktok,connect,scope,token,session,binding,q,boundary)
        else:
            if boundary is not None and (not isinstance(boundary,list) or len(boundary)!=2
                    or type(boundary[0]) is not int or not 0<=boundary[0]<=10**6):
                raise Denied(400)
            page=await instagram_page(connect,scope,token,session,binding,q,boundary)
        if await dialog_io.run(_context,connect,scope,token,source)!=(session,binding):
            raise Denied(404)
        cursor=page.get('next_before') if source=='tiktok' else page.get('next_offset')
        body=_list_view(scope,token,source,page,binding)
        body.pop('next_offset',None)
        body['next_before']=next_page(scope,token,source,binding,q,cursor)
        for projected,row in zip(body['dialogs'],page['dialogs']):
            projected['new_company']=bool(row.get('new_companies'))
        if source=='site':
            body['agents']=page.get('agents',[])
        return web.json_response(body,headers=response_headers)

    @gate
    async def list_page(request, scope):
        try:
            source=request.match_info.get('source')
            if set(request.query)-{'offset','before'}:
                return await filtered(request,scope,source)
            return await project(request,scope,False)
        except TenantLinearError:
            raise
        except (PostgresError,KeyError,TypeError,ValueError):
            raise Denied(503) from None

    @gate
    async def history_page(request, scope):
        try:
            return await project(request,scope,True)
        except TenantLinearError:
            raise
        except (PostgresError,KeyError,TypeError,ValueError):
            raise Denied(503) from None

    app.router.add_get(PREFIX+'/sources/capabilities',capabilities,allow_head=False)
    app.router.add_get(PREFIX+'/sources/{source}/dialogs',list_page,allow_head=False)
    app.router.add_get(PREFIX+'/sources/{source}/dialogs/{handle}/history',history_page,allow_head=False)

    from tenant_mobile_a01_source_actions import register_actions
    register_actions(app,gate=gate,connect=connect)

    from tenant_mobile_a01_source_media import register_media_read, register_media_upload
    register_media_read(app,gate=gate,connect=connect)
    register_media_upload(app,gate=gate,connect=connect)
