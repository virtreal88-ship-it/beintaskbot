"""Project new attested gateway arrivals into the shared staff bell and push outbox."""
import asyncio
import hashlib
import json
import os
import re
from uuid import UUID, uuid4
from aiohttp import ClientError

from tenant_instagram_source import source_for
from tenant_instagram_work import principal, require_route, source_revision
from tenant_linear_policy import TenantLinearError
from tenant_notifications import notification_channels
from tenant_platform import _connect
from tenant_policy import TenantPolicy


def provision(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_instagram_notice_cursor(
        tenant_id uuid NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,source_id uuid NOT NULL,generation text NOT NULL,
        position bigint NOT NULL,since_us bigint NOT NULL,PRIMARY KEY(tenant_id,source_id))""")


def checkpoint(cur,tenant,source,lock=False):
    cur.execute("SELECT generation,position,since_us FROM saas_instagram_notice_cursor WHERE tenant_id=%s AND source_id=%s"
                +(" FOR UPDATE" if lock else ""),(tenant,source))
    row=cur.fetchone()
    return (row['generation'],row['position'],row['since_us']) if row else ('',0,0)


def _cursor(tenant,source):
    from tenant_crm_notice_schema import ensure_schema
    from tenant_instagram_work import provision_schema
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute("""SELECT to_regclass('saas_instagram_notice_cursor') IS NOT NULL AND
                to_regclass('saas_crm_notice_events') IS NOT NULL AND
                to_regclass('saas_instagram_dialog_work') IS NOT NULL AS ready""")
            if not cur.fetchone()['ready']:
                ensure_schema(conn)
                provision_schema(cur)
                provision(cur)
            return checkpoint(cur,tenant,source)


def _authorized(cur,member,payload):
    """Re-use the identical source, member and lifecycle checks as opening the inbox."""
    if not member or not payload or payload.get('source')!=source_for(member.get('tenant_id')):return None
    try:
        tenant,_,current=principal(cur,member)
        if checkpoint(cur,tenant,payload['source'])[0]!=payload['generation']:return None
        require_route(cur,current,payload['thread'],payload['peer'],payload['generation'])
    except (KeyError,TenantLinearError):
        return None
    return current


def _channels(cur,member,payload):
    if not member:return []
    cur.execute("""SELECT policy_key FROM saas_tenant_workflow_policies WHERE tenant_id=%s
        AND policy_key='notifications' FOR SHARE""",(member['tenant_id'],))
    cur.fetchall()
    current=_authorized(cur,member,payload)
    if not current:return []
    cur.execute("SELECT notification_rules FROM saas_tenants WHERE id=%s FOR SHARE",(current['tenant_id'],))
    policy=TenantPolicy({**current,**cur.fetchone()})
    return notification_channels(policy,event='incoming_message',tenant_id=str(current['tenant_id']),instagram_source=True)


def _ingest(cur,tenant,source,previous,page):
    from tenant_crm_notice_store import profiles
    generation,position,since=page['generation'],page['after'],page['since']
    if (not re.fullmatch(r'[0-9a-f]{32}',generation) or type(position) is not int or type(since) is not int
            or not 0<=position<2**63 or not 0<since<2**63 or not isinstance(page['events'],list) or len(page['events'])>100):
        raise ValueError('invalid_arrivals')
    if generation!=previous[0] and page['events'] or generation==previous[0] and (since!=previous[2] or position<previous[1]):
        raise ValueError('invalid_arrivals')
    cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",('instagram-notices:'+tenant+':'+source,))
    if checkpoint(cur,tenant,source,lock=True)!=previous:return
    cur.execute("""INSERT INTO saas_instagram_notice_cursor VALUES(%s,%s,%s,%s,%s)
        ON CONFLICT(tenant_id,source_id) DO UPDATE SET generation=excluded.generation,position=excluded.position,since_us=excluded.since_us""",
        (tenant,source,generation,position,since))
    if not page['events']:return
    members=profiles(cur,tenant)
    channels_by_recipient_route={}
    for event in page['events']:
        thread,mid,peer=event['thread'],event['mid'],event['peer']
        if (not isinstance(mid,str) or not 1<=len(mid)<=1024 or not isinstance(thread,str) or not 1<=len(thread)<=512
            or any(ord(ch)<33 for ch in thread) or min(event['ts'],event['seen'])<since):continue
        try:revision=source_revision(source,generation,peer)
        except TenantLinearError:continue
        fingerprint=hashlib.sha256(json.dumps([source,generation,peer,thread,mid],separators=(',',':')).encode()).hexdigest()
        payload={'source':source,'generation':generation,'thread':thread,'peer':peer,'source_revision':revision}
        event_id=str(uuid4())
        cur.execute("""INSERT INTO saas_crm_notice_events(id,tenant_id,event,kind,source_key,version,payload)
            VALUES(%s,%s,'incoming_message','instagram',%s,'incoming',%s::jsonb)
            ON CONFLICT(tenant_id,event,source_key,version) DO NOTHING RETURNING id""",
            (event_id,tenant,'instagram:'+fingerprint,json.dumps(payload)))
        if not cur.fetchone():continue
        for member in members:
            actor=member['telegram_id']
            scope=(actor,thread,revision)
            if scope not in channels_by_recipient_route:
                channels_by_recipient_route[scope]=_channels(cur,member,payload)
            channels=channels_by_recipient_route[scope]
            if 'internal' in channels:
                cur.execute("""INSERT INTO saas_tenant_notifications(id,tenant_id,telegram_id,event_key,title,body,target_url)
                    VALUES(%s,%s,%s,%s,'Instagram','Yeni mesaj','/app?view=dialogs&instagram_notice='||%s)""",
                    (str(uuid4()),tenant,actor,'instagram_incoming:'+event_id,event_id))
            if 'push' in channels:
                from tenant_mobile_a01_login import configured as native_scope
                from tenant_mobile_a01_push_instagram import plan_instagram
                from tenant_mobile_a01_push_runtime import usable
                if usable() and (a01 := native_scope()) is not None:
                    from psycopg.errors import UndefinedTable
                    try:
                        with cur.connection.transaction():
                            plan_instagram(cur,a01,event_id,tenant,actor,event)
                    except UndefinedTable:
                        pass
                cur.execute("""INSERT INTO saas_crm_notice_deliveries(tenant_id,event_id,recipient_id,channel,endpoint_hash)
                    SELECT %s,%s,b.telegram_id,'push',b.endpoint_hash FROM saas_member_push_devices b
                    JOIN saas_push_devices d USING(endpoint_hash) WHERE b.tenant_id=%s AND b.telegram_id=%s
                      AND b.active AND d.owner_telegram_id=b.telegram_id ON CONFLICT DO NOTHING""",(tenant,event_id,tenant,actor))


def _save(tenant,source,previous,page):
    with _connect() as conn,conn.cursor() as cur:
        _ingest(cur,tenant,source,previous,page)


async def deliver():
    from tenant_instagram_api import target
    from tenant_instagram_inbox import _fetch
    tenant=os.getenv('INSTAGRAM_TENANT_ID')
    source=source_for(tenant)
    if not source:return
    previous=await asyncio.to_thread(_cursor,tenant,source)
    url,headers=target({'tenant_id':tenant,'telegram_id':0},'dialogs')
    page=await _fetch(url,headers,dict(zip(('notice_generation','notice_after','notice_since'),map(str,previous))))
    if (page.get('generation'),page.get('after'),page.get('since'))!=previous or page.get('events'):
        await asyncio.to_thread(_save,tenant,source,previous,page)
        from tenant_instagram_queue import updates
        updates.publish({'tenant_id':tenant},source)


def resolve(profile,event_id):
    """An opaque bell or push link can only resolve for its recorded and currently authorized recipient."""
    tenant,actor=str(profile['tenant_id']),profile['telegram_id']
    with _connect() as conn,conn.cursor() as cur:
        cur.execute("""SELECT e.payload FROM saas_crm_notice_events e
            WHERE e.id=%s AND e.tenant_id=%s AND e.kind='instagram' AND
            (EXISTS(SELECT 1 FROM saas_tenant_notifications n WHERE n.tenant_id=e.tenant_id AND n.telegram_id=%s
                    AND n.event_key='instagram_incoming:'||e.id::text) OR
             EXISTS(SELECT 1 FROM saas_crm_notice_deliveries d WHERE d.tenant_id=e.tenant_id AND d.event_id=e.id
                    AND d.channel='push' AND d.recipient_id=%s AND d.status IN ('sending','delivered','unknown')))""",
            (str(UUID(event_id)),tenant,actor,actor))
        payload=(cur.fetchone() or {}).get('payload')
        if not _authorized(cur,profile,payload):raise TenantLinearError('notification_unavailable',404)
        return {'provider':'instagram','channel_id':payload['source'],'conversation_id':payload['thread'],
                'source_revision':payload['source_revision']}


def bell_guard(policy,ready):
    from tenant_instagram_source import allowed
    if not ready or not allowed(policy.profile):return 'FALSE',[]
    unrestricted=policy.profile['role']=='owner' or policy.action_scope('dialogs','view')=='all'
    return """EXISTS(SELECT 1 FROM saas_crm_notice_events e JOIN saas_instagram_notice_cursor c
        ON c.tenant_id=e.tenant_id AND c.source_id::text=e.payload->>'source' AND c.generation=e.payload->>'generation'
        LEFT JOIN saas_instagram_dialog_work w ON w.tenant_id=c.tenant_id AND w.source_id=c.source_id
            AND w.thread=e.payload->>'thread' AND w.source_revision=e.payload->>'source_revision'
        WHERE e.tenant_id=p.tenant_id AND e.kind='instagram' AND e.event='incoming_message'
            AND e.id::text=split_part(p.event_key,':',2) AND c.source_id=%s::uuid
            AND p.target_url='/app?view=dialogs&instagram_notice='||e.id::text
            AND (%s OR w.operator_id IS NULL OR w.operator_id=p.telegram_id OR w.state='closed'))""",[
                source_for(policy.profile['tenant_id']),unrestricted]


def prepare_push(cur,member,item):
    from tenant_crm_notice_outbox import key
    allowed=(item['channel']=='push' and item['event']=='incoming_message' and item['device_active'] is True
             and item['owner_telegram_id']==item['recipient_id'] and bool(item['subscription'])
             and 'push' in _channels(cur,member,item['payload']))
    cur.execute("""UPDATE saas_crm_notice_deliveries SET status=%s,updated_at=now()
        WHERE tenant_id=%s AND event_id=%s AND recipient_id=%s AND channel=%s AND endpoint_hash=%s""",
        ('sending' if allowed else 'skipped',*key(item)))
    event_id=str(item['event_id'])
    item.update(send=allowed,resource={},notification_context={'display_name':'Instagram'},notification_id=event_id,
                target_url='/app?view=dialogs&instagram_notice='+event_id)
    return item


def dispatch_push(cur,item,callback):
    from tenant_crm_notice_outbox import key
    from tenant_crm_notice_store import profiles
    tenant,actor=str(item['tenant_id']),item['recipient_id']
    member=next((m for m in profiles(cur,tenant) if m['telegram_id']==actor),None)
    allowed='push' in _channels(cur,member,item['payload'])
    cur.execute("""SELECT d.status,p.subscription FROM saas_crm_notice_deliveries d
        JOIN saas_member_push_devices b ON b.tenant_id=d.tenant_id AND b.telegram_id=d.recipient_id
            AND b.endpoint_hash=d.endpoint_hash AND b.active
        JOIN saas_push_devices p ON p.endpoint_hash=b.endpoint_hash AND p.owner_telegram_id=b.telegram_id
        WHERE d.tenant_id=%s AND d.event_id=%s AND d.recipient_id=%s AND d.channel=%s AND d.endpoint_hash=%s
        FOR UPDATE OF d FOR SHARE OF b,p""",key(item))
    row=cur.fetchone()
    if allowed and row and row['status']=='sending' and row['subscription']==item['subscription']:
        return callback()
    cur.execute("""UPDATE saas_crm_notice_deliveries SET status='skipped',updated_at=now()
        WHERE tenant_id=%s AND event_id=%s AND recipient_id=%s AND channel=%s AND endpoint_hash=%s
        AND status='sending'""",key(item))
    return None


async def verify_delivery_route(item):
    """Verify the stored gateway route before any provider I/O. A temporary outage is retryable here."""
    from tenant_instagram_api import target
    from tenant_instagram_inbox import _fetch
    from tenant_crm_notice_outbox import key
    payload=item['payload']
    tenant=str(item['tenant_id'])
    matched=False
    retry=False
    if source_for(tenant)==payload.get('source'):
        try:
            url,headers=target({'tenant_id':tenant,'telegram_id':item['recipient_id']},'dialogs')
            proof=await _fetch(url,headers,{'known':payload['thread'],'proof':'1'})
            matched=(proof.get('provider')=='instagram' and proof.get('thread')==payload['thread']
                     and proof.get('peer')==payload['peer'] and proof.get('generation')==payload['generation'])
        except TenantLinearError as exc:
            retry=exc.status==429 or exc.status>=500
        except (ClientError,TimeoutError,OSError,KeyError):
            retry=True
    if matched:return True

    def release():
        with _connect() as conn,conn.cursor() as cur:
            cur.execute("""UPDATE saas_crm_notice_deliveries SET status=%s,
                updated_at=now()+CASE WHEN %s THEN interval '1 minute' ELSE interval '0' END
                WHERE tenant_id=%s AND event_id=%s AND recipient_id=%s AND channel=%s AND endpoint_hash=%s AND status='sending'""",
                ('pending' if retry else 'skipped',retry,*key(item)))
    await asyncio.to_thread(release)
    return False
