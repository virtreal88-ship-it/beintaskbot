"""Capture an accepted native TikTok episode without joining a public inbox snapshot."""
import asyncio
import json
from types import MappingProxyType

from aiohttp import ClientError,ClientSession,ClientTimeout
from tenant_tiktok_training_assignment import AcceptedScope,binding,browser_revision,pin_click
from tenant_linear_policy import TenantLinearError,identifier


def _fail(code='training_window_changed',status=409):
    raise TenantLinearError(code,status)


def validate_anchor(cur,profile,route,proof):
    from tenant_ai_source_scope import matching_scope
    from tenant_knowledge_candidates_store import authorize,digest
    from tenant_operator_access import access
    from tenant_operator_case_submission import scoped
    from tenant_support_access import require_create
    from tenant_tiktok_source import source_access,source_for

    tenant,actor,policy=access(cur,profile,'dialogs',action='update')
    require_create(cur,profile)
    authorize(cur,scoped(profile))
    accepted=proof.get('accepted')
    if (type(accepted) is not AcceptedScope or not source_access(policy.profile,'update')
            or not policy.can_use_chat_ai() or accepted.tenant!=str(tenant) or accepted.actor!=str(actor)
            or accepted.source!=source_for(tenant) or route.get('provider')!='tiktok'
            or accepted.source!=route.get('channel_id') or accepted.thread!=route.get('conversation_id')):
        _fail()
    receipt=identifier(proof.get('receipt_id'))
    cur.execute("""SELECT payload FROM saas_tenant_audit_events WHERE id=%s::uuid AND tenant_id=%s::uuid
      AND actor_telegram_id=%s AND action='tiktok_training_click' AND entity_type='tiktok_dialog'""",
      (receipt,tenant,actor))
    row=cur.fetchone()
    record=row['payload'] if row else None
    current=binding(cur,accepted,lock=True)
    if not record or not current.get('agent_id') or not current.get('agent_assignment_id'):
        _fail()
    cur.execute("""SELECT name,version,scopes FROM saas_ai_agents WHERE tenant_id=%s::uuid AND id=%s::uuid
      AND enabled AND archived_at IS NULL AND role='primary' FOR SHARE""",(tenant,current['agent_id']))
    agent=cur.fetchone()
    expected={'schema':1,'route_revision':browser_revision(accepted),'scope':accepted.source_revision,
              'work_stamp':accepted.work_stamp,'agent_id':current['agent_id'],'agent_version':agent['version'] if agent else None,
              'assignment_id':current['agent_assignment_id'],'assignment_revision':current['revision']}
    cutoff=record.get('cutoff_us')
    if (not agent or not matching_scope(agent['scopes'],'tiktok',accepted.source)
            or type(cutoff) is not int or cutoff<=accepted.accepted_us
            or {k:v for k,v in record.items() if k!='cutoff_us'}!=expected
            or route.get('source_revision',expected['route_revision'])!=expected['route_revision']):
        _fail()
    return {'tenant':str(tenant),'actor':int(actor),'provider':'tiktok','channel_id':accepted.source,
            'conversation_id':accepted.thread,'source_revision':expected['route_revision'],
            'acceptance_id':digest(['tiktok-training',accepted.work_stamp]),'accepted_us':accepted.accepted_us,
            'work_revision':accepted.work_revision,'cutoff_us':cutoff,'click_receipt':receipt,
            'agent_id':current['agent_id'],'agent_name':agent['name'],'agent_version':agent['version'],
            'assignment_id':current['agent_assignment_id'],'assignment_revision':current['revision']}


def _anchor(profile,route,proof,click=None,received_us=None):
    from tenant_knowledge_candidates_store import _connect
    with _connect() as conn,conn.cursor() as cur:
        if click:
            from tenant_support_access import require_create
            require_create(cur,profile)
            pinned=pin_click(cur,profile,route,proof['accepted'],click,received_us=received_us)
            proof={**proof,'receipt_id':pinned['receipt_id']}
        return validate_anchor(cur,profile,route,proof),proof


async def read_remote(profile,accepted,cutoff):
    from tenant_tiktok_api import gateway_target
    url,headers=gateway_target(profile['tenant_id'],profile['telegram_id'])
    try:
        async with ClientSession(timeout=ClientTimeout(total=5),trust_env=False) as client:
            async with client.get(url,params={'training_window':accepted.thread,'cutoff_us':str(cutoff)},
                                  headers=headers,allow_redirects=False) as response:
                payload=bytearray()
                async for chunk in response.content.iter_chunked(4096):
                    payload.extend(chunk)
                    if len(payload)>65536:
                        _fail('training_window_unavailable',413)
                observed=json.loads(payload)
                if response.status==409 and observed=={'error':'training_waiting_for_history'}:
                    _fail('training_tiktok_waiting_for_history')
                if response.status in (403,404,409):
                    _fail()
                if response.status!=200:
                    _fail('training_window_unavailable',503)
                return observed
    except (ClientError,TimeoutError,ValueError) as error:
        raise TenantLinearError('training_window_unavailable',503) from error


def messages(accepted,cutoff,data):
    required={'thread','generation','peer','operator','revision','accepted_us','cutoff_us','messages'}
    if (not isinstance(data,dict) or set(data)!=required
            or [data[k] for k in ('thread','generation','peer','operator','revision','accepted_us','cutoff_us')]!=
               [accepted.thread,accepted.generation,accepted.peer,accepted.actor,accepted.work_revision,accepted.accepted_us,cutoff]
            or any(type(data[k]) is not int for k in ('revision','accepted_us','cutoff_us'))
            or not isinstance(data['messages'],list) or not 1<=len(data['messages'])<=80):
        _fail()
    seen=set()
    prior=accepted.accepted_us
    for row in data['messages']:
        if (not isinstance(row,dict) or set(row)!={'id','body','role','ts','first_seen_us'}
                or not isinstance(row['id'],str) or not 1<=len(row['id'])<=200 or row['id'] in seen
                or row['role'] not in ('customer','unverified') or not isinstance(row['body'],str) or not row['body'].strip()
                or type(row['ts']) is not int or type(row['first_seen_us']) is not int
                or not accepted.accepted_us<row['ts']<=row['first_seen_us']<=cutoff or row['ts']<prior):
            _fail()
        seen.add(row['id'])
        prior=row['ts']
    return data['messages']


async def snapshot(profile,route,*,click=None,received_us=None,receipt_id=None):
    from tenant_external_training_evidence import _seal
    from tenant_knowledge_candidates_store import digest
    from tenant_tiktok_api import fetch_training_assignment

    args=(profile,route['channel_id'],route['conversation_id'])
    accepted=await fetch_training_assignment(*args,owner_only=False)
    anchor,proof=await asyncio.to_thread(_anchor,profile,route,{'accepted':accepted,'receipt_id':receipt_id},click,received_us)
    result=messages(accepted,anchor['cutoff_us'],await read_remote(profile,accepted,anchor['cutoff_us']))
    # Repeat the private live acceptance proof after waiting for the snapshot.
    if accepted!=await fetch_training_assignment(*args,owner_only=False):
        _fail()
    reread,_=await asyncio.to_thread(_anchor,profile,route,proof)
    if reread!=anchor:
        _fail()
    return _seal({'anchor':anchor,'messages':result,'proof':MappingProxyType(proof),
                  'digest':digest([[r[k] for k in ('id','role','ts','first_seen_us','body')] for r in result])})
