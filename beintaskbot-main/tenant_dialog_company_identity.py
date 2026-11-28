"""Company grouping uses exact provider or explicitly saved dialogue phone proof."""
import hashlib
import json

from tenant_connect_phone_evidence import normalize_phone, normalize_phone_jid


def route_subject(route):
    return 'route:' + hashlib.sha256(json.dumps(route, separators=(',', ':')).encode()).hexdigest()


def phone_subject(phone):
    return 'phone:' + hashlib.sha256(phone.encode('ascii')).hexdigest()


def route_arrays(routes):
    providers, leads, channels, conversations = zip(*routes)
    return list(providers), list(leads), list(channels), list(conversations)


_ROUTE_CTE = """WITH routes(provider,lead_id,channel_id,conversation_id) AS (
    SELECT * FROM unnest(%s::text[],%s::bigint[],%s::text[],%s::text[])
)"""


def proven_phones(cur, tenant, routes):
    """Verify all candidate routes together. A LID, display phone or participant is not evidence."""
    cur.execute(_ROUTE_CTE + """
      SELECT r.provider,r.lead_id,r.channel_id,r.conversation_id,
             s.customer_phone AS confirmed, aliases.keys AS aliases
      FROM routes r
      LEFT JOIN saas_connect_conversations c ON r.provider='connect' AND c.tenant_id=%s::uuid
        AND c.lead_id=r.lead_id AND c.connect_channel_id::text=r.channel_id
        AND c.conversation_id=r.conversation_id
      LEFT JOIN saas_crm_native_dialog_contacts s ON s.tenant_id=%s::uuid
        AND (s.provider,s.lead_id,s.channel_id,s.conversation_id)=
            (r.provider,r.lead_id,r.channel_id,r.conversation_id)
        AND EXISTS (SELECT 1 FROM saas_crm_native_contacts contact
                    WHERE contact.tenant_id=s.tenant_id AND contact.id=s.contact_id
                      AND contact.archived_at IS NULL)
      LEFT JOIN LATERAL (
        SELECT array_agg(a.identity_key) AS keys FROM saas_connect_direct_identities a
        WHERE a.tenant_id=c.tenant_id AND a.connect_channel_id=c.connect_channel_id
          AND a.canonical_conversation_id=c.conversation_id
      ) aliases ON c.lead_id IS NOT NULL
      WHERE split_part(lower(r.conversation_id),'@',2) NOT IN ('g.us','broadcast','newsletter')
        AND (
        (r.provider='kommo' AND s.contact_id IS NOT NULL AND EXISTS (
            SELECT 1 FROM saas_crm_deals d WHERE d.tenant_id=s.tenant_id
              AND d.kommo_lead_id=r.lead_id AND d.deleted_at IS NULL))
        OR (c.lead_id IS NOT NULL AND lower(c.conversation_kind)<>'group'
          AND NOT EXISTS (
            SELECT 1 FROM saas_connect_identity_conflicts f
            WHERE f.tenant_id=c.tenant_id AND f.connect_channel_id=c.connect_channel_id
              AND (f.conversation_id=c.conversation_id OR f.conversation_id=ANY(aliases.keys)))
          AND NOT EXISTS (
            SELECT 1 FROM saas_connect_dialog_links dl
            WHERE dl.tenant_id=c.tenant_id AND dl.channel_id=c.connect_channel_id
              AND dl.source_id=c.conversation_id AND dl.active)
          AND NOT EXISTS (
            SELECT 1 FROM saas_crm_messages m
            WHERE m.tenant_id=c.tenant_id AND m.kommo_lead_id=c.lead_id
              AND m.channel='connect:'||c.connect_channel_id::text
              AND m.raw->>'conversationIdentityConflict'='true')))
    """, (*route_arrays(routes), tenant, tenant))
    proved = {}
    for row in cur.fetchall():
        route = (row['provider'], row['lead_id'], row['channel_id'], row['conversation_id'])
        numbers = {normalize_phone_jid(jid) for jid in (row['aliases'] or ())}
        if row['provider'] == 'connect':
            numbers.add(normalize_phone_jid(row['conversation_id']))
        confirmed = row['confirmed']
        # save_contact persists an explicitly confirmed, normalized international number.
        if isinstance(confirmed, str) and confirmed.startswith('+'):
            numbers.add(normalize_phone(confirmed))
        numbers.discard('')
        if len(numbers) == 1:
            proved[route] = numbers.pop()
    return proved


def same_phone_routes(cur, tenant, route, phone):
    if not phone:
        return [route]
    # Start from the exact phone indexes. Verify candidates again before admitting
    # their bindings, including the other aliases of each candidate's route.
    cur.execute("""
      SELECT 'connect' AS provider,c.lead_id,c.connect_channel_id::text AS channel_id,c.conversation_id
      FROM saas_connect_direct_identities a JOIN saas_connect_conversations c
        ON c.tenant_id=a.tenant_id AND c.connect_channel_id=a.connect_channel_id
          AND c.conversation_id=a.canonical_conversation_id
      WHERE a.tenant_id=%s::uuid
        AND regexp_replace(split_part(a.identity_key,'@',1),'[^0-9]','','g')=%s
        AND split_part(a.identity_key,'@',2) IN ('s.whatsapp.net','c.us')
      UNION
      SELECT 'connect',c.lead_id,c.connect_channel_id::text,c.conversation_id
      FROM saas_connect_channels ch JOIN saas_connect_conversations c
        ON c.tenant_id=ch.tenant_id AND c.connect_channel_id=ch.connect_channel_id
          AND c.conversation_id=ANY(%s::text[])
      WHERE ch.tenant_id=%s::uuid
      UNION
      SELECT s.provider,s.lead_id,s.channel_id,s.conversation_id
      FROM saas_crm_native_dialog_contacts s WHERE s.tenant_id=%s::uuid
        AND regexp_replace(s.customer_phone,'[^0-9]','','g')=%s
    """, (tenant, phone, [phone + '@s.whatsapp.net', phone + '@c.us'], tenant, tenant, phone))
    candidates = {route}
    candidates.update((r['provider'], r['lead_id'], r['channel_id'], r['conversation_id'])
                      for r in cur.fetchall())
    return [candidate for candidate, verified in proven_phones(cur, tenant, sorted(candidates)).items()
            if verified == phone]
