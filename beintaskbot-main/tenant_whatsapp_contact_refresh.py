"""Refresh missing, verified phone aliases for explicitly enabled WeCall sources."""
import asyncio
import json
import os
import re
import uuid

from tenant_connect_direct_identity import canonical_conversation, lock_identities
from tenant_contact_phone import contact_source_revision, fetch_contact
from tenant_platform import TenantPlatformError, _connect
from tenant_whatsapp_native_transport import bind

BATCH_SIZE = 24
INTERVAL_SECONDS = 60
AUDIT_ACTION = 'whatsapp_device_phone_confirmed'


def migrate(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_whatsapp_device_display_phones (
        tenant_id UUID NOT NULL, channel_id UUID NOT NULL, conversation_id TEXT NOT NULL,
        generation TEXT NOT NULL, gateway_id UUID NOT NULL, account_jid TEXT NOT NULL,
        phone TEXT NOT NULL CHECK(phone ~ '^[+][1-9][0-9]{6,14}$'),
        verified_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY(tenant_id,channel_id,conversation_id),
        FOREIGN KEY(tenant_id,channel_id,conversation_id)
          REFERENCES saas_connect_conversations(tenant_id,connect_channel_id,conversation_id) ON DELETE CASCADE)""")


def enabled_sources():
    value = os.environ.get('BEINTASKBOT_NATIVE_CONTACT_SOURCE', '')
    try:
        scopes = set()
        for entry in value.split(','):
            tenant, channel = entry.strip().split(':')
            scopes.add((str(uuid.UUID(tenant)), str(uuid.UUID(channel))))
        return scopes
    except ValueError:
        return set()


def enabled_for(tenant, channel):
    return (str(tenant), str(channel)) in enabled_sources()


def split_conflict_evidence(cur, tenant, channel, lid, phone, *, strict=False):
    """Recognize two separate direct routes with one exact provider pair."""
    pn = phone[1:] + '@s.whatsapp.net'
    legacy = phone[1:] + '@c.us'
    keys = [lid, pn, legacy]
    cur.execute("""WITH phones AS (
        SELECT conversation_id FROM saas_connect_conversations
        WHERE tenant_id=%s::uuid AND connect_channel_id=%s::uuid
          AND conversation_kind IS DISTINCT FROM 'group' AND conversation_id IN (%s,%s)
      ), observations AS (
        SELECT evidence FROM saas_connect_identity_conflicts
        WHERE tenant_id=%s::uuid AND connect_channel_id=%s::uuid AND conversation_id=ANY(%s)
        UNION ALL
        SELECT evidence FROM saas_connect_identity_conflict_events
        WHERE tenant_id=%s::uuid AND connect_channel_id=%s::uuid AND conversation_id=ANY(%s)
      ), facts AS (
        SELECT evidence->'directIdentity'->>'lid'=%s
                 AND evidence->'directIdentity'->>'jid' IN (%s,%s)
                 AND evidence->>'pair_matches_conversation'='true' AS exact_pair,
               evidence->'directIdentity'->>'lid'=''
                 AND evidence->'directIdentity'->>'jid'=''
                 AND evidence->>'pair_matches_conversation'='false' AS no_pair,
               evidence->>'originalConversationId'=ANY(%s)
                 AND evidence->>'canonicalConversationId'=ANY(%s) AS same_routes
        FROM observations
      )
      SELECT EXISTS(SELECT 1 FROM facts WHERE same_routes AND exact_pair)
        AND NOT EXISTS(SELECT 1 FROM facts WHERE (same_routes AND (exact_pair OR (NOT %s AND no_pair))) IS NOT TRUE)
        AND (SELECT count(*) FROM phones)=1
        AND NOT EXISTS(SELECT 1 FROM saas_connect_dialog_links
          WHERE tenant_id=%s::uuid AND channel_id=%s::uuid AND active
            AND (source_id=ANY(%s) OR canonical_id=ANY(%s)))
        AND NOT EXISTS(SELECT 1 FROM saas_connect_direct_identities
          WHERE tenant_id=%s::uuid AND connect_channel_id=%s::uuid
            AND (identity_key=ANY(%s) OR canonical_conversation_id=ANY(%s))
            AND NOT ((identity_key=%s AND canonical_conversation_id=%s)
              OR (identity_key IN (%s,%s) AND canonical_conversation_id IN (SELECT conversation_id FROM phones))))
          AS approved""", (
        tenant, channel, pn, legacy,
        tenant, channel, keys, tenant, channel, keys, lid, pn, legacy, keys, keys, strict,
        tenant, channel, keys, keys,
        tenant, channel, keys, keys, lid, lid, pn, legacy))
    return bool(cur.fetchone()['approved'])


def verified_splits(cur, tenant, routes):
    """Recover exact same-source split evidence without looking up the device."""
    if not routes:
        return {}
    records = [{'channel': channel, 'lid': lid} for channel, lid in sorted(routes)]
    cur.execute("""SELECT to_regclass('saas_connect_identity_conflicts') AS conflicts,
                          to_regclass('saas_connect_identity_conflict_events') AS events,
                          to_regclass('saas_connect_dialog_links') AS links,
                          to_regclass('saas_connect_direct_identities') AS aliases""")
    if not all((cur.fetchone() or {}).values()):
        return {}
    cur.execute("""SELECT r.channel::text AS channel,r.lid,f.evidence#>>'{directIdentity,jid}' AS jid
      FROM jsonb_to_recordset(%s::jsonb) AS r(channel uuid,lid text)
      JOIN saas_connect_identity_conflicts f ON f.tenant_id=%s::uuid
        AND f.connect_channel_id=r.channel AND f.conversation_id=r.lid
      WHERE f.evidence#>>'{directIdentity,lid}'=r.lid
        AND f.evidence->>'pair_matches_conversation'='true'""", (json.dumps(records), tenant))
    facts = {}
    for row in cur.fetchall():
        match = re.fullmatch(r'([1-9][0-9]{6,14})@(?:s\.whatsapp\.net|c\.us)', row['jid'] or '')
        if match:
            phone = '+' + match[1]
            if split_conflict_evidence(cur, tenant, row['channel'], row['lid'], phone, strict=True):
                facts[(row['channel'], row['lid'])] = phone
    return facts


def _binding(cur, tenant, channel):
    try:
        binding = bind(cur, {'tenant_id': tenant, 'channel_id': channel, 'api_key': ''}).get('native')
    except TenantPlatformError:
        return None
    if not binding:
        return None
    cur.execute("""SELECT 1 FROM saas_whatsapp_native_routes r
        JOIN saas_whatsapp_capture_generations g USING (tenant_id,channel_id,generation)
        WHERE r.tenant_id=%s::uuid AND r.channel_id=%s::uuid AND NOT r.paused
          AND g.projection_enabled""", (tenant, channel))
    return binding if cur.fetchone() else None


def candidates(tenant, channel, after):
    if not enabled_for(tenant, channel):
        return None, []
    with _connect() as conn, conn.cursor() as cur:
        from tenant_connect_transport import _schema
        _schema(conn)
        binding = _binding(cur, tenant, channel)
        if not binding:
            return None, []
        cur.execute("""SELECT c.lead_id,c.conversation_id FROM saas_connect_conversations c
          WHERE c.tenant_id=%s::uuid AND c.connect_channel_id=%s::uuid AND c.lead_id>%s
            AND c.conversation_kind IS DISTINCT FROM 'group'
            AND c.conversation_id ~ '^[1-9][0-9]{5,21}@lid$'
            AND (COALESCE(c.phone,'')='' OR EXISTS (SELECT 1 FROM saas_connect_identity_conflicts f
              WHERE (f.tenant_id,f.connect_channel_id,f.conversation_id)=
                    (c.tenant_id,c.connect_channel_id,c.conversation_id)))
            AND NOT EXISTS (SELECT 1 FROM saas_connect_direct_identities i
              WHERE (i.tenant_id,i.connect_channel_id,i.canonical_conversation_id)=
                    (c.tenant_id,c.connect_channel_id,c.conversation_id)
                AND (i.identity_key LIKE '%%@s.whatsapp.net' OR i.identity_key LIKE '%%@c.us'))
            AND NOT EXISTS (SELECT 1 FROM saas_whatsapp_device_display_phones d
              WHERE (d.tenant_id,d.channel_id,d.conversation_id)=
                    (c.tenant_id,c.connect_channel_id,c.conversation_id)
                AND (d.generation,d.gateway_id,d.account_jid)=(%s,%s::uuid,%s))
          ORDER BY c.lead_id LIMIT %s""", (
            tenant, channel, after, binding['scope']['generation'], binding['gateway_id'],
            binding['scope']['account'], BATCH_SIZE))
        return binding, cur.fetchall()


def save_confirmation(tenant, channel, binding, candidate, phone):
    """Reserve free aliases or save a presentation-only phone for separate routes."""
    if not enabled_for(tenant, channel) or not re.fullmatch(r'\+[1-9][0-9]{6,14}', phone):
        return False
    lid = candidate['conversation_id']
    if not re.fullmatch(r'[1-9][0-9]{5,21}@lid', lid):
        return False
    pn = phone[1:] + '@s.whatsapp.net'
    if pn == binding['scope']['account']:
        return False
    keys = [lid, pn, phone[1:] + '@c.us']
    with _connect() as conn, conn.cursor() as cur:
        cur.execute("SET LOCAL lock_timeout='2s'")
        if _binding(cur, tenant, channel) != binding:
            return False
        lock_identities(cur, tenant, channel, keys)
        cur.execute("""SELECT lead_id,conversation_id,phone,conversation_kind
          FROM saas_connect_conversations
          WHERE tenant_id=%s::uuid AND connect_channel_id=%s::uuid AND conversation_id=ANY(%s)
          FOR UPDATE""", (tenant, channel, keys))
        routes = {row['conversation_id']: row for row in cur.fetchall()}
        target = routes.get(lid)
        phone_routes = set(routes) - {lid}
        if (not target or target['lead_id'] != candidate['lead_id']
                or target['conversation_kind'] == 'group' or len(phone_routes) > 1):
            return False
        phone_route = next(iter(phone_routes), '')
        cur.execute("""SELECT identity_key,canonical_conversation_id FROM saas_connect_direct_identities
          WHERE tenant_id=%s::uuid AND connect_channel_id=%s::uuid
            AND (identity_key=ANY(%s) OR canonical_conversation_id=%s)""", (tenant, channel, keys, lid))
        aliases = cur.fetchall()
        if any(row['canonical_conversation_id'] != (lid if row['identity_key'] == lid else phone_route)
               for row in aliases):
            return False
        cur.execute("""SELECT 'conflict' AS reason FROM saas_connect_identity_conflicts
          WHERE tenant_id=%s::uuid AND connect_channel_id=%s::uuid AND conversation_id=ANY(%s)
          UNION ALL SELECT 'link' AS reason FROM saas_connect_dialog_links
          WHERE tenant_id=%s::uuid AND channel_id=%s::uuid AND active
            AND (source_id=ANY(%s) OR canonical_id=ANY(%s))""",
            (tenant, channel, keys, tenant, channel, keys, keys))
        reasons = {row['reason'] for row in cur.fetchall()}
        conflict = 'conflict' in reasons
        if 'link' in reasons:
            return False
        if (target['phone'] and (not conflict or target['phone'].lstrip('+') != phone[1:])
                or conflict and (not phone_route or not split_conflict_evidence(cur, tenant, channel, lid, phone))):
            return False
        if phone_route:
            # The phone route may already be associated with a different LID in CRM.
            cur.execute("""SELECT 1 FROM saas_connect_direct_identities
              WHERE tenant_id=%s::uuid AND connect_channel_id=%s::uuid
                AND canonical_conversation_id=%s AND identity_key LIKE '%%@lid' LIMIT 1""",
                (tenant, channel, phone_route))
            if cur.fetchone():
                return False
            cur.execute("""INSERT INTO saas_whatsapp_device_display_phones AS current
                (tenant_id,channel_id,conversation_id,generation,gateway_id,account_jid,phone)
                VALUES(%s,%s,%s,%s,%s,%s,%s)
              ON CONFLICT(tenant_id,channel_id,conversation_id) DO UPDATE
                SET generation=excluded.generation,gateway_id=excluded.gateway_id,
                    account_jid=excluded.account_jid,verified_at=now()
                WHERE current.phone=excluded.phone AND (current.generation,current.gateway_id,current.account_jid)
                    IS DISTINCT FROM (excluded.generation,excluded.gateway_id,excluded.account_jid)
              RETURNING 1""", (tenant, channel, lid, binding['scope']['generation'], binding['gateway_id'],
                                binding['scope']['account'], phone))
            if not cur.fetchone():
                return False
        else:
            canonical, conflict = canonical_conversation(
                cur, tenant, channel, lid, {'directIdentity': {'jid': pn, 'lid': lid}}, {'kind': 'contact'})
            if conflict or canonical != lid:
                conn.rollback()
                return False
        revision = contact_source_revision(binding['gateway_id'], binding['scope']['account'],
                                           binding['scope']['generation'])
        cur.execute("""INSERT INTO saas_tenant_audit_events(id,tenant_id,action,entity_type,entity_id,payload)
          VALUES(%s,%s,%s,'conversation',%s,%s::jsonb)""", (
            uuid.uuid4(), tenant, AUDIT_ACTION, str(candidate['lead_id']),
            json.dumps({'source': channel, 'generation': binding['scope']['generation'],
                        'source_revision': revision, 'display_only': bool(phone_route),
                        'conflict_display_verified': 'conflict' in reasons})))
        return True


def attach_display_phones(cur, tenant, dialogs):
    channels = {channel for company, channel in enabled_sources() if company == str(tenant)}
    if not channels:
        return
    rows = {(str(row['channel_id']), row['conversation_id']): row for row in dialogs
            if str(row['channel_id']) in channels and row['conversation_id'].endswith('@lid')
            and not row.get('phone')}
    if not rows:
        return
    routes = [{'channel': channel, 'conversation': conversation} for channel, conversation in rows]
    cur.execute("""SELECT d.channel_id::text AS channel,d.conversation_id,d.phone,
        EXISTS(SELECT 1 FROM saas_connect_identity_conflicts f
          WHERE f.tenant_id=d.tenant_id AND f.connect_channel_id=d.channel_id
            AND f.conversation_id IN (d.conversation_id,substring(d.phone from 2)||'@s.whatsapp.net',
                                      substring(d.phone from 2)||'@c.us')) AS has_conflict
        FROM saas_whatsapp_device_display_phones d
        JOIN jsonb_to_recordset(%s::jsonb) AS requested(channel uuid,conversation text)
          ON (d.channel_id,d.conversation_id)=(requested.channel,requested.conversation)
        JOIN saas_whatsapp_native_routes r USING(tenant_id,channel_id,generation)
        JOIN saas_whatsapp_capture_generations g USING(tenant_id,channel_id,generation)
        JOIN saas_browser_call_sources s ON s.tenant_id=g.tenant_id AND s.channel_id=g.channel_id
          AND s.gateway_id=g.gateway_id AND s.account_jid=g.account_jid
        JOIN saas_connect_channels c ON c.tenant_id=g.tenant_id AND c.connect_channel_id=g.channel_id
        WHERE d.tenant_id=%s::uuid
          AND (d.gateway_id,d.account_jid)=(g.gateway_id,g.account_jid)
          AND r.enabled AND NOT r.paused AND g.enabled AND g.projection_enabled AND s.enabled AND c.active""",
        (json.dumps(routes), tenant))
    for fact in cur.fetchall():
        channel, lid, phone = fact['channel'], fact['conversation_id'], fact['phone']
        row = rows[(channel, lid)]
        if (fact['has_conflict'] or row.get('contact_identity_conflict')) and not split_conflict_evidence(
            cur, tenant, channel, lid, phone
        ):
            continue
        row['device_display_phone'] = phone


async def refresh_batch(tenant, channel, after=0, *, slots=None):
    binding, rows = await asyncio.to_thread(candidates, tenant, channel, after)
    slots = slots if slots is not None else asyncio.Semaphore(2)

    async def confirm(candidate):
        async with slots:
            facts = await fetch_contact({**candidate, 'native': binding})
            return await asyncio.to_thread(save_confirmation, tenant, channel, binding,
                                           candidate, facts['phone']) if facts.get('phone') else False

    results = await asyncio.gather(*(confirm(candidate) for candidate in rows), return_exceptions=True)
    failures = sum(isinstance(result, Exception) for result in results)
    cursor = rows[-1]['lead_id'] if len(rows) == BATCH_SIZE else 0
    return cursor, len(rows), sum(result is True for result in results), failures


def install(app, logger):
    scopes = enabled_sources()
    if not scopes:
        return

    async def run(scope, slots):
        after = 0
        while True:
            try:
                after, checked, confirmed, failures = await refresh_batch(*scope, after, slots=slots)
                if confirmed or failures:
                    logger.info('whatsapp_contact_refresh checked=%d confirmed=%d failures=%d',
                                checked, confirmed, failures)
            except Exception:
                logger.warning('whatsapp_contact_refresh_unavailable')
            await asyncio.sleep(INTERVAL_SECONDS)

    async def context(_):
        slots = asyncio.Semaphore(2)
        tasks = [asyncio.create_task(run(scope, slots), name='whatsapp-contact-refresh') for scope in sorted(scopes)]
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    app.cleanup_ctx.append(context)
