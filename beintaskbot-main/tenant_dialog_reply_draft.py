"""Editable, staffing-authorized draft suggestions for CRM dialog routes."""
import json
from uuid import UUID

from tenant_linear_policy import TenantLinearError


def _route_context(cur, profile, route, *, kommo_deal=None, respect_schedule=True, local_crm=False):
    from tenant_ai_agent_schedule import is_open
    from tenant_ai_source_scope import matching_scope
    from tenant_dialog_access import require_independent_ai
    from tenant_operator_access import access, assert_route

    provider, channel, conversation, lead = route
    tenant, actor, policy = access(cur, profile, 'dialogs', 'update')
    require_independent_ai(policy)
    if not policy.can_use_chat_ai():
        raise TenantLinearError('ai_permission_required',403)
    state = {}
    if provider=='operator_widget':
        request={'provider':provider,'channel_id':channel,'conversation_id':conversation,'lead_id':lead}
        if local_crm:
            from tenant_ai_tool_source import widget_authority
            row, _, _ = widget_authority(cur,profile,request)
        else:
            from tenant_operator_widget_queue import authorized
            row, _, _ = authorized(cur,profile,request,update=True)
        if row['state']!='accepted' or row['operator_id']!=actor:
            raise TenantLinearError('ai_dialog_assignment_required', 409)
        pipeline = stage = ''
    else:
        row = assert_route(cur, tenant, policy, provider, conversation, channel, lead, action='update')
        deal = (kommo_deal if kommo_deal is not None else row) if provider=='kommo' else {}
        pipeline = str(deal.get('pipeline_id') or '')
        stage = str(deal.get('status_id') or '')
        if provider=='kommo' and kommo_deal is None:
            cur.execute("""SELECT 1 FROM saas_ai_agent_jobs WHERE tenant_id=%s::uuid
              AND provider='kommo' AND lead_id=%s AND channel_id=%s AND conversation_id=%s LIMIT 1""",
              (tenant,lead,channel,conversation))
            if not cur.fetchone():
                raise TenantLinearError('ai_permission_required',403)
        elif provider=='connect':
            from tenant_ai_group_coordination import group_jid
            if group_jid(conversation):
                from tenant_dialog_ai_context import require_assignment
                state = require_assignment(cur, tenant, channel, conversation)
            from tenant_connect_identity import conflicted
            if conflicted(cur,tenant,channel,conversation):
                raise TenantLinearError('ai_permission_required',403)
        if not state:
            cur.execute("""SELECT agent_id::text,state,reason FROM saas_ai_conversation_state
              WHERE tenant_id=%s::uuid AND provider=%s AND channel_id=%s AND conversation_id=%s""",
              (tenant,provider,channel if provider=='connect' else '',conversation))
            state=cur.fetchone() or {}
    cur.execute("""SELECT s.enabled,s.emergency_stop,s.company_instructions,i.secrets,i.metadata,i.updated_at
        FROM saas_ai_agent_settings s LEFT JOIN saas_tenant_integrations i
          ON i.tenant_id=s.tenant_id AND i.provider='chat_ai'
        WHERE s.tenant_id=%s::uuid FOR SHARE OF s""", (tenant,))
    config=cur.fetchone() or {}
    if (config.get('enabled') is not True or config.get('emergency_stop')
            or (config.get('metadata') or {}).get('copilot_enabled') is False):
        raise TenantLinearError('ai_company_not_ready',409)
    cur.execute("""SELECT id::text,version,model,name,instructions,schedule,language,mode,scopes
        FROM saas_ai_agents WHERE tenant_id=%s::uuid AND enabled AND archived_at IS NULL AND role='primary'
          AND (%s::uuid IS NULL OR id=%s::uuid) AND
          (scopes @> %s::jsonb OR scopes @> '[{"provider":"all_channels"}]'::jsonb)
        ORDER BY id FOR SHARE""", (tenant,state.get('agent_id'),state.get('agent_id'), json.dumps([{'provider':provider}])))
    agents=[]
    for agent in cur.fetchall():
        match=matching_scope(agent['scopes'],provider,channel,pipeline=pipeline,stage=stage,
                             group=provider=='connect' and conversation.endswith('@g.us'))
        if match and (not respect_schedule or is_open(agent.get('schedule') or {})):
            instructions=match.get('instructions') or ''
            if provider=='connect':
                from tenant_ai_agent_run_store import _native_stage_instructions
                instructions='\n'.join(filter(None,(instructions,_native_stage_instructions(cur,tenant,
                    {'provider':provider,'channel_id':channel,'conversation_id':conversation},agent['scopes']))))
            agents.append({**agent,'instructions':'\n\n'.join(filter(None,(
                config.get('company_instructions'),agent.get('instructions'),instructions)))})
    if len(agents)!=1 or not agents[0].get('model'):
        raise TenantLinearError('ai_agent_required',409)
    return tenant,actor,config,agents[0]


