"""Direct drafts and internal CRM tools use one attested, assigned conversation."""
import asyncio

from tenant_ai_tool_source import make_route, message_identity
from tenant_external_dialog_route import attest, require_source
from tenant_instagram_source import source_for
from tenant_linear_policy import TenantLinearError
from tenant_platform import _connect
from worker_crm_capacity import WorkPool


draft_io = WorkPool('crm-instagram-copilot',2,4,65,9000)
# Match the gateway's opaque Instagram message ID bound (webhooks and replies).
MESSAGE_ID_LIMIT = 1024


def binding(cur,tenant,route):
    """Use the same agent assignment token and revision as other CRM dialogs."""
    if not route or not route.get('source_revision'):
        raise TenantLinearError('ai_tool_context_changed',409)
    cur.execute("""SELECT agent_id::text,agent_assignment_id::text,revision FROM saas_ai_conversation_state
        WHERE tenant_id=%s AND provider='instagram' AND channel_id=%s AND conversation_id=%s FOR SHARE""",
        (tenant,route['source_revision'],route['conversation_id']))
    return cur.fetchone() or {}


def _management(cur,profile):
    from tenant_operator_access import access
    from tenant_dialog_access import require_independent_ai
    tenant,actor,policy=access(cur,profile,'dialogs','update')
    if policy.profile.get('role')!='owner' and policy.has_scoped_access('ai_agents'):
        raise TenantLinearError('ai_shared_assignment_requires_unscoped_management',403)
    require_independent_ai(policy,management=True)
    return tenant,actor


def options(profile,history):
    from tenant_ai_agent_schedule import is_open
    from tenant_tiktok_ai_draft import agent_status,candidates
    source=source_for(profile['tenant_id'])
    dialog=history['dialog']
    route={**make_route('instagram',source,dialog['id']),'source_revision':history['work']['source_revision']}
    try:
        evidence,_=_snapshot(profile,route,{**history,'messages':[]})
        with _connect() as conn,conn.cursor() as cur:
            work=require_live(cur,str(profile['tenant_id']),route,{**evidence,'work_revision':history['work']['revision']})
            tenant,_,config,agents=candidates(cur,profile,source,provider='instagram',respect_schedule=False)
            current=work['assignment']
            choices=[a for a in agents if is_open(a.get('schedule') or {}) and
                     (not current or a['id']==current.get('agent_id'))]
            ai=(agent_status(cur,tenant,'instagram',config,choices[0]) if len(choices)==1 and choices[0].get('model')
                else {'available':False,'reason':'ai_agent_required'})
            if config.get('manual_text_only'):
                return ai
            try:
                _management(cur,profile)
            except TenantLinearError:
                return ai
            ai['assignment']={'agents':[{k:row[k] for k in ('id','name','mode')} for row in agents if row.get('model')],
                              'current_agent_id':current.get('agent_id'),'revision':current.get('revision',0)}
            return ai
    except TenantLinearError as error:
        return {'available':False,'reason':str(error) if str(error).startswith('ai_') else 'ai_permission_required'}


def _snapshot(profile,route,page):
    thread=route['conversation_id']
    dialog=page.get('dialog') or {}
    if dialog.get('provider')!='instagram' or dialog.get('id')!=thread:
        raise TenantLinearError('ai_tool_context_changed',409)
    external={'provider':'instagram','channel_id':route['channel_id'],'conversation_id':thread,'lead_id':0}
    proof=attest(external,{**dialog,'thread':thread})
    messages=[]
    rows=page.get('messages') or []
    for item in rows:
        direction=item.get('direction')
        if (item.get('thread')!=thread or direction not in ('incoming','outgoing','unknown')
                or direction=='incoming' and item.get('sender')!=proof['peer_id']):
            raise TenantLinearError('ai_tool_context_changed',409)
        # Gateway may retain history with an unidentified sender. Do not submit
        # it to the model or let an older unknown row invalidate an attested reply.
        if direction=='unknown':
            continue
        messages.append({'id':item['id'],'body':item.get('body') or '','direction':direction,
                         'message_type':item.get('kind') or 'attachment','_gateway_ts':item.get('ts')})
    # Never draft against an earlier inbound when the newest gateway row was unverified.
    latest=messages[-1] if messages and rows[-1].get('direction')!='unknown' else {}
    evidence={'actor':int(profile['telegram_id']),'proof':proof,'message':message_identity(latest,max_id_length=MESSAGE_ID_LIMIT),
              'last_incoming':dialog.get('last_incoming'),'incoming_at':dialog.get('incoming_at'),
              'incoming_first_seen_us':dialog.get('incoming_first_seen_us'),
              'incoming_body':latest.get('body') if latest.get('direction')=='incoming' and latest.get('message_type')=='text' else None}
    return evidence,messages


