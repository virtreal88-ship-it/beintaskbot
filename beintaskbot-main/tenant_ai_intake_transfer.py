"""Use the ordinary provider-specific transfer workflows for an approved intake."""
from tenant_linear_policy import TenantLinearError


def connect_assignment(cur,tenant,route):
    from tenant_dialog_lifecycle import _row,enabled
    if route['provider']!='connect' or not enabled(cur,tenant):
        return None
    row=_row(cur,tenant,route['channel_id'],route['conversation_id']) or {}
    return {key:row.get(key) for key in ('revision','operator_id','state')}


def lock_connect_transfer_target(cur,tenant,actor,route,target):
    from tenant_dialog_lifecycle import _targets
    from tenant_dialog_presence import is_transfer_online
    from tenant_operator_access import access
    _,_,policy=access(cur,{'tenant_id':tenant,'telegram_id':actor},'dialogs','update')
    # Match the ordinary transfer order: target permissions and presence before the route.
    _targets(cur,tenant,policy,route['channel_id'],actor,filter_presence=False)
    is_transfer_online(cur,tenant,target,source_channel=route['channel_id'],lock=True,online_only=True)
    cur.execute("""SELECT 1 FROM saas_connect_channels WHERE tenant_id=%s AND connect_channel_id=%s
        AND active FOR SHARE""",(tenant,route['channel_id']))
    cur.fetchall()


def local_transfer(conn,cur,tenant,actor,operation,route,target,*,evidence=None):
    from tenant_ai_tool_source import route_key

    provider = route['provider']
    profile = {'tenant_id':tenant,'telegram_id':actor}
    if provider == 'instagram':
        from tenant_instagram_ai import require_live
        from tenant_instagram_work import _change,_targets,principal,route_key as work_key
        from tenant_dialog_presence import is_transfer_online
        _,_,current=principal(cur,profile,'update')
        if not evidence or evidence.get('actor')!=actor:
            raise TenantLinearError('ai_dialog_assignment_required',409)
        work=require_live(cur,tenant,route,evidence)
        if not _targets(cur,current,target=target) or not is_transfer_online(
                cur,tenant,target,source_channel=None,lock=True,online_only=True):
            raise TenantLinearError('ai_tool_transfer_target_unavailable',403)
        proof=evidence['proof']
        key=work_key(current,route['conversation_id'],proof['peer_id'],proof['generation'])
        updated=_change(cur,key,work,'transfer',actor,target,operation,None,evidence['last_incoming'])
        if updated.get('operator_id')!=target:
            raise TenantLinearError('ai_tool_transfer_unconfirmed',409)
        return {'responsible_id':target}
    if provider == 'connect':
        from tenant_dialog_lifecycle import _mutate_once, _row
        row = _row(cur,tenant,route['channel_id'],route['conversation_id']) or {}
        revision = row.get('revision')
        mutate = _mutate_once
    elif provider == 'operator_widget':
        from tenant_ai_tool_source import widget_authority
        from tenant_operator_widget_queue import mutate
        row, _, _ = widget_authority(cur,profile,route)
        revision = row['version']
    else:
        raise TenantLinearError('ai_tool_source_not_supported',409)
    if row.get('state') != 'accepted' or row.get('operator_id') != actor:
        raise TenantLinearError('ai_dialog_assignment_required',409)
    result = mutate(profile, {**route_key(route),'action':'transfer','request_id':operation,
                    'target_employee_id':target,'expected_revision':revision,'online_only':True},connection=conn)
    if result.get('lifecycle',{}).get('operator_id') != target:
        raise TenantLinearError('ai_tool_transfer_unconfirmed',409)
    return {'responsible_id':target}


async def remote_transfer(profile,route,revision,target):
    from aiohttp import ClientError, ClientSession, ClientTimeout
    from tenant_tiktok_api import gateway_target

    try:
        url, headers = gateway_target(profile['tenant_id'],profile['telegram_id'])
    except TenantLinearError:
        return {'reason':'ai_tool_transfer_rejected'}
    if headers.get('X-Account-Id') != route['channel_id']:
        return {'reason':'ai_tool_transfer_unconfirmed'}
    data = {'thread':route['conversation_id'],'action':'transfer','revision':revision,'target':str(target)}
    try:
        async with ClientSession(timeout=ClientTimeout(total=6),trust_env=False) as client:
            async with client.post(url,params={'work':'1'},json=data,headers=headers,allow_redirects=False) as response:
                if response.status in (403,404,409):
                    return {'reason':'ai_tool_transfer_rejected'}
                if response.status != 200 or len(raw := await response.content.read(8193)) > 8192:
                    return {'reason':'ai_tool_transfer_unconfirmed'}
        import json
        result = json.loads(raw)
        if (isinstance(result,dict) and result.get('state')=='accepted'
                and str(result.get('operator'))==str(target)
                and type(result.get('revision')) is int and result['revision']>revision):
            return {'responsible_id':target}
    except (ClientError,TimeoutError,ValueError):
        pass
    return {'reason':'ai_tool_transfer_unconfirmed'}


def remote_authority(cur,tenant,actor,route,target,evidence):
    from tenant_dialog_presence import is_transfer_online
    from tenant_external_dialog_documents import _principal
    from tenant_scoped_access_store import read_access_profile
    from tenant_tiktok_source import source_access

    _,_,actor_profile=_principal(cur,{'tenant_id':tenant,'telegram_id':actor},evidence['proof'])
    target_profile = read_access_profile(cur,tenant,target,lock=True)
    if (not source_access(actor_profile,'update') or actor==target or not target_profile
            or not source_access(target_profile,'update')
            or not is_transfer_online(cur,tenant,target,source_channel=None,lock=True,online_only=True)):
        raise TenantLinearError('ai_tool_transfer_target_unavailable',403)
    return {'dispatch':True,'responsible_id':target,'revision':evidence['work_revision']}