def _command(command, *, require_route=True):
    if not isinstance(command,dict) or set(command)-{'action','provider','channel_id','conversation_id','lead_id','request_id','review'}:
        raise TenantLinearError('invalid_request',400)
    provider=command.get('provider')
    channel=command.get('channel_id')
    conversation=command.get('conversation_id')
    lead=command.get('lead_id')
    review=command.get('review',False)
    if (provider not in {'connect','kommo','operator_widget'} or type(lead) is not int or lead<=0
            or type(review) is not bool or not isinstance(channel,str) or len(channel)>120
            or not isinstance(conversation,str) or len(conversation)>180
            or (require_route and not (channel and conversation))):
        raise TenantLinearError('invalid_request',400)
    if not review:
        try:
            UUID(command.get('request_id'))
        except (ValueError,TypeError,AttributeError):
            raise TenantLinearError('invalid_request',400) from None
    return provider,channel,conversation,lead,review


_REVIEW_PASSIVE_REASONS=frozenset({'automatic_assignment_pending','operator_agent_assigned'})
_REVIEW_RESUMABLE_REASONS=frozenset({'operator_manual_control','manager_pause','manager_replied',
          'human_handoff','operator_handoff','trigger_reply_sent_then_handoff','customer_requested_manager',
          'connect_human_takeover','verified_employee_reply'})


def review_blocked(state,reason):
    if state=='paused':
        # These reasons prevent sending automatically, not an editable draft
        # in a dialog whose exact operator acceptance has already been proven.
        return reason not in _REVIEW_PASSIVE_REASONS
    return state=='human' and reason not in _REVIEW_PASSIVE_REASONS|{'operator_accepted','manual_mode'}


def review_resume_allowed(state,reason):
    return review_blocked(state,reason) and reason in _REVIEW_RESUMABLE_REASONS


def _review_acceptance(cur, tenant, actor, route):
    provider,channel,conversation,lead=route
    if provider=='operator_widget':
        from tenant_operator_widget_queue import authorized
        work,_,_=authorized(cur,{'tenant_id':tenant,'telegram_id':actor},
            {'provider':provider,'channel_id':channel,'conversation_id':conversation,'lead_id':lead},
            update=True,lock=True)
        if work['state']=='accepted' and work['operator_id']==actor:
            return (work['revision'],work['version'])
    elif provider=='connect':
        from tenant_ai_dialog_scope import lock_dialog
        from tenant_dialog_lifecycle import enabled,_row
        if enabled(cur,tenant):
            lock_dialog(cur,tenant,provider,channel,conversation)
            work=_row(cur,tenant,channel,conversation)
            if work and work['state']=='accepted' and work['operator_id']==actor:
                cur.execute("""SELECT state,reason FROM saas_ai_conversation_state WHERE tenant_id=%s::uuid
                    AND provider='connect' AND channel_id=%s AND conversation_id=%s FOR SHARE""",
                    (tenant,channel,conversation))
                state=cur.fetchone() or {}
                if review_blocked(state.get('state'),state.get('reason')):
                    raise TenantLinearError('ai_review_dialog_unavailable',409)
                return (str(work['id']),work['revision'])
    raise TenantLinearError('ai_dialog_assignment_required',409)


