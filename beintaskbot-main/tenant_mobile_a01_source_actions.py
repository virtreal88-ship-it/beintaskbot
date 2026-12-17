"""Native bearer adapter for source-scoped PWA work commands. No provider credentials on the wire."""
from functools import partial
from http.client import HTTPException
import json
import os
import time
from uuid import UUID

from aiohttp import ClientError, web
from psycopg import Error as PostgresError

from tenant_browser_calls_api import body
from tenant_linear_policy import TenantLinearError
from tenant_mobile_a01_login import Denied, HEADERS, ORIGIN, PREFIX, bearer, lock_session
from tenant_mobile_a01_sources import (
    SOURCES, _context, _instagram_binding, _marker, _open, _seal, _tiktok_binding,
)
from tenant_mobile_a01_work import enabled
from worker_crm_capacity import dialog_io


# Source-specific PWA meanings; do not infer permission from a native affordance.
ACTIONS = {'accept', 'start', 'close', 'takeover', 'dismiss', 'transfer', 'resume_ai'}
CAPS = ('accept', 'start', 'close', 'takeover', 'dismiss', 'transfer', 'resume_ai', 'reply')
RESPONSE = {**HEADERS, 'Cross-Origin-Resource-Policy': 'same-origin', 'X-Content-Type-Options': 'nosniff'}


def _check(cur, scope, token, session, *, write=True):
    from tenant_member_access import hidden_module_pages
    from tenant_policy import TenantPolicy
    from tenant_scoped_access_store import read_access_profile
    if write and not enabled():
        raise TenantLinearError('native_dialog_write_unavailable', 404)
    try:
        actual = lock_session(cur, scope, token)
        if actual != session:
            raise Denied(404)
        current=read_access_profile(cur,actual['tenant_id'],actual['telegram_id'],lock=True)
        if not current or 'dialogs' in hidden_module_pages(TenantPolicy(current)):
            raise Denied(404)
        return current
    except Denied as exc:
        raise TenantLinearError('native_dialog_access_changed', exc.status) from None


def _widget_params(key):
    return {'provider': 'operator_widget', 'channel_id': key[0],
            'lead_id': key[1], 'conversation_id': key[2]}


def _widget_work(connect, session, key, page):
    dialog = page['dialog']
    life = dialog.get('lifecycle') or {}
    draft=None
    if dialog.get('can_send') is True:
        from tenant_operator_widget_queue import authorized, event_key, scope as widget_scope
        with connect() as conn,conn.cursor() as cur:
            row,actor,_=authorized(cur,session,_widget_params(key),update=True)
            if (row['state']=='accepted' and row['operator_id']==actor and
                    row['version']==life.get('revision') and row['revision']==dialog.get('widget_revision')):
                cur.execute('''SELECT id::text,action FROM saas_tenant_audit_events
                    WHERE tenant_id=%s AND entity_type='operator_widget_dialog' AND entity_id=%s
                    AND action IN ('widget_accept','widget_start','widget_transfer','widget_close')
                    ORDER BY created_at DESC,id DESC LIMIT 1''',(session['tenant_id'],event_key(widget_scope(row))))
                event=cur.fetchone()
                if event and event['action']!='widget_close':
                    draft=event['id']
    return life.get('state'), life.get('revision'), dialog.get('widget_revision'), life.get('last_inbound_id'), draft, {
        **{'can_' + a: life.get('can_' + a) is True for a in CAPS if a != 'reply'},
        'can_reply': dialog.get('can_send') is True,
    }


