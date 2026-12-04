"""Discover other authorized conversations through a staff-selected native contact."""
import asyncio
from tenant_crm_native_access import CRMAccessError
from tenant_external_dialog_documents import _independent,_principal,_route,ident
from tenant_external_dialog_route import verify
from tenant_linear_policy import TenantLinearError
from tenant_operator_access import access,assert_route
from tenant_platform import _connect
from worker_crm_capacity import session_io


def related(profile,proof,contact):
    with _connect() as conn,conn.cursor() as cur:
        tenant,actor,current=_principal(cur,profile,proof)
        route_id=_route(cur,tenant,proof)
        cur.execute("""SELECT 1 FROM saas_external_dialog_documents WHERE tenant_id=%s
            AND route_id=%s AND kind='contact' AND id=%s""",(tenant,route_id,contact))
        if not cur.fetchone():
            raise TenantLinearError('contact_not_linked',404)
        _independent(cur,tenant,actor,'contact',contact)
        _,_,policy=access(cur,current,'dialogs')
        cur.execute("""SELECT provider,lead_id,channel_id,conversation_id FROM saas_crm_native_dialog_contacts
            WHERE tenant_id=%s AND contact_id=%s AND provider IN ('connect','kommo')
            UNION SELECT l.provider,c.lead_id,l.channel_id::text,l.conversation_id
              FROM saas_crm_native_contact_conversations l JOIN saas_connect_conversations c
              ON (c.tenant_id,c.connect_channel_id,c.conversation_id)=(l.tenant_id,l.channel_id,l.conversation_id)
              WHERE l.tenant_id=%s AND l.contact_id=%s AND l.provider='connect' LIMIT 25""",
            (tenant,contact,tenant,contact))
        matches=[]
        for row in cur.fetchall():
            try:
                assert_route(cur,tenant,policy,row['provider'],row['conversation_id'],row['channel_id'],row['lead_id'])
            except (TenantLinearError,CRMAccessError) as exc:
                if exc.status not in (403,404,409):raise
                continue
            matches.append(dict(row))
        from tenant_tiktok_source import source_access
        if not source_access(current):
            return matches,[]
        cur.execute("""SELECT r.account_id::text AS channel_id,r.thread_id AS conversation_id,r.source_revision
            FROM saas_external_dialog_documents d JOIN saas_external_dialog_routes r
            ON (r.tenant_id,r.id)=(d.tenant_id,d.route_id)
            WHERE d.tenant_id=%s AND d.kind='contact' AND d.id=%s AND r.provider='tiktok'
            ORDER BY r.thread_id LIMIT 25""",(tenant,contact))
        return matches,[dict(row) for row in cur.fetchall()]


async def channels(profile,proof,contact_id):
    contact=ident(contact_id)
    matches,external=await session_io.run(related,profile,proof,contact)
    gate=asyncio.Semaphore(3)
    async def check(row):
        route={'provider':'tiktok','lead_id':0,'channel_id':row['channel_id'],'conversation_id':row['conversation_id']}
        async with gate:
            try:current=await verify(profile,route)
            except TenantLinearError as exc:
                if exc.status not in (403,404,409,503):raise
                return None
        if current['source_revision']==row['source_revision']:
            return {**route,'source_revision':row['source_revision']}
    results=await asyncio.gather(*(check(r) for r in external))
    if external:
        latest,still_related=await session_io.run(related,profile,proof,contact)
        matches=[r for r in matches if r in latest]
        results=[r for r,row in zip(results,external) if row in still_related]
    return {'routes':matches+[row for row in results if row],'route_revision':proof['source_revision']}