def draft(profile, command, *, native_guard=None, native_messages=None):
    from tenant_operator_dialogs import history
    from tenant_tiktok_ai_draft import generate_for_route
    provider,channel,conversation,lead,review=_command(command)
    route=(provider,channel,conversation,lead)
    if native_guard is not None or native_messages is not None:
        if provider not in {'connect','operator_widget'} or review or not callable(native_guard) or not isinstance(native_messages,list):
            raise TenantLinearError('ai_permission_required',403)
    accepted=None
    episode_identity=None
    messages=native_messages
    ordinary_boundary=None

    def connect_evidence(cur, tenant, actor):
        from tenant_ai_reply_episode import review_connect_messages
        from tenant_dialog_lifecycle import _transition_source
        if not _transition_source(cur,tenant,channel,check_send=True)[1]:
            raise TenantLinearError('ai_permission_required',403)
        return review_connect_messages(cur,tenant,channel,conversation,lead,actor,accepted[0])
    def check_acceptance(cur):
        from tenant_operator_access import access
        tenant,actor,_=access(cur,profile,'dialogs','update')
        return _review_acceptance(cur,tenant,actor,route)
    def close_boundary(cur, tenant, actor):
        from tenant_ai_reply_episode import display_route_close
        return display_route_close(cur,tenant,actor,provider,channel,conversation,lead)

    def current(cur):
        if review and check_acceptance(cur)!=accepted:
            raise TenantLinearError('ai_tool_context_changed',409)
        value=_route_context(cur,profile,route,respect_schedule=review)
        if native_guard is not None:
            from tenant_ai_crm_tool_runtime import plans_enabled
            native_guard(cur,*value[:2])
            if plans_enabled(cur,value[0],value[3]['id']):
                raise TenantLinearError('ai_native_tools_require_browser',409)
            value=(*value[:2],{**value[2],'manual_text_only':True},value[3])
        if review and value[3]['mode']!='review':
            raise TenantLinearError('ai_review_dialog_unavailable',409)
        if episode_identity is not None:
            _, identity = connect_evidence(cur,*value[:2])
            if identity != episode_identity:
                raise TenantLinearError('ai_tool_context_changed',409)
            return (*value[:2],{**value[2],'draft_context_identity':episode_identity},value[3])
        if ordinary_boundary is not None:
            if close_boundary(cur,*value[:2])!=ordinary_boundary[0]:
                raise TenantLinearError('ai_tool_context_changed',409)
            return (*value[:2],{**value[2],'draft_context_identity':ordinary_boundary[1]},value[3])
        return value
    if review:
        from tenant_platform import _connect
        try:
            with _connect() as conn, conn.cursor() as cur:
                accepted=check_acceptance(cur)
                tenant,actor,_,agent=_route_context(cur,profile,route)
                if agent['mode']!='review':
                    return {'available':False}
                if provider=='connect':
                    messages,episode_identity=connect_evidence(cur,tenant,actor)
        except TenantLinearError as error:
            if error.status in {403,404,409}:
                return {'available':False}
            raise
    if native_guard is not None:
        from tenant_platform import _connect
        with _connect() as conn, conn.cursor() as cur:
            current(cur)
    load_history = messages is None
    if load_history:
        page=history(profile,provider,lead,channel,conversation,message_limit=16)
        dialog=page.get('dialog') or {}
        if not dialog.get('can_send') or (str(dialog.get('channel_id')),str(dialog.get('conversation_id')),int(dialog.get('lead_id') or 0))!=(channel,conversation,lead):
            raise TenantLinearError('ai_permission_required',403)
        messages=page['messages']
    if (load_history or native_guard is not None) and provider in ('connect','operator_widget'):
        from datetime import datetime
        from tenant_platform import _connect
        with _connect() as conn, conn.cursor() as cur:
            auth=current(cur) if native_guard is not None else _route_context(cur,profile,route,respect_schedule=review)
            closed=close_boundary(cur,*auth[:2])
        ordinary_boundary=(closed,closed.isoformat() if closed else 'first-dialog')
        if closed:
            def after_close(message):
                try: return datetime.fromisoformat(message['happened_at'])>closed
                except (KeyError,TypeError,ValueError): return False
            messages=[message for message in messages if after_close(message)]
    def recheck_episode():
        with _connect() as conn, conn.cursor() as cur:
            current(cur)

    return generate_for_route(profile,provider,channel,conversation,command.get('request_id'),messages,
                              current,review=review,
                              **({'recheck':recheck_episode} if episode_identity is not None or ordinary_boundary is not None else {}),
                              tool_route={'kind':'dialog','provider':provider,'channel_id':channel,
                                          'conversation_id':conversation,'lead_id':lead} if native_guard is None and provider in ('connect','operator_widget') else None)


