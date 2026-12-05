"""List independent, generation-pinned conversation links on one native deal."""
import asyncio

from tenant_crm_native_access import CRMAccessError
from tenant_external_dialog_documents import _independent,_principal,ident
from tenant_external_dialog_route import require_source,verify
from tenant_linear_policy import TenantLinearError
from tenant_native_task_links import current_profile
from tenant_platform_core import _connect
from worker_crm_capacity import record_read_io

LIMIT=12


def _record(cur,profile,deal_id):
    profile=current_profile(cur,profile)
    tenant,actor=profile['tenant_id'],profile['telegram_id']
    return profile,_independent(cur,tenant,actor,'deal',deal_id)


def _connect_route(cur,profile,deal,*,ordinary=False):
    if not deal.get('channel_id') or not deal.get('conversation_id'):
        return None
    tenant=profile['tenant_id']
    cur.execute("""SELECT lead_id FROM saas_connect_conversations WHERE tenant_id=%s::uuid
      AND connect_channel_id=%s::uuid AND conversation_id=%s""",
      (tenant,deal['channel_id'],deal['conversation_id']))
    match=cur.fetchone()
    if not match or not match.get('lead_id'):
        return None
    route={'provider':'connect','channel_id':str(deal['channel_id']),
           'lead_id':match['lead_id'],'conversation_id':deal['conversation_id']}
    try:
        from tenant_dialog_crm_relations import _route
        _,_,_,visible=_route(cur,profile,route)
        if ordinary and visible.get('owner_overview_read_only'):
            return None
    except TenantLinearError as error:
        if error.status not in (403,404,409):
            raise
        return None
    return route


def _external_rows(cur,tenant,deal_id,expected=None):
    fields="""r.id::text AS route_id,r.provider,r.account_id::text AS account_id,
      r.thread_id,r.peer_id,r.source_revision"""
    sql=f"""SELECT {fields}
      FROM saas_external_dialog_documents d JOIN saas_external_dialog_routes r
        ON (d.tenant_id,d.route_id)=(r.tenant_id,r.id)
      WHERE d.tenant_id=%s::uuid AND d.kind='deal' AND d.id=%s::uuid
        AND r.provider IN ('instagram','tiktok','operator_widget')"""
    if expected:
        cur.execute(sql+" AND r.id=%s::uuid FOR SHARE OF d,r",(tenant,deal_id,expected['route_id']))
        return cur.fetchone()
    cur.execute(sql+" ORDER BY d.created_at DESC,r.id LIMIT %s",(tenant,deal_id,LIMIT+1))
    return cur.fetchall()


def _widget(cur,profile,row):
    peer=row['peer_id']
    if not isinstance(peer,str) or not peer.isascii() or not peer.isdecimal() or not 0<int(peer)<2**63:
        return None
    route={'kind':'dialog','provider':'operator_widget','channel_id':row['account_id'],
           'conversation_id':row['thread_id'],'lead_id':int(peer)}
    from tenant_ai_tool_source import widget_origin
    try:
        proof=widget_origin(cur,profile['tenant_id'],profile['telegram_id'],route,write=False)
    except TenantLinearError as error:
        if error.status not in (403,404,409):
            raise
        return None
    if (proof['peer_id'],proof['source_revision'])!=(peer,row['source_revision']):
        return None
    return {k:route[k] for k in ('provider','channel_id','conversation_id','lead_id')}


def _candidates(profile,deal_id):
    with _connect() as conn,conn.cursor() as cur:
        current,_=_record(cur,profile,deal_id)
        remote=[]
        rows=_external_rows(cur,current['tenant_id'],deal_id)
        for row in rows[:LIMIT]:
            if row['provider']=='operator_widget':
                continue
            route={'provider':row['provider'],'channel_id':row['account_id'],
                   'conversation_id':row['thread_id'],'lead_id':0}
            try:
                require_source(current,route)
            except TenantLinearError as error:
                if error.status not in (403,404,409):
                    raise
            else:
                remote.append((dict(row),route))
        return remote,len(rows)>LIMIT


def _finalize(profile,deal_id,verified,limited,incomplete):
    with _connect() as conn,conn.cursor() as cur:
        current,deal=_record(cur,profile,deal_id)
        direct=[route] if (route:=_connect_route(cur,current,deal)) else []
        for row in _external_rows(cur,current['tenant_id'],deal_id)[:LIMIT]:
            if row['provider']=='operator_widget' and (route:=_widget(cur,current,row)):
                direct.append(route)
        for old,route,proof in verified:
            stored=_external_rows(cur,current['tenant_id'],deal_id,old)
            if not stored or dict(stored)!=old:
                continue
            try:
                _principal(cur,current,proof)
            except (CRMAccessError,TenantLinearError) as error:
                if error.status not in (403,404,409):
                    incomplete=True
            else:
                direct.append({**route,'source_revision':old['source_revision']})
    return {'routes':direct,'limited':limited,'incomplete':incomplete}


async def read(profile,deal_id):
    """Do not hold DB locks during network proof. Old/mismatched routes never leak."""
    deal_id=ident(deal_id)
    candidates,limited=await record_read_io.run(_candidates,profile,deal_id)
    incomplete=False
    gate=asyncio.Semaphore(3)

    async def one(row,route):
        nonlocal incomplete
        try:
            async with gate:
                proof=await verify(profile,route,timeout=3)
                if (row['source_revision'],row['peer_id'])!=(proof['source_revision'],proof['peer_id']):
                    return None
        except (CRMAccessError,TenantLinearError) as error:
            if error.status not in (403,404,409):
                incomplete=True
            return None
        return row,route,proof

    verified=await asyncio.gather(*(one(row,route) for row,route in candidates))
    # All local authorizations are rechecked together after network work.
    return await record_read_io.run(_finalize,profile,deal_id,[item for item in verified if item],limited,incomplete)
