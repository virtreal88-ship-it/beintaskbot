"""Frozen before-optimization oracle from main 59765c3f; synthetic tests only."""
import uuid

def _unread_counts(cur,tenant,telegram_id,rows):
    """Initialize at the latest ordinary message, then count inbound messages and Connect missed calls."""
    routes=[]
    for row in rows:
        try:
            route=(str(row.get('provider') or ''),str(row.get('channel_id') or ''),
                   str(row.get('conversation_id') or ''),int(row.get('lead_id')))
            if route[0] not in {'connect','kommo'}:continue
            message_id=row.get('last_message_id')
            if message_id:
                try:message_id=str(uuid.UUID(str(message_id)))
                except (ValueError,TypeError,AttributeError):message_id=None
            routes.append(route)
        except (TypeError,ValueError):
            continue
    if not routes:return 0
    routes=list({tuple(route[:4]):route for route in routes}.values())
    equivalences={}
    cur.execute('''SELECT channel_id::text,canonical_id,canonical_lead,source_id,source_lead
      FROM saas_connect_dialog_links WHERE tenant_id=%s::uuid AND active
        AND channel_id::text=ANY(%s::text[])''',(tenant,list({r[1] for r in routes if r[0]=='connect'})))
    original=set(routes)
    for link in cur.fetchall():
        key=('connect',link['channel_id'],link['canonical_id'],int(link['canonical_lead']))
        if key not in original: continue
        source=('connect',link['channel_id'],link['source_id'],int(link['source_lead']))
        equivalences.setdefault(key,[key]).append(source)
        if source not in routes: routes.append(source)
    cur.execute('''WITH routes(provider,channel_id,conversation_id,lead_id) AS (
        SELECT * FROM unnest(%s::text[],%s::text[],%s::text[],%s::bigint[]))
      INSERT INTO saas_operator_dialog_reads(tenant_id,telegram_id,provider,channel_id,conversation_id,lead_id,last_read_at,last_read_message_id)
      SELECT %s::uuid,%s,r.provider,r.channel_id,r.conversation_id,r.lead_id,
          COALESCE(read_base.created_at,'-infinity'::timestamptz),read_base.id FROM routes r
      LEFT JOIN LATERAL(SELECT m.created_at,m.id FROM saas_crm_messages m
        WHERE m.tenant_id=%s::uuid AND m.kommo_lead_id=r.lead_id
          AND m.channel=CASE WHEN r.provider='connect' THEN 'connect:'||r.channel_id ELSE r.channel_id END
          AND m.direction IN ('incoming','outgoing')
        ORDER BY m.created_at DESC,m.id DESC LIMIT 1) read_base ON TRUE
      ON CONFLICT(tenant_id,telegram_id,provider,channel_id,conversation_id,lead_id) DO NOTHING''',
      ([r[0] for r in routes],[r[1] for r in routes],[r[2] for r in routes],[r[3] for r in routes],tenant,telegram_id,tenant))
    cur.execute('''WITH routes(provider,channel_id,conversation_id,lead_id) AS (
        SELECT * FROM unnest(%s::text[],%s::text[],%s::text[],%s::bigint[])), counts AS (
        SELECT r.provider,r.channel_id,r.conversation_id,r.lead_id,count(m.id)::int AS unread_count
        FROM routes r JOIN saas_operator_dialog_reads rc ON rc.tenant_id=%s::uuid AND rc.telegram_id=%s
          AND rc.provider=r.provider AND rc.channel_id=r.channel_id AND rc.conversation_id=r.conversation_id AND rc.lead_id=r.lead_id
        LEFT JOIN saas_crm_messages m ON m.tenant_id=%s::uuid AND m.kommo_lead_id=r.lead_id
          AND m.channel=CASE WHEN r.provider='connect' THEN 'connect:'||r.channel_id ELSE r.channel_id END
          AND (m.direction='incoming' OR (r.provider='connect' AND m.direction='system' AND m.message_type='call_missed'))
          AND (m.created_at,m.id)>(rc.last_read_at,COALESCE(rc.last_read_message_id,'00000000-0000-0000-0000-000000000000'::uuid))
        GROUP BY r.provider,r.channel_id,r.conversation_id,r.lead_id)
      SELECT provider,channel_id,conversation_id,lead_id,unread_count FROM counts''',
      ([r[0] for r in routes],[r[1] for r in routes],[r[2] for r in routes],[r[3] for r in routes],tenant,telegram_id,tenant))
    counts={}
    for item in cur.fetchall():
        key=(str(item['provider']),str(item['channel_id']),str(item['conversation_id']),int(item['lead_id']))
        counts[key]=int(item['unread_count'] or 0)
    for row in rows:
        try:key=(str(row.get('provider') or ''),str(row.get('channel_id') or ''),str(row.get('conversation_id') or ''),int(row.get('lead_id')))
        except (TypeError,ValueError):continue
        row['unread_count']=sum(counts.get(k,0) for k in equivalences.get(key,[key]))
    return sum(counts.values())