def _instagram_work(connect, session, key, page):
    from tenant_instagram_work import require_route, route_key, controls, _flags, _should_reopen, _automatic_resume_target
    dialog = page['dialog']
    with connect() as conn, conn.cursor() as cur:
        binding, current = _instagram_binding(cur, session)
        if (binding != key[0] or dialog.get('id') != key[1]
                or route_key(current, key[1], dialog.get('peer'), dialog.get('generation'))[-1] != key[2]):
            raise Denied(404)
        state = require_route(cur, current, key[1], dialog['peer'], dialog['generation'])
        # Match the browser's pure projection without writing on an A01 GET.
        if _should_reopen(state, dialog):
            state = {'state':'waiting', 'revision':state['revision']+1}
        online, update, direct_only = _flags(cur, current)
        controls = controls(current, state, dialog, online, update, direct_only=direct_only)
        if _automatic_resume_target(cur,(session['tenant_id'],*key),current,state):
            controls['work']['available_actions'].append('resume_ai')
        draft=None
        if controls['can_reply']:
            cur.execute('''SELECT id::text,action FROM saas_instagram_dialog_events
                WHERE tenant_id=%s AND source_id=%s AND thread=%s AND source_revision=%s
                AND action IN ('accept','start','takeover','transfer','close','reopen')
                ORDER BY revision DESC LIMIT 1''',(session['tenant_id'],*key))
            event=cur.fetchone()
            if event and event['action'] not in {'close','reopen'}:
                draft=event['id']
    work = controls['work']
    from tenant_instagram_attachments import READ_TYPES
    can_attach=bool(update and controls['can_reply'] and 'media' in (dialog.get('capabilities') or []))
    return work['state'], work['revision'], key[2], work.get('last_incoming'), draft, {
        **{'can_' + a: a in work['available_actions'] for a in CAPS if a != 'reply'},
        'can_reply': controls['can_reply'] is True, 'can_attach':can_attach,
        **({'attachment_types':sorted(READ_TYPES)} if can_attach else {}),
    }


def _tiktok_work(connect, session, key, page):
    from tenant_zernio_direct_work import EVENTS, _get, _key, _public, allowed_actions, enabled as work_enabled, ready
    from tenant_zernio_staff_access import principal, route_work, work_payload, work_enabled as staff_work
    from tenant_zernio_staff_reply import can_reopen, offer
    with connect() as conn, conn.cursor() as cur:
        cfg, owner = _tiktok_binding(cur, session)
        if [cfg.source_id, cfg.incarnation] != key[:2] or page.get('thread') != key[2]:
            raise Denied(404)
        if not (work_enabled(os.environ) and ready(cur)):
            return None, None, None, None, None, {}
        subject = principal(cur, session, cfg.source_id, cfg.account_id, cfg.incarnation, receiver=cfg)
        if owner:
            row = _get(cur, _key(cfg, key[2]), lock=False)
            if not row:
                return None, None, None, None, None, {}
            actions = allowed_actions(_public(row), session['telegram_id'])
            if not actions and staff_work(os.environ) and can_reopen(cur, subject, cfg, key[2], row, os.environ):
                actions = work_payload(subject, row, reopen=True)['work_actions']
        elif staff_work(os.environ):
            row = route_work(cur, subject, key[2], expected_revision=key[3])
            actions = work_payload(subject, row, reopen=can_reopen(cur, subject, cfg, key[2], row, os.environ))['work_actions']
        else:
            return None, None, None, None, None, {}
        offer_profile = {**session, **({'role':'owner'} if owner else {})}
        manual=offer(cur,offer_profile,cfg,{**page,'work':_public(row)},os.environ)
        reply=manual is not None
        can_attach=bool(manual and manual.get('image') is True)
        draft=None
        if reply:
            cur.execute('SELECT to_regclass(%s) IS NOT NULL AS ready',(EVENTS,))
            if cur.fetchone()['ready']:
                cur.execute(f'''SELECT id::text,action,actor_id FROM {EVENTS}
                    WHERE tenant_id=%s AND source_id=%s AND account_id=%s AND incarnation=%s AND conversation_id=%s
                    AND action IN ('accept','start','close','dismiss')
                    ORDER BY created_at DESC,id DESC LIMIT 1''',_key(cfg,key[2]))
                event=cur.fetchone()
                if event and event['action'] in {'accept','start'} and event['actor_id']==session['telegram_id']:
                    draft=event['id']
    return row['state'], row['revision'], key[3], None, draft, {
        **{'can_' + a: a in actions for a in CAPS if a != 'reply'}, 'can_reply':reply, 'can_attach':can_attach,
        **({'attachment_types':['image/jpeg','image/png']} if can_attach else {}),
    }


