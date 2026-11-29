"""Read-only union of exact WhatsApp group routes. Never grants send authority."""
import re

from tenant_ai_group_coordination import group_jid


# Shared event identity for the history and the unread projection.
_EVENT_IDENTITIES = ''', base AS (
      SELECT m.*,
        CASE WHEN m.raw->>'conversationId'=m.conversation_id
          AND m.raw->>'channelId'=m.source_channel_id
          AND m.raw->>'externalMessageId' ~ '^[A-Za-z0-9_-]{5,200}$'
          AND m.verified_participant ~ '^[0-9]{5,22}@(s[.]whatsapp[.]net|lid)$'
          THEN m.raw->>'externalMessageId' END AS provider_event
      FROM source_rows m
    ), pairs AS (
      SELECT DISTINCT conversation_id,provider_event,message_type,
        raw#>>'{participantIdentity,lid}' AS lid,raw#>>'{participantIdentity,jid}' AS jid
      FROM base WHERE provider_event IS NOT NULL
        AND raw#>>'{participantIdentity,lid}' ~ '^[0-9]{5,22}@lid$'
        AND raw#>>'{participantIdentity,jid}' ~ '^[0-9]{5,22}@s[.]whatsapp[.]net$'
        AND raw->>'participantJid' IN (raw#>>'{participantIdentity,lid}',raw#>>'{participantIdentity,jid}')
      UNION
      SELECT conversation_id,provider_event,message_type,
        CASE WHEN verified_participant LIKE '%%@lid' THEN verified_participant ELSE raw->>'participantAlt' END,
        CASE WHEN verified_participant LIKE '%%@lid' THEN raw->>'participantAlt' ELSE verified_participant END
      FROM base WHERE provider_event IS NOT NULL AND raw->>'transport'='beintaskbot_whatsapp'
        AND direction='incoming' AND raw->'fromMe'='false'::jsonb
        AND ((verified_participant LIKE '%%@lid' AND raw->>'participantAlt' ~ '^[0-9]{5,22}@s[.]whatsapp[.]net$')
          OR (verified_participant LIKE '%%@s.whatsapp.net' AND raw->>'participantAlt' ~ '^[0-9]{5,22}@lid$'))
    ), verified AS (
      SELECT p.* FROM pairs p WHERE NOT EXISTS (
        SELECT 1 FROM pairs q WHERE q.conversation_id=p.conversation_id AND q.provider_event=p.provider_event AND q.message_type=p.message_type
          AND ((q.lid=p.lid AND q.jid<>p.jid) OR (q.jid=p.jid AND q.lid<>p.lid)))
    ), scoped AS (
      SELECT b.*,CASE WHEN provider_event IS NULL THEN 'row:'||b.id::text
        ELSE 'event:'||provider_event||':'||COALESCE((
          SELECT v.jid FROM verified v WHERE v.conversation_id=b.conversation_id AND v.provider_event=b.provider_event AND v.message_type=b.message_type
            AND v.lid=b.verified_participant),b.verified_participant)||':'||b.message_type END AS event_identity
      FROM base b
    )'''


_PHONE_JID = re.compile(r'([1-9][0-9]{7,14})(?::[0-9]+)?@(?:s[.]whatsapp[.]net|c[.]us)', re.I)
_LID = re.compile(r'[0-9]{5,22}@lid', re.I)


def _address(value):
    if not isinstance(value, str):
        return ''
    phone = _PHONE_JID.fullmatch(value)
    if phone:
        return '+' + phone[1]
    return value.lower() if _LID.fullmatch(value) else ''


def _participant_evidence(raw):
    primary = _address(raw.get('participantJid'))
    legacy = _address(raw.get('participantAlt') or raw.get('senderJid')) if not raw.get('participantJid') else ''
    addresses = {primary, legacy, _address(raw.get('participantAlt'))} - {''}
    conflict = raw.get('participantIdentityConflict') is True or raw.get('conversationIdentityConflict') is True
    pair = raw.get('participantIdentity')
    if isinstance(pair, dict):
        lid, phone = _address(pair.get('lid')), _address(pair.get('jid'))
        if lid.endswith('@lid') and phone.startswith('+'):
            if primary in {lid, phone}:
                addresses.update((lid, phone))
            elif primary:
                conflict = True
    return addresses, conflict