def require_live(cur,tenant,route,evidence):
    """Hold the ordinary CRM source/member/assignment locks through each local effect."""
    from tenant_instagram_work import controls,principal,require_route
    proof=(evidence or {}).get('proof') or {}
    if (not evidence or evidence.get('actor') is None or route.get('provider')!='instagram'
            or any(route.get(k)!=proof.get(k) for k in ('provider','channel_id','conversation_id'))):
        raise TenantLinearError('ai_tool_context_changed',409)
    _,actor,current=principal(cur,{'tenant_id':tenant,'telegram_id':evidence['actor']},'update')
    require_source(current,proof)
    work=require_route(cur,current,route['conversation_id'],proof['peer_id'],proof['generation'],update=True)
    if work.get('state')!='accepted' or work.get('operator_id')!=actor:
        raise TenantLinearError('ai_dialog_assignment_required',409)
    if 'work_revision' in evidence and evidence['work_revision']!=work['revision']:
        raise TenantLinearError('ai_tool_context_changed',409)
    selected=binding(cur,tenant,{**route,'source_revision':proof['source_revision']})
    if 'assignment_revision' in evidence and evidence['assignment_revision']!=selected.get('revision',0):
        raise TenantLinearError('ai_tool_context_changed',409)
    result=controls(current,work,{'peer':proof['peer_id'],'last_incoming':evidence['last_incoming'],
                                  'incoming_at':evidence['incoming_at']},True,True)
    if not result['can_reply']:
        raise TenantLinearError(result['send_block_reason'],409)
    return {**work,'assignment':selected}


def _bind(profile,route,evidence):
    with _connect() as conn, conn.cursor() as cur:
        work=require_live(cur,str(profile['tenant_id']),route,evidence)
        assignment=work['assignment'].get('revision',0)
        from tenant_instagram_work import last_close_us
        closed=last_close_us(cur,(str(profile['tenant_id']),route['channel_id'],route['conversation_id'],evidence['proof']['source_revision']))
        return {**evidence,'reply_close_us':closed,'work_revision':work['revision'],'state':'accepted',
                'assignment_revision':assignment,
                'revision':f"{evidence['proof']['source_revision']}:{work['revision']}:{assignment}"}


async def _read(profile,route,limit):
    from aiohttp import ClientError
    from tenant_instagram_api import target
    from tenant_instagram_inbox import _fetch
    require_source(profile,route)
    try:
        page=await _fetch(*target(profile,'dialogs'),{'thread':route['conversation_id'],'limit':str(limit)})
    except (OSError,ClientError,TimeoutError) as error:
        raise TenantLinearError('external_gateway_unavailable',503) from error
    return _snapshot(profile,route,page)


async def read_evidence(profile,route):
    evidence,_=await _read(profile,route,1)
    return await asyncio.to_thread(_bind,profile,route,evidence)


def _check_input(data,evidence):
    message=evidence.get('message') or {}
    if (evidence['proof']['source_revision']!=data['source_revision'] or evidence['work_revision']!=data['revision']
            or data['source_message_id']!=evidence['last_incoming']
            or message.get('id')!=data['source_message_id'] or message.get('direction')!='incoming'):
        raise TenantLinearError('ai_tool_context_changed',409)