def capability(connect, scope, token, source, session, key, page):
    """Only returned next to an authorized first history page."""
    if not enabled():
        return None
    if source == 'site':
        state, revision, route_revision, last_inbound, draft, flags = _widget_work(connect, session, key, page)
    elif source == 'instagram':
        state, revision, route_revision, last_inbound, draft, flags = _instagram_work(connect, session, key, page)
    else:
        state, revision, route_revision, last_inbound, draft, flags = _tiktok_work(connect, session, key, page)
    if type(revision) is not int or not isinstance(route_revision,str):
        return None
    proof = [_marker(scope,token,source,key),revision,route_revision]
    if flags.get('can_dismiss') and isinstance(last_inbound,str) and 1<=len(last_inbound)<=512:
        proof.append(last_inbound)
    else:
        flags['can_dismiss']=False
    receipt = _seal(scope,token,source,'work',proof)
    draft_scope=({'draft_scope':_marker(scope,token,source,['draft-v1',key,draft])} if draft is not None else {})
    return {'state':state,'revision':receipt,**draft_scope,**flags}


def _revision(scope, token, source, key, handle):
    opened = _open(scope, token, source, 'work', handle)
    if (not isinstance(opened, list) or len(opened) not in {3,4}
            or opened[0] != _marker(scope,token,source,key)
            or type(opened[1]) is not int or not 0 <= opened[1] < 2**63
            or not isinstance(opened[2],str) or len(opened[2]) != 64
            or any(c not in '0123456789abcdef' for c in opened[2])):
        raise Denied(409)
    if source != 'site' and opened[2] != key[-1]:
        raise Denied(409)
    inbound=opened[3] if len(opened)==4 else None
    if inbound is not None and (not isinstance(inbound,str) or not 1<=len(inbound)<=512):
        raise Denied(409)
    return opened[1], opened[2], inbound


def _site_action(connect, scope, token, session, key, rev, route_rev, inbound, data, reply):
    from tenant_operator_widget_queue import authorized, mutate
    from tenant_beinsystems_operator import OperatorError
    from tenant_operator_widget import handle
    p = _widget_params(key)
    try:
        if not reply:
            with connect() as conn, conn.cursor() as cur:
                _check(cur,scope,token,session)
                row,_,_=authorized(cur,session,p,update=True,lock=True,replay=True,
                                   waiting=data['action']=='accept',require_provider_write=False)
                if row['revision'] != route_rev:
                    raise Denied(409)
                params={**p,'expected_revision':rev,'action':data['action'],'request_id':data['request_id']}
                if data['action']=='dismiss':
                    if inbound is None:
                        raise Denied(409)
                    params.update(message_id=inbound,individual_no_reply=True)
                if data['action']=='transfer':
                    params.update(target_employee_id=data['chosen'],
                                  **({'allow_offline':True} if data['offline'] else {'online_only':True}))
                mutate(session,params,connection=conn)
            return 'applied'

        def guard(cur):
            try:
                current=_check(cur,scope,token,session)
                row,actor,_=authorized(cur,session,p,update=True,lock=True)
            except TenantLinearError as exc:
                # The existing receipt is safely rejected when authorization
                # withdraws before a provider attempt.
                raise OperatorError('Источник недоступен.',exc.status) from None
            if (row['revision']!=route_rev or row['version']!=rev
                    or row['state']!='accepted' or row['operator_id']!=actor):
                raise OperatorError('Обновите диалог.',409)
            return current

        with connect() as conn,conn.cursor() as cur:
            profile=guard(cur)
        answer=handle(profile,{'action':'reply','chat_id':key[1],'revision':route_rev,
                               'request_id':data['request_id'],'text':data['text']},native_guard=guard)
        return answer.get('state','unknown')
    except OperatorError as exc:
        raise TenantLinearError('source_unavailable',exc.status) from None


