"""Source authority for CRM tool calls. The CRM writer never guesses a route."""
import asyncio
import hashlib

from tenant_ai_dialog_scope import lock_dialog
from tenant_linear_policy import TenantLinearError, identifier

PROVIDERS = ('connect','operator_widget','tiktok','instagram')


def route_key(route):
    origin = {key:route[key] for key in ('kind','provider','channel_id','conversation_id')}
    if route['provider'] not in ('tiktok','instagram'):
        origin['lead_id']=route['lead_id']
    return origin


def make_route(provider,channel,thread,lead=None):
    if (provider not in PROVIDERS or not isinstance(thread,str) or not 1<=len(thread)<=(512 if provider=='instagram' else 200)
            or any(ord(char)<32 for char in thread)):
        raise TenantLinearError('ai_tool_invalid_route',400)
    origin={'kind':'dialog','provider':provider,'channel_id':identifier(channel),'conversation_id':thread}
    if provider not in ('tiktok','instagram'):
        if type(lead) is not int or not 0<lead<2**63:
            raise TenantLinearError('ai_tool_invalid_route',400)
        origin['lead_id']=lead
    elif lead not in (None,0):
        raise TenantLinearError('ai_tool_invalid_route',400)
    return origin


def lock_source(cur,tenant,route):
    provider=route['provider']
    if provider=='connect':
        lock_dialog(cur,tenant,provider,route['channel_id'],route['conversation_id'])
    else:
        import json
        key=json.dumps([str(tenant),provider,route['channel_id'],route.get('lead_id'),route['conversation_id']])
        cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', ('ai-tool-dialog:'+key,))


def message_identity(row, *, external=None, direction=None, max_id_length=300):
    if not row:
        return None
    ident=str(row.get('external_id') or row.get('id') or row.get('message') or row.get('message_id') or '')
    body=str(row.get('body') or '')
    if not ident or len(ident)>max_id_length or "\x00" in ident:
        return None
    digest=hashlib.sha256(body.encode()).hexdigest()
    return {'id':str(row.get('id') or ident),'external':str(external or ident),
            'direction':direction or ('outgoing' if row.get('outgoing') else row.get('direction','incoming')),
            'digest':digest}


def widget_authority(cur,profile,route,*,write=True):
    from tenant_operator_widget_queue import authorized
    row,actor,policy=authorized(cur,profile,route,update=write,require_provider_write=False,
                                local_comment=write)
    # Explicit assignment is required for CRM writes even from an owner's overview.
    if write and (row['state']!='accepted' or row['operator_id']!=actor or not row['visible']
                  or row.get('upstream_status')!='open' or row.get('provider_block')=='widget_sync_stale'):
        raise TenantLinearError('ai_dialog_assignment_required',409)
    return row,actor,policy


def widget_state(cur,tenant,route):
    from tenant_operator_widget_sync import KEY
    key=(tenant,route['channel_id'],route['lead_id'],route['conversation_id'])
    cur.execute("SELECT revision,version,state FROM saas_widget_dialogs WHERE "+KEY+" FOR SHARE",key)
    row=cur.fetchone()
    if not row:
        return {}
    # The source instance includes its binding generation. The work version
    # invalidates outstanding operations on transfer and reopen.
    return {'revision':f"{row['revision']}:{row['version']}",'state':row['state']}


def widget_origin(cur,tenant,actor,route,*,write):
    widget_authority(cur,{'tenant_id':tenant,'telegram_id':actor},route,write=write)
    cur.execute("""SELECT generation FROM saas_widget_sources WHERE tenant_id=%s AND instance=%s FOR SHARE""",
                (tenant,route['channel_id']))
    row = cur.fetchone()
    if not row:
        raise TenantLinearError('ai_tool_context_changed',409)
    revision = hashlib.sha256(f"{row['generation']}:{route['lead_id']}:{route['conversation_id']}".encode()).hexdigest()
    return {**route_key(route),'peer_id':str(route['lead_id']),'source_revision':revision,'confirmed_phone':''}


def widget_message(cur,tenant,route):
    from tenant_operator_widget_sync import KEY
    key=(tenant,route['channel_id'],route['lead_id'],route['conversation_id'])
    cur.execute("SELECT mid::text AS id,body,sender FROM saas_widget_messages WHERE "
                +KEY+" AND sender IN ('client','operator') ORDER BY mid DESC LIMIT 1",key)
    row=cur.fetchone()
    return message_identity(row,direction='incoming' if row and row['sender']=='client' else 'outgoing')


def tiktok_evidence(profile,route,history,proof):
    from tenant_tiktok_ai_draft import _assigned
    if not _assigned(history,profile['telegram_id']) or not proof or any(
        proof.get(key)!=route[key] for key in ('provider','channel_id','conversation_id')
    ):
        raise TenantLinearError('ai_dialog_assignment_required',409)
    work=history['work']
    if type(work.get('revision')) is not int or not proof.get('source_revision'):
        raise TenantLinearError('ai_tool_context_changed',409)
    messages=history.get('messages') or []
    message=message_identity(messages[-1]) if messages else None
    body=messages[-1].get('body') if messages and isinstance(messages[-1],dict) else None
    return {'message':message,'state':'accepted','incoming_body':body if isinstance(body,str) else None,
            'work_revision':work['revision'],
            'revision':proof['source_revision']+':'+str(work['revision']),'proof':proof}


async def read_remote_source(profile,route,history=None):
    """Fresh attestations are taken by the server, outside database locks."""
    if route['provider']=='instagram':
        from tenant_instagram_ai import read_evidence
        return await read_evidence(profile,route)
    from tenant_external_dialog_route import verify
    from tenant_tiktok_api import read_exact_thread
    external={**route_key(route),'lead_id':0}
    external.pop('kind')
    if history is None:
        proof,history=await asyncio.gather(
             verify(profile,external),
             read_exact_thread(str(profile['tenant_id']),route['channel_id'],route['conversation_id'],
                               actor=profile['telegram_id'],limit=1))
    else:
        proof=await verify(profile,external)
    return tiktok_evidence(profile,route,history,proof)
