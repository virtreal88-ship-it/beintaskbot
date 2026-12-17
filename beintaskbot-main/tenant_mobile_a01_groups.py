"""A01 read-only physical WhatsApp groups, with PWA scope and dedupe."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
import re
from uuid import UUID

from aiohttp import web

from tenant_linear_policy import TenantLinearError
from tenant_mobile_a01_login import Denied, HEADERS, PREFIX, bearer, lead_id, lock_session
from tenant_operator_access import access, assert_route
from tenant_whatsapp_native_projection import GROUP, PROVIDER_ID
from worker_crm_capacity import dialog_io

PAGE = 20
SOURCE = 'a01-wa-group-v1'
PHONE = re.compile(r'\+?\d(?:[\d ().-]{5,})\d')


def enabled():
    return os.environ.get('BEINONE_A01_GROUP_READ_ENABLED') == 'true'


def _label(value):
    name = ' '.join(str(value or '').split())[:140]
    if not name or '://' in name or '@' in name or PHONE.search(name):
        return ''
    return name


def _route(cur, tenant, policy, channel, address, lead):
    from tenant_connect_dialog_equivalence import canonical
    from tenant_connect_identity import conflicted
    from tenant_dialog_group_work import native_route
    row = assert_route(cur,tenant,policy,'connect',address,channel,lead)
    if ((str(row['connect_channel_id']),row['conversation_id'],int(row['lead_id'])) != (channel,address,lead)
            or canonical(cur,tenant,channel,address) != address or conflicted(cur,tenant,channel,address)):
        raise Denied(404)
    connection = native_route(cur,tenant,channel,address,lead)
    return row,connection


def _proof(cur, profile, lead, *, known=None):
    from tenant_dialog_group_work import check_binding, ready
    from tenant_operator_access import _resolve_connect_route
    from tenant_member_access import hidden_module_pages
    if not enabled():
        raise Denied(404)
    tenant, actor, policy = access(cur, profile, 'dialogs', 'view')
    if 'dialogs' in hidden_module_pages(policy) or not ready(cur):
        raise Denied(404)
    row = _resolve_connect_route(cur,tenant,lead_id=lead) if known is None else known
    channel, address = str(row['connect_channel_id']), row['conversation_id']
    if not GROUP.fullmatch(address):
        raise Denied(404)
    row, connection = _route(cur,tenant,policy,channel,address,lead)
    # Same locked group/episode/source ownership as the historical physical
    # reader. No role, including owner, bypasses its exact route evidence.
    cur.execute("""SELECT p.account_jid,p.generation,p.gateway_id::text AS gateway_id,e.id::text AS episode
      FROM saas_dialog_workflows w JOIN saas_dialog_episodes e
        ON e.tenant_id=w.tenant_id AND e.id=w.id AND e.conversation_id=w.conversation_id
      JOIN saas_dialog_group_participants p ON p.tenant_id=w.tenant_id AND p.episode_id=w.id
        AND p.conversation_id=w.conversation_id AND p.channel_id=w.channel_id
      WHERE w.tenant_id=%s::uuid AND w.channel_id=%s::uuid AND w.conversation_id=%s
        AND w.state='accepted' AND e.closed_at IS NULL AND e.group_leader_channel_id IS NOT NULL
        AND p.actor_id=%s AND p.left_at IS NULL FOR SHARE OF w,e,p""", (tenant,channel,address,actor))
    participant = cur.fetchone()
    if not participant:
        raise Denied(404)
    check_binding(participant,connection)
    return tenant,actor,policy,row,connection,participant['episode']


def _fingerprint(lines):
    return hashlib.sha256(json.dumps(
        [[channel,lead,route['native']['gateway_id'],route['native']['scope']['generation'],
          route['native']['scope']['account']] for channel,lead,route in lines],
        separators=(',',':')).encode()).hexdigest()


def _lines(cur, tenant, policy, connection, lead):
    from tenant_dialog_access import allowed_channels
    channel, address = connection['channel_id'], connection['conversation_id']
    channels = allowed_channels(cur,tenant,policy,conversation=address)
    if not channels or channel not in channels or len(channels)>32:
        raise Denied(404)
    cur.execute("""SELECT c.connect_channel_id::text AS channel,c.lead_id,ch.name
      FROM saas_connect_conversations c JOIN saas_connect_channels ch
        ON ch.tenant_id=c.tenant_id AND ch.connect_channel_id=c.connect_channel_id
      WHERE c.tenant_id=%s::uuid AND c.conversation_id=%s AND c.connect_channel_id=ANY(%s::uuid[])
      ORDER BY c.connect_channel_id,c.lead_id FOR SHARE OF c,ch""", (tenant,address,channels))
    candidates = cur.fetchall()
    lines = []
    names = {}
    for other in candidates:
        src, item = other['channel'], int(other['lead_id'])
        if (src,item)==(channel,lead):
            route = connection
        else:
            try:
                _,route = _route(cur,tenant,policy,src,address,item)
            except (TenantLinearError,Denied) as exc:
                if exc.status not in (403,404,409):
                    raise
                continue
        names[src] = _label(other['name']) or 'WhatsApp'
        lines.append((src,item,route))
    if not any((c,l)==(channel,lead) for c,l,_ in lines):
        raise Denied(404)
    return lines,names


def _codec(scope, token, lead, episode):
    from tenant_mobile_a01_sources import _seal,_open
    # Client knows bearer value; HMAC it with the server key before using it
    # as material so the client cannot manufacture any physical route proof.
    secret = scope.digest('wa-group-seal',token)
    aad = [SOURCE,str(lead),episode]
    return (lambda kind,payload:_seal(scope,secret,aad,kind,payload),
            lambda kind,handle:_open(scope,secret,aad,kind,handle))


def _line_key(scope, token, lead, channel):
    return scope.digest('wa-group-line',str(lead)+':'+channel+':'+token)


def _uuid(value):
    try:
        return str(UUID(str(value)))
    except (ValueError,TypeError,AttributeError):
        raise Denied(404) from None


def _group_view(row):
    return {'id':str(row['lead_id']),'title':_label(row.get('customer_name') or row.get('contact_name')) or 'WhatsApp',
            'source':'WhatsApp','unread':max(0,int(row.get('unread_count') or 0)),'is_group':True}


def list_group(cur, profile, row):
    try:
        _proof(cur,profile,int(row['lead_id']),known={**row,'connect_channel_id':row['channel_id']})
    except (TenantLinearError,Denied) as exc:
        if exc.status not in (403,404,409):
            raise
        return None
    return _group_view(row)


def _public_message(row, label, line):
    raw = row.get('raw') or {}
    deleted = isinstance(raw,dict) and raw.get('message_deleted') is True
    stamp = row.get('happened_at') or row['created_at']
    result = {'id':str(row['id']),'direction':row['direction'],
              'kind':'deleted' if deleted else row.get('message_type') or 'text',
              'text':'' if deleted else str(row.get('body') or '')[:4000],
              'at':stamp.isoformat(),'source':{'label':label,'key':line}}
    author = _label(row.get('author_name'))
    if author and not deleted:
        result['author_label'] = author
    if not deleted and isinstance(raw,dict) and row['direction']=='outgoing':
        state = raw.get('status')
        if isinstance(state,str) and state in {'sent','delivered','read','pending','retrying','unknown','failed'}:
            result['delivery'] = state
    if not deleted:
        from tenant_mobile_a01_media import _render
        safe = _render({**row,'id':str(row['id']),'at':stamp})
        if safe.get('media_available'):
            result.update(media_available=True,media=safe['media'],kind=safe['kind'])
    return result


def _origin(cur, tenant, channel, lead, address, reply):
    params = (tenant,lead,'connect:'+channel,address)
    sql = """tenant_id=%s::uuid AND kommo_lead_id=%s AND channel=%s
             AND direction IN ('incoming','outgoing') AND m.raw->'message_deleted' IS DISTINCT FROM 'true'::jsonb
             AND (NULLIF(m.raw->>'conversationId','') IS NULL OR m.raw->>'conversationId'=%s)"""
    cur.execute("""SELECT m.*,COALESCE(happened_at,created_at) AS stamp
      FROM saas_crm_messages m WHERE """ + sql + " AND id=%s::uuid",( *params,reply))
    cited = cur.fetchone()
    raw = (cited or {}).get('raw') or {}
    provider = raw.get('quotedExternalMessageId') if isinstance(raw,dict) else None
    if not isinstance(provider,str) or not PROVIDER_ID.fullmatch(provider):
        return None
    cur.execute("""SELECT m.*,COALESCE(happened_at,created_at) AS stamp FROM saas_crm_messages m
      WHERE """ + sql + """ AND m.raw->>'externalMessageId'=%s
        AND (COALESCE(happened_at,created_at),id)<(%s,%s::uuid) LIMIT 2""",(*params,provider,cited['stamp'],reply))
    rows=cur.fetchall()
    return rows[0] if len(rows)==1 else None


def history(connect,scope,token,lead,before=None,*,combined=False,quote=None,line=None):
    from tenant_connect_group_history import page
    with connect() as conn,conn.cursor() as cur:
        cur.execute("SET LOCAL lock_timeout='1500ms'")
        cur.execute("SET LOCAL statement_timeout='5s'")
        profile = lock_session(cur,scope,token)
        tenant,actor,policy,row,connection,episode = _proof(cur,profile,lead)
        channel,address = connection['channel_id'],connection['conversation_id']
        lines,names = _lines(cur,tenant,policy,connection,lead)
        stamp = _fingerprint(lines)
        seal,open_ = _codec(scope,token,lead,episode)
        line_map={src:item for src,item,_ in lines}
        selected = list(line_map) if combined else [channel]
        cursor_scope = 'combined-page' if combined else 'physical-page'
        if line:
            expected,selected_channel = open_('read-line',line)
            if expected!=stamp or selected_channel not in line_map:
                raise Denied(409)
            selected=[selected_channel]
            cursor_scope += ':'+selected_channel
        snapshot = datetime.now(timezone.utc)
        before_id=None
        if before:
            old,iso,before_id = open_(cursor_scope,before)
            snapshot = datetime.fromisoformat(iso)
            if old != stamp or not timedelta(0)<=datetime.now(timezone.utc)-snapshot<=timedelta(minutes=15):
                raise Denied(409)
            before_id = _uuid(before_id)
        anchor=None
        if quote:
            if combined:
                old,src,quote = open_('combined-quote',quote)
                if old!=stamp or src not in line_map:
                    raise Denied(409)
                selected=[src]
            original=_origin(cur,tenant,selected[0],line_map[selected[0]],address,_uuid(quote))
            if not original:
                raise Denied(404)
            anchor=str(original['id'])
            snapshot=original['stamp']
        rows=page(cur,tenant,address,before=before_id,through=snapshot,channel_ids=selected,
                  transcript_only=True,limit=PAGE+1)
        if anchor:
            index=next((i for i,r in enumerate(rows) if str(r['id'])==anchor),None)
            if index is None:
                raise Denied(404)
            rows=rows[index:]
        messages=[]
        for msg in reversed(rows[:PAGE]):
            src=msg['source_channel_id']
            if src not in selected or line_map.get(src)!=msg['source_lead_id']:
                raise Denied(409)
            item=_public_message(msg,names[src],_line_key(scope,token,lead,src))
            original=_origin(cur,tenant,src,line_map[src],address,str(msg['id'])) if isinstance(msg['raw'],dict) and msg['raw'].get('quotedExternalMessageId') else None
            if original:
                item['quoted']={key:value for key,value in _public_message(original,names[src],item['source']['key']).items()
                                if key in ('id','text','kind')}
                if combined:
                    item['quoted']['group_ref']=seal('combined-quote',[stamp,src,item['id']])
            messages.append(item)
        result={'dialog':_group_view(row),'draft_only':True,'work':{'can_reply':False,'can_ai_draft':False},
                'group_view':combined,'group_history_available':len(lines)>1,
                'group_roster_available':True,'messages':messages,
                'lines':[{'key':_line_key(scope,token,lead,src),'label':names[src],
                          'handle':seal('read-line',[stamp,src]),'selected':len(selected)==1 and src==selected[0]}
                         for src,_,_ in lines],
                'next_before':seal(cursor_scope,[stamp,snapshot.isoformat(),str(rows[PAGE-1]['id'])]) if len(rows)>PAGE and not anchor else None}
        if anchor:
            result['anchor_message_id']=anchor
        elif not before and rows and not line:
            from tenant_dialog_operator_timeline import page as timeline
            # Exact PWA audit scope only. Keep notes, attachments and customer
            # intake events out until their additional policies are proved.
            audit=timeline(conn,cur,tenant,channel,address,messages=rows,before=None,history_leads=[lead],
                           history_channel='connect:'+channel,group_channels=[channel],group_actor=actor,group_acceptance=episode)
            result['operator_events']=[{**entry,'employee_name':_label(entry['employee_name'])}
                                       for entry in audit.get('operator_events',()) if datetime.fromisoformat(entry['at'])<=snapshot
                                       and (len(rows)<=PAGE or datetime.fromisoformat(entry['at']) >=
                                            (rows[PAGE-1].get('happened_at') or rows[PAGE-1]['created_at']))]
        return result


def is_group(connect,scope,token,lead):
    if not enabled():
        return False
    from tenant_operator_access import _resolve_connect_route
    with connect() as conn,conn.cursor() as cur:
        profile=lock_session(cur,scope,token)
        row=_resolve_connect_route(cur,profile['tenant_id'],lead_id=lead)
        return GROUP.fullmatch(row['conversation_id']) is not None


def physical_if_group(connect,scope,token,lead,before=None,*,quote=None):
    if not is_group(connect,scope,token,lead):
        return None
    return history(connect,scope,token,lead,before,quote=quote)


def _group_media(connect,scope,token,lead,ident,*,combined):
    from tenant_mobile_a01_media import _one,_render
    with connect() as conn,conn.cursor() as cur:
        profile=lock_session(cur,scope,token)
        tenant,_,policy,_row,connection,_episode=_proof(cur,profile,lead)
        address=connection['conversation_id']
        lines,_names=_lines(cur,tenant,policy,connection,lead)
        if not combined:
            lines=[line for line in lines if line[0]==connection['channel_id']]
        for src,item,route in lines:
            row=_one(cur,profile,('connect',src,address,item),ident)
            if not row:
                continue
            value=_render(row)
            if not value.get('media_available'):
                raise Denied(404)
            row['message_type']=value['media']['kind']
            return profile,item,ident,{'channel_id':src,'conversation_id':address},{
                'provider':'connect','row':row,'route':route,'message_id':_uuid(row['external_id'].removeprefix('connect:'))}
    raise Denied(404)


async def attachment(request,scope,connect,lead,ident,*,combined):
    import logging
    from tenant_chat_attachment_api import handler
    token = bearer(request)

    async def authority(_request):
        try:
            return await dialog_io.run(lambda:_group_media(connect,scope,token,lead,ident,combined=combined))
        except Denied as exc:
            raise TenantLinearError('Attachment unavailable',exc.status) from None

    if request.method=='HEAD':
        await authority(request)
        return web.Response(status=204,headers=HEADERS)
    return await handler(None,None,logging.getLogger(__name__),native_authority=authority)(request)


def _roster_scope(connect,scope,token,lead):
    with connect() as conn,conn.cursor() as cur:
        profile=lock_session(cur,scope,token)
        tenant,actor,_policy,_row,route,episode=_proof(cur,profile,lead)
        return tenant,actor,route,episode


def _roster_names(connect,scope,token,lead,expected,phones,q):
    with connect() as conn,conn.cursor() as cur:
        profile=lock_session(cur,scope,token)
        tenant,actor,_policy,_row,route,episode=_proof(cur,profile,lead)
        if (tenant,actor,route,episode)!=expected:
            raise Denied(409)
        cur.execute("""SELECT display_name FROM saas_connect_participant_display_names WHERE tenant_id=%s::uuid
          AND connect_channel_id=%s::uuid AND conversation_id=%s AND participant_jid=ANY(%s::text[])""",
                    (tenant,route['channel_id'],route['conversation_id'],[phone[1:]+'@s.whatsapp.net' for phone in phones]))
        all_names=sorted({name for row in cur.fetchall() if (name:=_label(row['display_name']))},key=str.casefold)
    return {'names':[name for name in all_names if q.casefold() in name.casefold()][:100],
            'named':len(all_names)}


def register_groups(app,*,gate,connect):
    @gate
    async def combined(request,scope):
        if not enabled():
            raise Denied(404)
        if len(request.query)!=len(set(request.query)) or set(request.query)-{'before','line'}:
            raise Denied(400)
        lead=lead_id(request.match_info['lead'])
        value=await dialog_io.run(lambda:history(connect,scope,bearer(request),lead,request.query.get('before'),combined=True,line=request.query.get('line')))
        return web.json_response(value,headers=HEADERS)

    @gate
    async def quoted(request,scope):
        if not enabled() or request.query:
            raise Denied(404)
        lead=lead_id(request.match_info['lead'])
        value=await dialog_io.run(lambda:history(connect,scope,bearer(request),lead,combined=True,quote=request.match_info['quote']))
        return web.json_response(value,headers=HEADERS)

    @gate
    async def roster(request,scope):
        if not enabled():
            raise Denied(404)
        q=request.query.get('q','')
        if (request.query and list(request.query)!=['q']) or len(q)>80:
            raise Denied(400)
        from tenant_group_participants import fetch_cached
        token,lead=bearer(request),lead_id(request.match_info['lead'])
        prior=await dialog_io.run(_roster_scope,connect,scope,token,lead)
        report=await fetch_cached(prior[2])
        safe=await dialog_io.run(_roster_names,connect,scope,token,lead,prior,report.get('phones',()),q)
        return web.json_response({**safe,**{key:report[key] for key in ('status','observed_at','total','unresolved')
                                             if key in report}},headers=HEADERS)

    @gate
    async def group_media(request,scope):
        if not enabled() or request.query:
            raise Denied(404)
        return await attachment(request,scope,connect,lead_id(request.match_info['lead']),
                                _uuid(request.match_info['message']),combined=True)

    app.router.add_get(PREFIX+'/dialogs/{lead}/group-history/media/{message}',group_media)
    app.router.add_get(PREFIX+'/dialogs/{lead}/group-history',combined,allow_head=False)
    app.router.add_get(PREFIX+'/dialogs/{lead}/group-history/quoted/{quote}',quoted,allow_head=False)
    app.router.add_get(PREFIX+'/dialogs/{lead}/group-roster',roster,allow_head=False)


def eligible_filtered_groups(cur,tenant,actor,rows):
    """Cheap pre-page exclusion; exact binding and ACL still gate output."""
    from tenant_dialog_group_work import ready
    candidates=[r for r in rows if r.get('provider')=='connect'
                and GROUP.fullmatch(str(r.get('conversation_id') or ''))]
    if not candidates or not enabled() or not ready(cur):
        return set()
    cur.execute("""SELECT w.channel_id::text AS channel,w.conversation_id
      FROM saas_dialog_workflows w JOIN saas_dialog_episodes e
        ON e.tenant_id=w.tenant_id AND e.id=w.id AND e.conversation_id=w.conversation_id
      JOIN saas_dialog_group_participants p ON p.tenant_id=w.tenant_id AND p.episode_id=w.id
        AND p.conversation_id=w.conversation_id AND p.channel_id=w.channel_id
      WHERE w.tenant_id=%s::uuid AND p.actor_id=%s AND p.left_at IS NULL
        AND w.state='accepted' AND e.closed_at IS NULL AND e.group_leader_channel_id IS NOT NULL""",
        (tenant,actor))
    exact={(row['channel'],row['conversation_id']) for row in cur.fetchall()}
    return {id(row) for row in candidates
            if (str(row['channel_id']),row['conversation_id']) in exact}