async def _instagram_action(scope, token, session, key, rev, route_rev, inbound, data, reply):
    from tenant_instagram_api import target
    from tenant_instagram_inbox import _fetch, _forward, _body, dispatch_io
    from tenant_instagram_work import operate
    url,headers=target(session,'dialogs')
    proof=await _fetch(url,headers,{'known':key[1],'proof':'1'})
    if proof.get('provider')!='instagram' or proof.get('thread')!=key[1] or not proof.get('peer'):
        raise Denied(409)
    mode='send' if reply else 'work'
    fields={'text':data['text']} if reply else {'action':data['action']}
    if not reply and data['action']=='dismiss':
        if inbound is None or proof.get('last_incoming')!=inbound:
            raise Denied(409)
        fields['message']=inbound
    if not reply and data['action']=='transfer':
        fields['target']=str(data['chosen'])
    cmd=_body(mode,{'thread':key[1], 'source_revision':route_rev,
                    'revision':rev,'request':data['request_id'],**fields})
    answer=await dispatch_io.run(partial(operate, session,mode,{'dialog':{**proof,'id':key[1]}},route_rev,
           cmd,lambda payload:_forward(url,headers,payload),native_guard=lambda cur:_check(cur,scope,token,session)))
    if not reply and answer.get('state')=='applied':
        from tenant_instagram_queue import updates
        updates.publish(session,key[0])
    return answer.get('state','unknown')


def _tiktok_work_action(connect, scope, token, session, key, rev, route_rev, data):
    from tenant_zernio_direct_work_api import _update
    from tenant_zernio_direct_work import enabled as work_enabled
    from tenant_zernio_staff_access import work_enabled as staff_work
    from tenant_zernio_staff_reply import FLAG, OWNER_FLAG
    with connect() as db, db.cursor() as cur:
        _check(cur,scope,token,session)
        cfg, owner=_tiktok_binding(cur,session)
    action=data['action']
    if (not work_enabled(os.environ) or [cfg.source_id,cfg.incarnation]!=key[:2]
            or not owner and not staff_work(os.environ)
            or action not in {'accept','close'} and not (action=='start' and
                staff_work(os.environ) and os.environ.get(FLAG)=='1' and
                (not owner or os.environ.get(OWNER_FLAG)=='1'))):
        raise Denied(409)

    def guard(cur):
        _check(cur,scope,token,session)
        current, owner_current = _tiktok_binding(cur,session)
        if current!=cfg or owner!=owner_current or not work_enabled(os.environ):
            raise TenantLinearError('route_changed',409)

    _update(connect,{**session,**({'role':'owner'} if owner else {})},cfg,
            {'thread':key[2],'expected_source_revision':route_rev,'expected_work_revision':rev,'action':action},
            staff_enabled=staff_work(os.environ),reopen_env=os.environ,native_guard=guard)
    return 'applied'


async def _tiktok_reply(connect, request, scope, token, session, key, rev, route_rev, data, *, media_reader=None):
    from tenant_zernio_staff_reply import route

    def guard(cur, receiver):
        _check(cur,scope,token,session)
        actual,_=_tiktok_binding(cur,session)
        if actual!=receiver or [receiver.source_id,receiver.incarnation]!=key[:2]:
            raise TenantLinearError('route_changed',409)

    cmd={'expected_tenant_id':session['tenant_id'],'expected_user_id':str(session['telegram_id']),
         'channel_id':key[0],'thread':key[2], 'expected_source_revision':route_rev,
         'expected_work_revision':rev,'request_id':data['request_id'],
         **({'text':data['text']} if media_reader is None else {})}
    adapter=route(member=None,canonical_origin=ORIGIN,connection=connect,native_command=(session,cmd,guard),
                  **({'native_media_reader':media_reader} if media_reader is not None else {}))
    if adapter is None:
        raise Denied(404)
    _,_,handler=adapter
    result=await handler(request)
    if result.status>=500:
        return 'unknown'
    if result.status!=200:
        raise Denied(result.status)
    return json.loads(result.text).get('state','unknown')


def _parse(data, reply):
    fields={'revision','request_id','text' if reply else 'action'}
    if not reply and type(data)is dict and data.get('action')=='transfer':
        fields.add('target')
        if not isinstance(data.get('target'),str) or not 40<=len(data['target'])<=2048:
            raise Denied(400)
    if type(data)is not dict or set(data)!=fields:
        raise Denied(400)
    if not isinstance(data['revision'],str) or not 40<=len(data['revision'])<=2048:
        raise Denied(400)
    v=data['request_id']
    if not isinstance(v,str) or str(UUID(v))!=v or UUID(v).version!=4:
        raise Denied(400)
    value=data['text' if reply else 'action']
    if not isinstance(value,str) or (reply and (not value.strip() or len(value)>4000
            or '\x00' in value or any(0xD800<=ord(c)<=0xDFFF for c in value))) or not reply and value not in ACTIONS:
        raise Denied(400)
    return data


