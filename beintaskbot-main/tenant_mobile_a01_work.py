"""A01 direct WhatsApp work through the existing PWA lifecycle and send fences."""
import logging
import os
from uuid import UUID

from tenant_linear_policy import TenantLinearError
from tenant_mobile_a01_login import Denied, lock_session
from tenant_operator_access import access, assert_route, _resolve_connect_route

logger=logging.getLogger(__name__)
WRITE_FLAG='BEINONE_A01_DIALOG_WRITE_ENABLED'
ACTIONS={'accept','start','close','takeover'}


def enabled():
    return os.environ.get(WRITE_FLAG)=='true'


def exact(cur,scope,token,lead,action='view', *, observe_owner=False, route_only=False):
    from tenant_connect_dialog_equivalence import canonical
    from tenant_connect_identity import conflicted
    from tenant_dialog_lifecycle import _row, enabled as lifecycle_enabled
    from tenant_mobile_a01_dialog import DIRECT_ADDRESS
    profile=lock_session(cur,scope,token)
    tenant,actor,policy=access(cur,profile,'dialogs',action)
    resolved=_resolve_connect_route(cur,tenant,lead_id=lead)
    channel,address=str(resolved['connect_channel_id']),resolved['conversation_id']
    if (int(resolved['lead_id'])!=lead or not DIRECT_ADDRESS.fullmatch(address)
            or canonical(cur,tenant,channel,address)!=address or conflicted(cur,tenant,channel,address)):
        raise Denied(404)
    route=('connect',channel,address,lead)
    if route_only:
        # Do not take a dialog workflow lock before PWA presence/source locks.
        # Only the internal route will be used, rechecked under the final lock.
        from tenant_dialog_access import require_source
        require_source(cur,tenant,policy,'connect',channel,'view')
        return profile,route,resolved,policy,False
    workflow=_row(cur,tenant,channel,address) if (observe_owner and policy.profile.get('role')=='owner'
        and lifecycle_enabled(cur,tenant)) else None
    # Only the existing PWA owner-observer path can see a different operator's
    # active episode. It never grants update/send and does not open foreign archives.
    observer=bool(workflow and workflow['state']=='accepted' and workflow.get('operator_id')!=actor)
    row=assert_route(cur,tenant,policy,'connect',address,channel,lead,action=action,owner_overview=observer)
    if (str(row['connect_channel_id']),row['conversation_id'],int(row['lead_id']))!=(channel,address,lead):
        raise Denied(409)
    return profile,route,row,policy,observer


def _work(cur,profile,route,policy,observer):
    from tenant_dialog_access import require_source
    from tenant_dialog_lifecycle import _row,_transition_source,decorate
    from tenant_dialog_rollout import guard
    tenant,actor=profile['tenant_id'],profile['telegram_id']
    provider,channel,address,lead=route
    info={'state':'waiting','revision':0,'episode':None,'can_accept':False,'can_start':False,'can_close':False,
          'can_takeover':False,'can_reply':False,'can_ai_draft':False,'can_dismiss':False,'reason':'read_only'}
    rollout=guard(cur,tenant)
    if not rollout.enforced:
        return info
    current=_row(cur,tenant,channel,address)
    if current:
        info.update(state=current['state'],revision=int(current['revision']),episode=str(current['id']))
    try:
        access(cur,profile,'dialogs','update')
        require_source(cur,tenant,policy,'connect',channel,'update')
    except TenantLinearError as exc:
        if exc.status in (403,404):
            return info
        raise
    active,ready=_transition_source(cur,tenant,channel,check_send=True)
    projected=decorate(cur,tenant,actor,{'provider':provider,'channel_id':channel,
        'conversation_id':address,'lead_id':lead,'can_send':ready,'channel_active':active},
        details=False,owner_observer=observer,_rollout=rollout,_workflow=current,_can_update=True,_policy=policy)
    lifecycle=projected['lifecycle']
    info.update({name:bool(lifecycle.get(name)) for name in ('can_accept','can_start','can_close','can_takeover')})
    info.update(can_reply=bool(projected.get('can_send')),reason=projected.get('send_block_reason'))
    return info


def history_work(cur,scope,token,lead):
    profile,route,row,policy,observer=exact(cur,scope,token,lead,observe_owner=True)
    return profile,route,row,_work(cur,profile,route,policy,observer)


def _id(raw, *, optional=False, require_v4=False):
    if raw is None and optional:
        return None
    if not isinstance(raw,str):
        raise Denied(400)
    parsed=UUID(raw)
    if str(parsed)!=raw or (require_v4 and parsed.version!=4):
        raise Denied(400)
    return str(parsed)


