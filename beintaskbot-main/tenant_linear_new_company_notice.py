"""Owner-only Telegram receipt for a newly created Linear issue at a verified new account."""
import asyncio
from datetime import timedelta
import os
import re

from tenant_beinsystems_operator_access import PROVIDER
from tenant_linear_observer_policy import source_time
from tenant_linear_runtime_policy import metadata, visible
from tenant_new_company_activity_delivery import _chat, _owner
from tenant_new_company_activity_store import TENANT_ENV, enabled
from tenant_new_company_priority import settings, window_sql
from tenant_notice_transport import attempt, DeliveryResult

_MAX_AGE = timedelta(minutes=30)
_FALLBACK = 'https://crm.pro.az/app?view=linear'


def migrate(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_linear_new_company_notices (
      tenant_id UUID NOT NULL, issue_id UUID NOT NULL, recipient_id BIGINT NOT NULL,
      company_id UUID NOT NULL, source_scope TEXT NOT NULL, source_created_at TIMESTAMPTZ NOT NULL,
      status TEXT NOT NULL DEFAULT 'pending'
        CHECK(status IN ('pending','sending','delivered','unknown','skipped')),
      updated_at TIMESTAMPTZ NOT NULL DEFAULT now(), message_id BIGINT,
      PRIMARY KEY(tenant_id,issue_id),
      FOREIGN KEY(tenant_id,issue_id) REFERENCES saas_linear_snapshots(tenant_id,issue_id) ON DELETE CASCADE
    )""")
    cur.execute("""CREATE INDEX IF NOT EXISTS saas_linear_new_company_notice_queue
      ON saas_linear_new_company_notices(tenant_id,status,updated_at)
      WHERE status IN ('pending','sending')""")


def _account(issue, config):
    candidate = metadata(issue, config.get('workflow', {}))['account']
    return candidate if 0 < len(candidate) <= 160 else None


def _company(cur, tenant, account, days, created):
    # Match an active explicit Operator link, scoped to the current connection.
    # Resolve ambiguity before applying the date; an old or undated duplicate
    # must not make a second candidate appear to be a unique match.
    cur.execute(f"""SELECT c.id, ({window_sql('c', days)}
          AND c.work_started_on <= (%s::timestamptz AT TIME ZONE 'UTC')::date
          AND c.work_started_on > (%s::timestamptz AT TIME ZONE 'UTC')::date - {days}) AS is_new
      FROM saas_tenant_integrations i
      JOIN saas_beinsystems_operator_links l ON l.tenant_id=i.tenant_id
        AND l.connection_instance_id::text=i.metadata->>'connection_instance_id'
        AND l.connection_generation=i.metadata->>'generation'
      JOIN saas_crm_native_companies c ON (c.tenant_id,c.id)=(l.tenant_id,l.local_entity_id)
      WHERE i.tenant_id=%s::uuid AND i.provider=%s AND i.status='connected'
        AND l.local_entity_type='company' AND l.external_entity_type='account'
        AND l.external_scope_id='' AND l.revoked_at IS NULL AND c.archived_at IS NULL
        AND lower(l.external_id)=lower(%s)
      LIMIT 2""", (created, created, tenant, PROVIDER, account))
    rows = cur.fetchall()
    return str(rows[0]['id']) if len(rows)==1 and rows[0]['is_new'] is True else None


def enqueue(cur, tenant, config, issue, *, previous, since, checked_at, scope):
    """Existing observer owns the cursor. First scan and updates never backfill."""
    if not enabled(tenant) or previous is not None or since is None or not checked_at or not scope:
        return
    try:
        created = source_time(issue['createdAt'])
        updated = source_time(issue['updatedAt'])
    except (KeyError, TypeError, ValueError, OverflowError):
        return
    if not (max(since - timedelta(seconds=2), checked_at - _MAX_AGE) <= created <= updated <= checked_at):
        return
    account = _account(issue, config)
    if not account:
        return
    cur.execute("SELECT owner_telegram_id FROM saas_tenants WHERE id=%s::uuid AND status='active'", (tenant,))
    row = cur.fetchone()
    if not row:
        return
    actor = int(row['owner_telegram_id'])
    policy = _owner(cur, tenant, actor)
    if not policy or not policy.allows('linear') or not visible(policy.profile,config,issue):
        return
    rule = settings(policy.profile)
    if not rule['enabled']:
        return
    company = _company(cur, tenant, account, rule['days'], created)
    if company:
        cur.execute("""INSERT INTO saas_linear_new_company_notices
          (tenant_id,issue_id,recipient_id,company_id,source_scope,source_created_at)
          VALUES(%s::uuid,%s::uuid,%s,%s::uuid,%s,%s) ON CONFLICT DO NOTHING""",
                    (tenant, issue['id'], actor, company, scope, created))


def _text(issue):
    ident = str(issue.get('identifier') or '')
    ident = ident if re.fullmatch(r'[A-Za-z0-9]+-[0-9]+', ident) else ''
    title = ' '.join(str(issue.get('title') or '').split())[:160]
    url = str(issue.get('url') or '')
    # Never carry an arbitrary supplied link into Telegram.
    if not re.fullmatch(r'https://linear\.app/[A-Za-z0-9_-]+/issue/[A-Za-z0-9_-]+(?:/[A-Za-z0-9_%.-]+)?',url):
        url = _FALLBACK
    return '\n'.join(filter(None, ('Yeni şirkət: Linear tapşırığı yaradıldı', ' · '.join(filter(None,(ident,title))), url)))


def claim(tenant):
    from tenant_platform_core import _connect

    with _connect() as conn, conn.cursor() as cur:
        cur.execute("""UPDATE saas_linear_new_company_notices SET status='unknown',updated_at=now()
          WHERE tenant_id=%s::uuid AND status='sending' AND updated_at<now()-interval '5 minutes'""", (tenant,))
        cur.execute("""SELECT n.*,s.snapshot,i.metadata->'settings' AS config,
          n.source_scope=s.source_scope AND n.source_scope=
            floor(extract(epoch from i.updated_at)*1000000)::bigint::text||':'||
            (i.metadata->'settings'->>'team_id') AS same_scope,
          n.source_created_at>=now()-interval '30 minutes' AS fresh
          FROM saas_linear_new_company_notices n JOIN saas_linear_snapshots s USING(tenant_id,issue_id)
          LEFT JOIN saas_tenant_integrations i ON i.tenant_id=n.tenant_id AND i.provider='linear' AND i.status='connected'
          WHERE n.tenant_id=%s::uuid AND n.status='pending'
          ORDER BY n.updated_at,n.issue_id LIMIT 1 FOR UPDATE OF n SKIP LOCKED""", (tenant,))
        row = cur.fetchone()
        if not row:
            conn.commit()
            return None
        actor = int(row['recipient_id'])
        issue, config = row['snapshot'] or {}, row['config'] or {}
        workflow = config.get('workflow', {})
        chat = None
        if row['fresh'] and row['same_scope'] and workflow.get('enabled') is True and workflow.get('sync_enabled') is True:
            policy = _owner(cur, tenant, actor)
            if policy and policy.allows('linear') and visible(policy.profile,config,issue):
                rule, account = settings(policy.profile), _account(issue, config)
                if rule['enabled'] and account and _company(cur, tenant, account, rule['days'], row['source_created_at']) == str(row['company_id']):
                    chat = _chat(cur, tenant, actor)
        cur.execute("""UPDATE saas_linear_new_company_notices SET status=%s,updated_at=now()
          WHERE tenant_id=%s::uuid AND issue_id=%s::uuid""",
                    ('sending' if chat else 'skipped',tenant,row['issue_id']))
        conn.commit()
        return {'tenant':tenant,'issue_id':str(row['issue_id']),'send':bool(chat),
                'recipient_id':chat,'text':_text(issue) if chat else ''}


def finish(item, result):
    from tenant_platform_core import _connect

    with _connect() as conn, conn.cursor() as cur:
        cur.execute("""UPDATE saas_linear_new_company_notices SET status=%s,message_id=%s,updated_at=now()
          WHERE tenant_id=%s::uuid AND issue_id=%s::uuid AND status='sending'""",
                    ('delivered' if result.status=='delivered' else 'unknown',result.message_id,
                     item['tenant'],item['issue_id']))
        conn.commit()


async def deliver(bot):
    tenant = os.environ.get(TENANT_ENV)
    if not tenant or bot is None:
        return
    for _ in range(5):
        item = await asyncio.to_thread(claim, tenant)
        if item is None:
            return
        if item['send']:
            try:
                result = await asyncio.wait_for(
                    attempt(item,'telegram',bot,text=lambda row:row['text'],parts=lambda s:[s]),timeout=30)
            except TimeoutError:
                result = DeliveryResult('unknown')
            await asyncio.to_thread(finish,item,result)