def _unique(pairs):
    obj=dict(pairs)
    if len(obj)!=len(pairs):
        raise ValueError('duplicate field')
    return obj


def register_actions(app, *, gate, connect):
    async def dispatch(request, scope, reply):
        if not enabled():
            raise Denied(404)
        if request.headers.get('Origin') not in (None,ORIGIN) or request.headers.get('Content-Encoding'):
            raise Denied(403)
        source=request.match_info['source']
        if source not in SOURCES or request.query or request.content_type!='application/json':
            raise Denied(400)
        token=bearer(request)
        key=_open(scope,token,source,'dialog',request.match_info['handle'])
        if not isinstance(key,list) or len(key)!=(4 if source=='tiktok' else 3):
            raise Denied(404)
        try:
            data=_parse(json.loads(await body(request,32768),object_pairs_hook=_unique),reply)
            if not reply and data['action']=='resume_ai' and source!='instagram':
                raise Denied(404)
            rev,route_rev,inbound=_revision(scope,token,source,key,data['revision'])
            session,binding=await dialog_io.run(_context,connect,scope,token,source)
            if (key[:2] if source=='tiktok' else key[0])!=binding:
                raise Denied(409)
            if not reply and data['action']=='transfer':
                data.update(_transfer_selection(scope,token,source,key,rev,route_rev,data['target']))
            if source=='site':
                state=await dialog_io.run(_site_action,connect,scope,token,session,key,rev,route_rev,inbound,data,reply)
            elif source=='instagram':
                state=await _instagram_action(scope,token,session,key,rev,route_rev,inbound,data,reply)
            elif not reply:
                state=await dialog_io.run(_tiktok_work_action,connect,scope,token,session,key,rev,route_rev,data)
            else:
                state=await _tiktok_reply(connect,request,scope,token,session,key,rev,route_rev,data)
            status=('sent' if state in {'saved','accepted'} else 'rejected' if state in {'rejected','not_sent'}
                    else 'unknown') if reply else ('ok' if state=='applied' else 'unknown')
            return web.json_response({'status':status,'request_id':data['request_id']},headers=RESPONSE)
        except TenantLinearError as exc:
            if not reply or exc.status<500:
                raise
            return web.json_response({'status':'unknown','request_id':data['request_id']},headers=RESPONSE)
        except (ValueError,TypeError,KeyError,UnicodeError,RecursionError):
            raise Denied(400) from None
        except (PostgresError, OSError, HTTPException, ClientError, TimeoutError):
            if reply:
                return web.json_response({'status':'unknown','request_id':data['request_id']},headers=RESPONSE)
            raise Denied(503) from None

    @gate
    async def work(request, scope):
        return await dispatch(request, scope, False)

    @gate
    async def reply(request, scope):
        return await dispatch(request, scope, True)

    app.router.add_post(PREFIX+'/sources/{source}/dialogs/{handle}/work',work)
    app.router.add_post(PREFIX+'/sources/{source}/dialogs/{handle}/reply',reply)
    @gate
    async def transfer_targets(request,scope):
        return await _transfer_targets_handler(request,scope,connect=connect)

    app.router.add_post(PREFIX+'/sources/{source}/dialogs/{handle}/transfer-targets',transfer_targets)

    from tenant_mobile_a01_source_reads import register_read
    register_read(app,gate=gate,connect=connect)
    from tenant_mobile_a01_source_ai import register_draft
    register_draft(app,gate=gate,connect=connect)
    from tenant_mobile_a01_source_ai import register_review_state
    register_review_state(app,gate=gate,connect=connect)


TRANSFER_TTL=10*60