def participant_phone(raw, *, channel, conversation, event_identity=None, copies=()):
    """Project one incoming author's phone from saved, visible event evidence."""
    if (not isinstance(raw, dict) or (raw.get('fromMe') is not None and raw.get('fromMe') is not False)
            or (channel and raw.get('channelId') not in (None, '', channel))
            or (conversation and raw.get('conversationId') not in (None, '', conversation))):
        return ''
    addresses, conflict = _participant_evidence(raw)
    if not addresses or conflict:
        return ''

    evidence = [(copy['event_identity'], *_participant_evidence(copy)) for copy in copies]
    confirmed = set(addresses)
    for event, copy_addresses, _ in evidence:
        if event == event_identity and not addresses.isdisjoint(copy_addresses):
            confirmed.update(copy_addresses)

    # A contradiction can split the deduplication partitions. Use related
    # evidence from those rows only to veto a number.
    consistent = set(confirmed)
    for _, copy_addresses, conflict in evidence:
        if not confirmed.isdisjoint(copy_addresses):
            if conflict:
                return ''
            consistent.update(copy_addresses)
    phones = {address for address in consistent if address.startswith('+')}
    lids = consistent - phones
    if len(phones) == 1 and len(lids) <= 1:
        return next(iter(phones & confirmed), '')
    return ''


# Read identity evidence for the current page from the already authorized routes.
_PAGE_PARTICIPANT_EVIDENCE = ''', page_events AS (
      SELECT DISTINCT provider_event,message_type FROM page_rows
      WHERE direction='incoming' AND provider_event IS NOT NULL
    ), evidence AS (
      SELECT s.provider_event,s.message_type,jsonb_agg(jsonb_build_object(
        'event_identity',s.event_identity,'participantJid',s.raw->'participantJid',
        'participantAlt',s.raw->'participantAlt','participantIdentity',s.raw->'participantIdentity',
        'participantIdentityConflict',s.raw->'participantIdentityConflict',
        'conversationIdentityConflict',s.raw->'conversationIdentityConflict')) AS participant_copies
      FROM scoped s JOIN page_events e USING (provider_event,message_type)
      WHERE s.direction='incoming' AND jsonb_typeof(s.raw->'externalMessageId')='string'
        AND (s.raw->>'fromMe' IS NULL OR s.raw->'fromMe'='false'::jsonb)
      GROUP BY s.provider_event,s.message_type
    )
    SELECT p.*,e.participant_copies FROM page_rows p LEFT JOIN evidence e
      ON (e.provider_event,e.message_type)=(p.provider_event,p.message_type)
        AND jsonb_typeof(p.raw->'externalMessageId')='string'
    ORDER BY p.sort_at DESC,p.id DESC'''