def _assign(profile,route,data,evidence):
    from tenant_ai_agents_store import _audit
    from tenant_tiktok_ai_draft import candidates
    with _connect() as conn,conn.cursor() as cur:
        work=require_live(cur,profile['tenant_id'],route,evidence)
        tenant,actor=_management(cur,profile)
        current=work['assignment']
        if current.get('agent_assignment_id')==data['request']:
            if current.get('agent_id')!=data['agent_id']:
                raise TenantLinearError('request_id_conflict',409)
            return {'state':'applied','assignment_revision':current['revision']}
        if current.get('revision',0)!=data['assignment_revision']:
            raise TenantLinearError('ai_tool_context_changed',409)
        _,_,_,agents=candidates(cur,profile,route['channel_id'],provider='instagram',respect_schedule=False,assignment=True)
        if data['agent_id'] and not any(a['id']==data['agent_id'] and a.get('model') for a in agents):
            raise TenantLinearError('ai_agent_required',409)
        cur.execute("""INSERT INTO saas_ai_conversation_state AS s
             (tenant_id,provider,channel_id,conversation_id,agent_id,agent_assignment_id,state,reason)
             VALUES(%s,'instagram',%s,%s,%s,%s,'human','operator_agent_assigned')
             ON CONFLICT (tenant_id,provider,channel_id,conversation_id) DO UPDATE SET agent_id=excluded.agent_id,
             agent_assignment_id=excluded.agent_assignment_id,state='human',reason='operator_agent_assigned',
             revision=s.revision+1,updated_at=now() RETURNING revision""",
             (tenant,route['source_revision'],route['conversation_id'],data['agent_id'],data['request']))
        revision=cur.fetchone()['revision']
        _audit(cur,tenant,actor,'instagram_dialog_agent_assigned','instagram_dialog',route['conversation_id'],
               {'channel_id':route['channel_id'],'source_revision':route['source_revision'],
                'agent_id':data['agent_id'],'revision':revision})
        return {'state':'applied','assignment_revision':revision}


async def draft(profile,mode,data,*,native_guard=None):
    if native_guard is not None and (mode!='reply' or not callable(native_guard)):
        raise TenantLinearError('ai_permission_required',403)
    from tenant_tiktok_ai_draft import _context,generate_for_route
    tenant=str(profile['tenant_id'])
    source=source_for(tenant)
    route=make_route('instagram',source,data['thread'])
    evidence,messages=await _read(profile,route,16)
    evidence=await asyncio.to_thread(_bind,profile,route,evidence)
    route['source_revision']=evidence['proof']['source_revision']
    if mode=='assign':
        if (data['source_message_id']!=evidence['last_incoming'] or evidence['work_revision']!=data['revision']
                or route['source_revision']!=data['source_revision']):
            raise TenantLinearError('ai_tool_context_changed',409)
        return await asyncio.to_thread(_assign,profile,route,data,evidence)
    _check_input(data,evidence)
    if evidence.get('reply_close_us') is not None:
        cutoff=evidence['reply_close_us']
        from tenant_instagram_work import after_close
        def is_current(m):
            if m['id']==evidence['last_incoming']:
                return after_close(evidence['incoming_at'],cutoff,first_seen=evidence['incoming_first_seen_us'])
            return after_close(m.get('_gateway_ts'),cutoff)
        messages=[m for m in messages if is_current(m)]
    if not messages or messages[-1]['id']!=evidence['last_incoming'] or messages[-1]['message_type']!='text' or not evidence['incoming_body']:
        raise TenantLinearError('ai_no_text_history',409)

    def context(cur):
        if native_guard is not None:
            native_guard(cur)
        require_live(cur,tenant,route,evidence)
        value=_context(cur,profile,source,provider='instagram',route=route)
        if native_guard is not None:
            from tenant_ai_crm_tool_runtime import plans_enabled
            if plans_enabled(cur,tenant,value[3]['id']):
                raise TenantLinearError('ai_native_tools_require_browser',409)
            value=(*value[:2],{**value[2],'manual_text_only':True},value[3])
        return value

    def recheck():
        # After the model returns, look up the actual latest gateway message again.
        current=asyncio.run(read_evidence(profile,route))
        _check_input(data,current)
        if current['message']!=evidence['message'] or current['revision']!=evidence['revision']:
            raise TenantLinearError('ai_tool_context_changed',409)

    tools={'tool_route':route,'tool_evidence':evidence} if native_guard is None else {}
    result=await draft_io.run(generate_for_route,profile,'instagram',source,data['thread'],data['request'],
                              messages,context,review=mode=='review',recheck=recheck,**tools)
    return {**result,'source_message_id':data['source_message_id']}
