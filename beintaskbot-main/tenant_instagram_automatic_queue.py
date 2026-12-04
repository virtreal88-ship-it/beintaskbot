"""Metadata-only admission for new messages on the configured Instagram source."""
import hashlib
import json
import os
import re
from uuid import NAMESPACE_URL, UUID, uuid5

from tenant_ai_agent_runtime_flags import enabled
from tenant_instagram_source import source_for
from tenant_instagram_work import source_revision


MAX_AGE_US = 300_000_000
_EMPTY = ('',0,0)


def scope():
    tenant=os.getenv('INSTAGRAM_TENANT_ID')
    source=source_for(tenant)
    if (not source or not enabled('AI_AGENTS_ENABLED') or not enabled('AI_AGENTS_AUTO_SEND_ENABLED')):
        return None
    try:
        tenant=str(UUID(tenant))
    except ValueError:
        return None
    # The protocol cutover gets its own no-replay watermark without a server
    # activation flag. Ordinary agent/company policy changes use updated_at.
    epoch=uuid5(NAMESPACE_URL,'instagram-direct-automatic-v2:'+tenant+':'+source)
    return tenant,source,str(epoch)


def provision(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_instagram_automatic_cursor(
        tenant_id uuid NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
        source_id uuid NOT NULL, epoch uuid NOT NULL, generation text NOT NULL,
        position bigint NOT NULL, since_us bigint NOT NULL, PRIMARY KEY(tenant_id,source_id))""")
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_instagram_automatic_arrivals(
        tenant_id uuid NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
        source_id uuid NOT NULL, epoch uuid NOT NULL, generation text NOT NULL,
        peer text NOT NULL, thread text NOT NULL, source_revision text NOT NULL,
        fingerprint text NOT NULL, message_id text NOT NULL, ts_us bigint NOT NULL, seen_us bigint NOT NULL,
        not_before_us bigint NOT NULL DEFAULT 0, model_started_us bigint,
        status text NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','processing','sent','skipped','unknown')),
        PRIMARY KEY(tenant_id,source_id,fingerprint))""")
    cur.execute("ALTER TABLE saas_instagram_automatic_arrivals ADD COLUMN IF NOT EXISTS stop_reason text")



def checkpoint(cur, active):
    tenant,source,epoch=active
    cur.execute("""SELECT generation,position,since_us FROM saas_instagram_automatic_cursor
                WHERE tenant_id=%s AND source_id=%s AND epoch=%s""",(tenant,source,epoch))
    row=cur.fetchone()
    return (row['generation'],row['position'],row['since_us']) if row else _EMPTY


def admit_page(cur, active, previous, page, *, now_us):
    """Baseline on the first read; only enqueue exact immutable arrivals after that instant."""
    tenant,source,epoch=active
    generation,position,since,events=(page[k] for k in ('generation','after','since','events'))
    if (not isinstance(generation,str) or not re.fullmatch('[0-9a-f]{32}',generation)
            or type(position) is not int or not 0<=position<2**63
            or type(since) is not int or not 0<since<=now_us or not isinstance(events,list) or len(events)>100):
        raise ValueError('invalid_arrivals')
    fresh_cursor=generation!=previous[0]
    if (fresh_cursor and events or not fresh_cursor and (since!=previous[2] or position<previous[1])):
        raise ValueError('invalid_arrivals')
    cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                ('instagram-automatic-cursor:'+tenant+':'+source,))
    if checkpoint(cur,active)!=previous:
        return
    if fresh_cursor:
        # A reset deliberately abandons waiting work, even when the generation
        # is identical to a previous activation of the same connected account.
        cur.execute("""UPDATE saas_instagram_automatic_arrivals SET status='skipped',stop_reason='cursor_reset'
                    WHERE tenant_id=%s AND source_id=%s AND status='queued'""",(tenant,source))
    cur.execute("""INSERT INTO saas_instagram_automatic_cursor
        VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT(tenant_id,source_id) DO UPDATE SET
        epoch=excluded.epoch,generation=excluded.generation,position=excluded.position,since_us=excluded.since_us""",
        (tenant,source,epoch,generation,position,since))
    for item in events:
        if not isinstance(item,dict) or set(item)!={'thread','peer','mid','ts','seen'}:
            continue
        thread,peer,mid,stamp,seen=(item[k] for k in ('thread','peer','mid','ts','seen'))
        if (not isinstance(thread,str) or not 1<=len(thread)<=512 or any(ord(ch)<33 for ch in thread)
                or not isinstance(peer,str) or not re.fullmatch('[1-9][0-9]{0,31}',peer)
                or not isinstance(mid,str) or not 1<=len(mid)<=1024 or '\x00' in mid
                or type(stamp) is not int or type(seen) is not int
                or not max(since,now_us-MAX_AGE_US)<=min(stamp,seen)<=max(stamp,seen)<=now_us):
            continue
        revision=source_revision(source,generation,peer)
        fingerprint=hashlib.sha256(json.dumps([generation,peer,thread,mid],separators=(',',':')).encode()).hexdigest()
        cur.execute("""INSERT INTO saas_instagram_automatic_arrivals
            (tenant_id,source_id,epoch,generation,peer,thread,source_revision,fingerprint,message_id,ts_us,seen_us)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT(tenant_id,source_id,fingerprint) DO NOTHING""",
            (tenant,source,epoch,generation,peer,thread,revision,fingerprint,mid,stamp,seen))