def page(cur, tenant, conversation, *, before=None, limit=51, through=None, channel_ids=None, selected_row_id=None,
         transcript_only=False, include_participant_phones=False):
    if not group_jid(conversation):
        return []
    # Only signed, route-consistent provider IDs AND exact participant identities
    # prove a duplicate. Event-scoped provider alias pairs may equate LID/phone JID.
    # Conflicting or missing alias evidence never joins different identities.
    # Prefer an outbound representative to preserve company authorship/media route.
    selected_clause=('event_identity=(SELECT event_identity FROM scoped WHERE id=%s::uuid) AND ' if selected_row_id else '')
    cur.execute("""SELECT to_regclass('saas_whatsapp_capture_generations') IS NOT NULL
      AND to_regclass('saas_whatsapp_native_inbox') IS NOT NULL AS ready""")
    has_native_history = cur.fetchone()['ready']
    # Old native send receipts lack participantJid. Only recover the sender
    # when the source has used one account across its capture generations.
    accounts = '''SELECT channel_id,min(account_jid) AS jid FROM saas_whatsapp_capture_generations
      WHERE tenant_id=%s::uuid GROUP BY channel_id HAVING count(DISTINCT account_jid)=1''' if has_native_history else (
        'SELECT NULL::uuid AS channel_id,NULL::text AS jid WHERE FALSE')
    # Group media receipts can identify the exact sending generation.
    media_account = '''(SELECT min(g.account_jid)
      FROM saas_whatsapp_native_inbox i JOIN saas_whatsapp_capture_generations g USING (tenant_id,channel_id,generation)
      WHERE i.tenant_id=m.tenant_id AND i.channel_id=c.connect_channel_id AND i.event_id=m.raw->>'nativeEventId'
      HAVING count(DISTINCT g.account_jid)=1)''' if has_native_history else 'NULL::text'
    cur.execute('''WITH accounts AS ('''+accounts+'''), source_rows AS (
      SELECT m.*,c.connect_channel_id::text AS source_channel_id,c.lead_id AS source_lead_id,
        ch.name AS source_channel_name,c.conversation_id,
        COALESCE(m.happened_at,m.created_at) AS sort_at,
        CASE WHEN m.raw->>'participantJid' ~ '^[0-9]{5,22}@(s[.]whatsapp[.]net|lid)$' THEN m.raw->>'participantJid'
          WHEN COALESCE(m.raw->>'participantJid','')='' AND m.direction='outgoing' AND m.raw->'fromMe'='true'::jsonb
          THEN CASE WHEN m.raw->'_crm_native_send_receipt'='true'::jsonb THEN accounts.jid
            WHEN m.raw->'_crm_group_send_receipt'='true'::jsonb AND m.raw->>'nativeEventId' ~ '^[0-9a-f]{64}$'
            THEN '''+media_account+''' END END AS verified_participant
      FROM saas_connect_conversations c
      JOIN saas_connect_channels ch ON ch.tenant_id=c.tenant_id AND ch.connect_channel_id=c.connect_channel_id
      JOIN saas_crm_messages m ON m.tenant_id=c.tenant_id AND m.kommo_lead_id=c.lead_id
        AND m.channel='connect:'||c.connect_channel_id::text
      LEFT JOIN accounts ON accounts.channel_id=c.connect_channel_id
      WHERE c.tenant_id=%s::uuid AND c.conversation_id=%s
        AND (%s::uuid[] IS NULL OR c.connect_channel_id=ANY(%s::uuid[]))
        AND (%s::timestamptz IS NULL OR COALESCE(m.happened_at,m.created_at)<=%s::timestamptz)
        AND (NOT %s OR m.direction IN ('incoming','outgoing'))
    )'''+_EVENT_IDENTITIES+''', ranked AS (
      SELECT scoped.*,row_number() OVER(PARTITION BY event_identity ORDER BY (direction='outgoing') DESC,created_at,id) AS copy_rank,
        jsonb_agg(jsonb_build_object('channel_id',source_channel_id,'channel_name',source_channel_name,
          'lead_id',source_lead_id,'external_id',external_id,'direction',direction,'author_name',author_name))
          OVER(PARTITION BY event_identity ORDER BY created_at,id
            ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING) AS sources
      FROM scoped
    ), canonical AS (SELECT * FROM ranked WHERE copy_rank=1), page_rows AS (
    SELECT * FROM canonical WHERE '''+selected_clause+'''(%s::uuid IS NULL OR (sort_at,id)<(
      SELECT x.sort_at,x.id FROM canonical x JOIN scoped anchor ON anchor.event_identity=x.event_identity
      WHERE anchor.id=%s::uuid))
    ORDER BY sort_at DESC,id DESC LIMIT %s)'''+(_PAGE_PARTICIPANT_EVIDENCE if include_participant_phones else
        ' SELECT * FROM page_rows ORDER BY sort_at DESC,id DESC'),
    (*((tenant,) if has_native_history else ()),tenant,conversation,channel_ids,channel_ids,through,through,
     transcript_only,*((selected_row_id,) if selected_row_id else ()),before,before,min(max(int(limit),1),81)))
    fields={'id','external_id','direction','channel','author_name','body','message_type','media_url',
            'happened_at','created_at','raw','source_channel_id','source_channel_name','source_lead_id','sources'}
    messages = []
    for row in cur.fetchall():
        message = {key:value for key,value in dict(row).items() if key in fields}
        if include_participant_phones and row['direction'] == 'incoming':
            message['_participant_phone'] = participant_phone(
                row['raw'], channel=row['source_channel_id'], conversation=conversation,
                event_identity=row['event_identity'], copies=row['participant_copies'] or ())
        messages.append(message)
    return messages