def _transfer_selection(scope,token,source,key,rev,route_rev,receipt):
    if source not in {'site','instagram'}:
        raise Denied(404)
    data=_open(scope,token,source,'transfer-target',receipt)
    stamp=int(time.time())
    if (not isinstance(data,list) or len(data)!=6
            or data[:3]!=[_marker(scope,token,source,key),rev,route_rev]
            or type(data[3]) is not int or not 1<=data[3]<10**18
            or type(data[4]) is not bool or type(data[5]) is not int
            or not stamp-TRANSFER_TTL<=data[5]<=stamp):
        raise Denied(409)
    return {'chosen':data[3],'offline':data[4]}


def _site_targets(scope,token,session,key,rev,route_rev):
    from tenant_operator_widget_queue import authorized, transfer_candidates
    params=_widget_params(key)
    def guard(cur):
        _check(cur,scope,token,session)
        row,_,_=authorized(cur,session,params,update=True)
        if row['revision']!=route_rev:
            raise Denied(409)
    return transfer_candidates(session,{**params,'expected_revision':rev},native_guard=guard)


def _instagram_targets(connect,scope,token,session,key,rev,proof):
    from tenant_instagram_work import principal, require_route, route_key, _flags, controls, _targets
    with connect() as conn,conn.cursor() as cur:
        _check(cur,scope,token,session)
        _,_,current=principal(cur,session,'update')
        if route_key(current,key[1],proof.get('peer'),proof.get('generation'))[-1]!=key[2]:
            raise Denied(409)
        work=require_route(cur,current,key[1],proof['peer'],proof['generation'])
        flags=controls(current,work,proof,*_flags(cur,current)[:2])['work']
        if flags['revision']!=rev or 'transfer' not in flags['available_actions']:
            raise Denied(409)
        return {'targets':_targets(cur,current)}


async def _transfer_targets_handler(request,scope,*,connect):
    source=request.match_info['source']
    if not enabled() or source not in {'site','instagram'}:
        raise Denied(404)
    if (request.headers.get('Origin') not in (None,ORIGIN) or request.headers.get('Content-Encoding')
            or request.query or request.content_type!='application/json'):
        raise Denied(403)
    token=bearer(request)
    key=_open(scope,token,source,'dialog',request.match_info['handle'])
    if not isinstance(key,list) or len(key)!=3:
        raise Denied(404)
    try:
        data=json.loads(await body(request,4096),object_pairs_hook=_unique)
        if type(data)is not dict or set(data)!={'revision'} or not isinstance(data['revision'],str):
            raise Denied(400)
        rev,route_rev,_=_revision(scope,token,source,key,data['revision'])
        session,binding=await dialog_io.run(_context,connect,scope,token,source)
        if key[0]!=binding:
            raise Denied(409)
        if source=='site':
            page=await dialog_io.run(_site_targets,scope,token,session,key,rev,route_rev)
        else:
            from tenant_instagram_api import target
            from tenant_instagram_inbox import _fetch
            url,headers=target(session,'dialogs')
            proof=await _fetch(url,headers,{'known':key[1],'proof':'1'})
            if proof.get('provider')!='instagram' or proof.get('thread')!=key[1] or not proof.get('peer'):
                raise Denied(409)
            page=await dialog_io.run(_instagram_targets,connect,scope,token,session,key,rev,proof)
        if await dialog_io.run(_context,connect,scope,token,source)!=(session,binding):
            raise Denied(409)
        stamp=int(time.time())
        marker=_marker(scope,token,source,key)
        offline=page.get('allow_offline') is True
        targets=[]
        for target in page['targets']:
            member=int(target.get('employee_id',target.get('id')))
            if not 1<=member<10**18:
                continue
            sealed=_seal(scope,token,source,'transfer-target',[marker,rev,route_rev,member,offline,stamp])
            targets.append({'id':sealed,'name':str(target['name'])[:160]})
        return web.json_response({'targets':targets,'allow_offline':offline},headers=RESPONSE)
    except TenantLinearError:
        raise
    except (ValueError,TypeError,KeyError,UnicodeError,RecursionError):
        raise Denied(400) from None
    except (PostgresError,OSError,HTTPException,ClientError,TimeoutError):
        raise Denied(503) from None
