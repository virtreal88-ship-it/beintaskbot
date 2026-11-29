"""Take a case-local snapshot of the exact, tenant-scoped WhatsApp route."""

# Never use c.phone: it can be an imported label rather than provider evidence.
_PROJECTION = r"""
SELECT COALESCE(name.label,'') AS name,COALESCE(phone.value,'') AS phone
FROM saas_connect_conversations c
LEFT JOIN LATERAL (
  SELECT btrim(label) AS label
  FROM unnest(CASE WHEN c.conversation_kind='group' OR right(c.conversation_id,5)='@g.us'
    THEN ARRAY[c.manual_display_name,c.display_name,c.contact_name]
    ELSE ARRAY[c.manual_display_name,c.contact_name,c.display_name] END)
    WITH ORDINALITY AS candidate(label,rank)
  WHERE btrim(label)<>'' AND btrim(label) !~* '@(s[.]whatsapp[.]net|c[.]us|lid|g[.]us)$'
    AND btrim(label) NOT IN (c.conversation_id,split_part(c.conversation_id,'@',1))
    AND btrim(label) !~ '^\+?[[:digit:][:space:]().-]+$'
  ORDER BY rank LIMIT 1
) name ON TRUE
LEFT JOIN LATERAL (
  SELECT '+'||min(digits) AS value
  FROM (
    SELECT split_part(c.conversation_id,'@',1) AS digits
      WHERE c.conversation_id ~ '^[1-9][0-9]{6,14}@(s[.]whatsapp[.]net|c[.]us)$'
    UNION
    SELECT split_part(i.identity_key,'@',1)
    FROM saas_connect_direct_identities i
    WHERE i.tenant_id=c.tenant_id AND i.connect_channel_id=c.connect_channel_id
      AND i.canonical_conversation_id=c.conversation_id
      AND i.identity_key ~ '^[1-9][0-9]{6,14}@(s[.]whatsapp[.]net|c[.]us)$'
  ) candidates
  HAVING count(*)=1
) phone ON c.conversation_kind<>'group'
  AND right(c.conversation_id,5)<>'@g.us'
  AND NOT EXISTS (
    SELECT 1 FROM saas_connect_identity_conflicts z
    WHERE z.tenant_id=c.tenant_id AND z.connect_channel_id=c.connect_channel_id
      AND z.conversation_id=c.conversation_id)
WHERE (c.tenant_id,c.connect_channel_id,c.conversation_id)=(route.tenant_id,route.channel_id,route.conversation_id)
"""


def snapshot(cur, tenant, channel, conversation):
    cur.execute("""
      SELECT saved.name,saved.phone
      FROM (VALUES (%s::uuid,%s::uuid,%s::text)) route(tenant_id,channel_id,conversation_id)
      CROSS JOIN LATERAL (""" + _PROJECTION + """) saved
    """, (tenant, channel, conversation))
    row = cur.fetchone()
    return (row['name'], row['phone']) if row else ('', '')


def backfill(cur):
    """Run once in the startup migration transaction, never in a case read."""
    cur.execute("""
      INSERT INTO saas_access_schema_migrations(migration_key)
      VALUES ('support-customer-snapshot-v1') ON CONFLICT DO NOTHING RETURNING migration_key
    """)
    if not cur.fetchone():
        return
    cur.execute("""
      WITH snapshots AS (
        SELECT route.tenant_id,route.id,saved.name,saved.phone
        FROM saas_support_tickets route CROSS JOIN LATERAL (""" + _PROJECTION + """) saved
        WHERE route.deleted_at IS NULL AND (route.customer_display_name='' OR route.customer_phone='')
      )
      UPDATE saas_support_tickets t
      SET customer_display_name=COALESCE(NULLIF(t.customer_display_name,''),s.name),
          customer_phone=COALESCE(NULLIF(t.customer_phone,''),s.phone)
      FROM snapshots s WHERE (t.tenant_id,t.id)=(s.tenant_id,s.id)
        AND ((t.customer_display_name='' AND s.name<>'') OR (t.customer_phone='' AND s.phone<>''))
    """, ())
