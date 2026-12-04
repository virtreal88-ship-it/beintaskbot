"""Reauthorize the native document and exact Instagram route independently."""
import asyncio
from tenant_crm_native_access import CRMAccessError
from tenant_crm_native_tasks import NativeTaskAccessError
from tenant_external_dialog_documents import _independent,_principal,ident
from tenant_external_dialog_route import verify
from tenant_instagram_source import allowed,source_for
from tenant_linear_policy import TenantLinearError
from tenant_platform import _connect
from worker_crm_capacity import session_io


def candidates(profile,kind,document,proof=None):
    tenant,actor=profile['tenant_id'],profile['telegram_id']
    revision=proof['source_revision'] if proof else None
    thread=proof['conversation_id'] if proof else None
    with _connect() as conn, conn.cursor() as cur:
        _independent(cur,tenant,actor,kind,document)
        if proof:
            _principal(cur,profile,proof)
        cur.execute("""SELECT r.account_id::text,r.thread_id,r.peer_id,r.source_revision
            FROM saas_external_dialog_documents d JOIN saas_external_dialog_routes r
            ON (r.tenant_id,r.id)=(d.tenant_id,d.route_id)
            WHERE d.tenant_id=%s AND d.kind=%s AND d.id=%s AND r.provider='instagram'
              AND r.account_id=%s AND (%s::text IS NULL OR r.source_revision=%s)
              AND (%s::text IS NULL OR r.thread_id=%s)
            ORDER BY r.thread_id,r.source_revision LIMIT 25""",
            (tenant,kind,document,source_for(tenant),revision,revision,thread,thread))
        return [dict(r) for r in cur.fetchall()]


async def origins(profile,data):
    if set(data)-{'action','kind','id','expected_tenant_id','expected_user_id'} or data.get('kind') not in ('deal','task','ticket','contact','company'):
        raise TenantLinearError('invalid_document_request',400)
    if not allowed(profile):
        return {'routes':[]}
    kind,document=data['kind'],ident(data.get('id'))
    possible=await session_io.run(candidates,profile,kind,document)
    gate=asyncio.Semaphore(3)
    async def authorize(row):
        route={'provider':'instagram','channel_id':row['account_id'],'conversation_id':row['thread_id'],'lead_id':0}
        async with gate:
            try:
                proof=await verify(profile,route)
                if proof['source_revision']!=row['source_revision'] or proof['peer_id']!=row['peer_id']:
                    return None
                current=await session_io.run(candidates,profile,kind,document,proof)
            except (TenantLinearError,CRMAccessError,NativeTaskAccessError) as error:
                if error.status not in (403,404,409):raise
                return None
            return {**route,'source_revision':row['source_revision']} if row in current else None
    return {'routes':[r for r in await asyncio.gather(*(authorize(row) for row in possible)) if r]}