def _require_kommo_deal(profile, channel, conversation, lead):
    from tenant_dialog_access import require_independent_ai
    from tenant_operator_access import access, assert_route
    from tenant_platform import _connect
    with _connect() as conn, conn.cursor() as cur:
        tenant, _, policy=access(cur,profile,'dialogs','update')
        require_independent_ai(policy)
        deal=assert_route(cur,tenant,policy,'kommo',conversation,channel,lead,action='update')
        if not policy.can_use_chat_ai() or not policy.can_read_kommo_chat(deal):
            raise TenantLinearError('ai_permission_required',403)
        # The dedicated Connect route always takes precedence.
        cur.execute("SELECT 1 FROM saas_connect_conversations WHERE tenant_id=%s::uuid AND lead_id=%s",
                    (tenant,lead))
        if cur.fetchone():
            raise TenantLinearError('ai_permission_required',403)
        return tenant


async def kommo_draft(profile, command, request):
    """Resolve an exact authenticated Talk, including previously untracked deals."""
    import asyncio
    from tenant_ai_agent_worker import _history_row
    from tenant_chat_reader import read_talks, rows
    from tenant_tiktok_ai_draft import generate_for_route

    provider,channel,conversation,lead,review=_command(command,require_route=False)
    if provider!='kommo':
        raise TenantLinearError('invalid_request',400)
    if review:
        # Kommo's Talk access is not proof of an employee accepting the CRM dialog.
        return {'available':False}
    tenant=await asyncio.to_thread(_require_kommo_deal,profile,channel,conversation,lead)
    if not tenant:
        return {'available':False}
    async with asyncio.timeout(12):
        talks=await read_talks(tenant,lead,request)
        matches=[talk for talk in talks if (not conversation or str(talk['chat_id'])==conversation)
                 and (not channel or str(talk.get('origin') or '').casefold()==channel.casefold())]
        if len(matches)!=1:
            raise TenantLinearError('ai_permission_required',403)
        talk=matches[0]
        conversation=str(talk['chat_id'])
        channel=str(talk.get('origin') or '').strip().casefold()
        if not channel:
            raise TenantLinearError('ai_permission_required',403)
        talk_id=int(talk.get('talk_id') or talk.get('id'))
        payload=await request(tenant,'GET',f'talks/{talk_id}/messages',params={'page':1,'limit':16})
        source=rows(payload,'messages')
        if len(source)>16 or any(str(row.get('chat_id'))!=conversation or not row.get('id')
                                 or str(row.get('origin') or '').casefold()!=channel for row in source):
            raise TenantLinearError('ai_permission_required',403)
        messages=sorted((_history_row(row,channel) for row in source),key=lambda item:item['happened_at'])
        deal=await request(tenant,'GET',f'leads/{lead}')
    if int(deal.get('id') or 0)!=lead:
        raise TenantLinearError('ai_permission_required',403)

    def current(cur):
        from tenant_operator_access import access
        current_tenant,_,policy=access(cur,profile,'dialogs','update')
        if current_tenant!=tenant or not policy.can_read_kommo_chat({**deal,'tenant_id':tenant}):
            raise TenantLinearError('ai_permission_required',403)
        return _route_context(cur,profile,(provider,channel,conversation,lead),kommo_deal=deal,respect_schedule=False)

    return await asyncio.to_thread(generate_for_route,profile,provider,channel,conversation,command.get('request_id'),
                                   messages,current,review=review)