def parse_command(data,*,reply=False):
    fields={'request_id','episode','revision','text' if reply else 'action'}
    if reply and isinstance(data, dict) and 'quote_message_id' in data:
        if not rich_enabled():
            raise Denied(400)
        fields.add('quote_message_id')
    if not isinstance(data,dict) or set(data)!=fields:
        raise Denied(400)
    try:
        request_id=_id(data['request_id'],require_v4=True)
        episode=_id(data['episode'],optional=not reply)
        revision=data['revision']
        if type(revision) is not int or not 0<=revision<2**63:
            raise Denied(400)
        if reply:
            value=data['text']
            if not isinstance(value,str) or not 0<len(value.strip())<=8000 or '\x00' in value:
                raise Denied(400)
        else:
            value=data['action']
            if not isinstance(value,str) or value not in ACTIONS or episode is None and value!='accept':
                raise Denied(400)
        result = {'request_id':request_id,'episode':episode,'revision':revision,'text' if reply else 'action':value}
        if 'quote_message_id' in fields:
            result['quote_message_id'] = _id(data['quote_message_id'])
        return result
    except (ValueError,TypeError,AttributeError):
        raise Denied(400) from None


def transition(connect,scope,token,lead,data):
    from tenant_dialog_lifecycle import _mutate_once
    from psycopg.errors import DeadlockDetected
    action=data['action']
    for attempt in range(2 if action=='close' else 1):
        try:
            with connect() as conn, conn.cursor() as cur:
                if not enabled():
                    raise Denied(404)
                profile,route,_,_,_=exact(cur,scope,token,lead,route_only=True)

                def verify(locked,*,replay):
                    if not enabled():
                        raise Denied(404)
                    current,exact_route,_,policy,observer=exact(locked,scope,token,lead,observe_owner=True)
                    if current!=profile or exact_route!=route:
                        raise Denied(409)
                    if not replay:
                        work=_work(locked,current,exact_route,policy,observer)
                        if ((work['episode'],work['revision'])!=(data['episode'],data['revision'])
                                or not work.get('can_'+action)):
                            raise Denied(409)
                payload={'provider':'connect','channel_id':route[1],'conversation_id':route[2],
                    'lead_id':lead,'action':action,'request_id':data['request_id'],'expected_revision':data['revision']}
                if data['episode'] and action=='close':
                    payload['episode_id']=data['episode']
                if action=='close':
                    # Exact existing PWA individual Finish behavior; no CRM binding.
                    payload['company_choice']='unchanged'
                result=_mutate_once(profile,payload,connection=conn,native_guard=verify)
                if not enabled():
                    raise Denied(404)
                return {'status':'ok','lifecycle':{field:result['lifecycle'][field] for field in ('id','state','revision')}}
        except DeadlockDetected:
            if action!='close' or attempt:
                raise


def rich_enabled():
    return enabled() and os.environ.get('BEINONE_A01_RICH_REPLY_ENABLED') == 'true'


def _reply_profile(cur,scope,token,lead,episode,revision):
    if not enabled():
        raise Denied(404)
    profile,route,_,policy,_=exact(cur,scope,token,lead,action='update')
    work=_work(cur,profile,route,policy,False)
    if (work['episode'],work['revision'])!=(episode,revision) or not work['can_reply']:
        raise Denied(409)
    return profile,route


def prepare_reply(connect,scope,token,lead,data):
    episode,revision=data['episode'],data['revision']
    quote_message = data.get('quote_message_id')
    with connect() as conn, conn.cursor() as cur:
        profile,route=_reply_profile(cur,scope,token,lead,episode,revision)
        from tenant_mobile_a01_message_actions import lock_episode, quote_proof
        proof = None
        if quote_message:
            lock_episode(cur, profile, route, episode, revision)
            proof = quote_proof(cur, profile, route, quote_message)

    def native_guard(cur):
        try:
            fresh,exact_route=_reply_profile(cur,scope,token,lead,episode,revision)
            if fresh!=profile or exact_route!=route:
                raise Denied(409)
            if quote_message:
                lock_episode(cur, fresh, exact_route, episode, revision)
                if quote_proof(cur, fresh, exact_route, quote_message) != proof:
                    raise Denied(409)
        except Denied as exc:
            raise TenantLinearError('a01_reply_context_changed',exc.status) from None
        return list(route[:3])

    return profile,route,native_guard


async def reply(connect,scope,token,lead,data):
    from worker_crm_capacity import dialog_io
    from tenant_chat_send_service import run
    profile,route,check=await dialog_io.run(prepare_reply,connect,scope,token,lead,data)

    async def forbidden(*_args,**_kwargs):
        raise TenantLinearError('a01_reply_connect_required',409)

    quote_message = data.get('quote_message_id')
    command = {'lead_id': lead, 'request_id': data['request_id'], 'text': data['text']}
    if quote_message:
        command.update(quote_message_id=quote_message, quote_channel_id=route[1], quote_conversation_id=route[2])
    try:
        result=await run(profile,command,
            forbidden,forbidden,logger,native_guard=check,native_context={
                'channel':route[1],'conversation':route[2],'episode':data['episode'],'revision':data['revision']})
    except TenantLinearError as exc:
        if getattr(exc,'keep_request',False):
            return {'status':'unknown','request_id':data['request_id']}
        raise
    if quote_message:
        from tenant_mobile_a01_message_actions import quote_result
        return quote_result(result, data['request_id'])
    return {'status':'sent' if result.get('state')=='accepted' and result.get('message_id') else 'unknown',
            'request_id':data['request_id']}