def unread_counts(cur, tenant, actor, rows):
    """Count distinct incoming events over already-authorized source cursors."""
    routes = {(r['channel_id'],r['conversation_id'],int(r['lead_id'])) for r in rows}
    if not routes or not any(r.get('unread_count') for r in rows):
        return {}
    channels, groups, leads = zip(*routes)
    cur.execute("""WITH routes(channel_id,conversation_id,lead_id) AS (
      SELECT * FROM unnest(%s::text[],%s::text[],%s::bigint[])
    ), cursors AS MATERIALIZED (
      SELECT routes.*, rc.last_read_at,
        COALESCE(rc.last_read_message_id,'00000000-0000-0000-0000-000000000000'::uuid) AS last_read_id
      FROM routes JOIN saas_operator_dialog_reads rc USING(channel_id,conversation_id,lead_id)
      WHERE rc.tenant_id=%s::uuid AND rc.telegram_id=%s AND rc.provider='connect'
    ), unread AS MATERIALIZED (
      SELECT r.conversation_id,m.id,m.raw->>'externalMessageId' AS provider_id
      FROM cursors r JOIN saas_crm_messages m ON m.tenant_id=%s::uuid
       AND m.kommo_lead_id=r.lead_id AND m.channel='connect:'||r.channel_id
      WHERE (m.direction='incoming' OR (m.direction='system' AND m.message_type='call_missed'))
        AND (m.created_at,m.id)>(r.last_read_at,r.last_read_id)
    ), provider_ids AS MATERIALIZED (
      SELECT DISTINCT conversation_id,provider_id FROM unread WHERE provider_id IS NOT NULL
    ), source_rows AS (
      SELECT m.id,m.raw,m.direction,m.message_type,r.conversation_id,r.channel_id AS source_channel_id,
        m.raw->>'participantJid' AS verified_participant,(u.id IS NOT NULL) AS unread_copy
      FROM cursors r JOIN saas_crm_messages m ON m.tenant_id=%s::uuid
        AND m.kommo_lead_id=r.lead_id AND m.channel='connect:'||r.channel_id
      LEFT JOIN unread u ON u.id=m.id
      LEFT JOIN provider_ids p ON p.conversation_id=r.conversation_id AND p.provider_id=m.raw->>'externalMessageId'
      WHERE (m.direction='incoming' OR (m.direction='system' AND m.message_type='call_missed'))
        AND (u.id IS NOT NULL OR p.provider_id IS NOT NULL)
    )"""+_EVENT_IDENTITIES+"""
      SELECT conversation_id,count(*)::int AS unread_count FROM (
        SELECT conversation_id,event_identity FROM scoped GROUP BY conversation_id,event_identity
        HAVING bool_and(unread_copy)
      ) unread_events GROUP BY conversation_id""",(list(channels),list(groups),list(leads),tenant,actor,tenant,tenant))
    return {r['conversation_id']:r['unread_count'] for r in cur.fetchall()}


def read_targets(cur, tenant, conversation, messages):
    """Capture read cursors only for the physical copies on this history page."""
    routes = {(s['channel_id'],s['lead_id'],s['external_id'])
              for m in messages for s in m['sources']
              if s['direction'] in {'incoming','outgoing'} and s['external_id']}
    if not routes:
        return []
    channels, leads, external = zip(*routes)
    cur.execute("""SELECT DISTINCT ON (r.channel_id) r.channel_id,r.lead_id,%s AS conversation_id,
      m.id::text AS message_id,'connect' AS provider
      FROM unnest(%s::text[],%s::bigint[],%s::text[]) r(channel_id,lead_id,external_id)
      JOIN saas_crm_messages m ON m.tenant_id=%s::uuid AND m.kommo_lead_id=r.lead_id
        AND m.channel='connect:'||r.channel_id AND m.external_id=r.external_id
      ORDER BY r.channel_id,m.created_at DESC,m.id DESC""",
      (conversation,list(channels),list(leads),list(external),tenant))
    return [dict(row) for row in cur.fetchall()]
