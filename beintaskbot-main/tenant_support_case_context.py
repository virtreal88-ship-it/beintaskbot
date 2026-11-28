"""Read-only, exact-route material scope shared by case UI, consultation and AI.

Callers retain their existing authorization. Public sharing selects its own
explicit subset; it never changes this internal material scope.
"""
import hashlib
import json
from tenant_linear_policy import TenantLinearError, identifier

MEDIA_TYPES = ('image', 'video', 'audio', 'voice', 'document')
SNAPSHOT_LIMIT = 50
_NON_BOUNDARY_EVENTS = ('support-media-picker:%', 'public-case-selection:%',
                        'consultation-attachment-selection:%', 'support-material-picker:%')


def load_scope(cur, tenant, ticket_id, channel_id=None, conversation_id=None):
    ticket_id = identifier(ticket_id)
    from tenant_schema_preflight import ready
    if not ready(cur, {'saas_support_tickets': ['dialog_episode_id','history_started_at','history_frozen_at']}, []):
        raise TenantLinearError('Обновление схемы обращений ещё не завершено.',503)
    cur.execute('''SELECT t.id,t.channel_id::text AS channel_id,t.conversation_id,
        t.history_scope,t.status,t.dialog_episode_id::text AS dialog_episode_id,t.history_started_at,t.history_frozen_at,c.lead_id
      FROM saas_support_tickets t JOIN saas_connect_conversations c
        ON c.tenant_id=t.tenant_id AND c.connect_channel_id=t.channel_id
          AND c.conversation_id=t.conversation_id
      WHERE t.tenant_id=%s::uuid AND t.id=%s::uuid''', (tenant, ticket_id))
    row = cur.fetchone()
    if not row or (channel_id is not None and str(row['channel_id']) != str(channel_id)) or (
            conversation_id is not None and row['conversation_id'] != conversation_id):
        raise TenantLinearError('Обращение недоступно в этом диалоге.', 404)
    kind = row['history_scope']
    if kind == 'legacy':
        # Existing intentional handoff episodes remain bounded. Old attachment
        # and share selections were additions, not requests to hide history.
        cur.execute('''SELECT EXISTS(SELECT 1 FROM saas_support_ticket_messages
          WHERE tenant_id=%s::uuid AND ticket_id=%s::uuid
            AND event_key NOT LIKE %s AND event_key NOT LIKE %s
            AND event_key NOT LIKE %s AND event_key NOT LIKE %s) AS bounded''',
            (tenant, ticket_id, *_NON_BOUNDARY_EVENTS))
        kind = 'selected' if (cur.fetchone() or {}).get('bounded') else 'conversation'
    return {'tenant_id': str(tenant), 'ticket_id': ticket_id,
            'channel_id': str(row['channel_id']), 'conversation_id': row['conversation_id'],
            'lead_id': int(row['lead_id']), 'kind': kind, 'status': row['status'],
            'dialog_episode_id': row.get('dialog_episode_id'),
            'history_started_at': row.get('history_started_at'), 'history_frozen_at': row.get('history_frozen_at')}


def history_projection(cur, scope):
    """Read-only UI/share interval; never infer a missing acceptance timestamp.

    Older tickets keep their saved evidence when no recorded acceptance exists.
    A source timestamp alone is insufficient: rows admitted after ticket creation
    are excluded too, preventing a later sync from expanding the frozen interval.
    """
    if scope.get('dialog_episode_id') and scope.get('history_started_at') and scope.get('history_frozen_at'):
        context={'boundary_status':'accepted_interval','accepted_at':str(scope['history_started_at']),
                 'created_at':str(scope['history_frozen_at']),'fallback':None,'episode_id':scope['dialog_episode_id']}
        # Explicit frozen episode membership is authoritative, including proven
        # aliases and delayed provider timestamps. No whole-dialogue inference.
        return {**scope,'history_end':scope['history_frozen_at'],'history_context':context}
    cur.execute('SELECT created_at FROM saas_support_tickets WHERE tenant_id=%s::uuid AND id=%s::uuid',
                (scope['tenant_id'], scope['ticket_id']))
    created_at = cur.fetchone()['created_at']
    accepted_at = None
    cur.execute("SELECT to_regclass('saas_dialog_episodes') AS ready")
    if (cur.fetchone() or {}).get('ready'):
        cur.execute('''SELECT accepted_at FROM saas_dialog_episodes
          WHERE tenant_id=%s::uuid AND channel_id=%s::uuid AND conversation_id=%s
            AND accepted_at<=%s::timestamptz
            AND (closed_at IS NULL OR closed_at>=%s::timestamptz)
          ORDER BY accepted_at DESC,id DESC LIMIT 2''',
          (scope['tenant_id'], scope['channel_id'], scope['conversation_id'], created_at, created_at))
        candidates = cur.fetchall()
        if len(candidates) == 1:
            accepted_at = candidates[0]['accepted_at']
    context = {'boundary_status': 'accepted_interval' if accepted_at else 'boundary_unknown',
               'accepted_at': str(accepted_at) if accepted_at else None,
               'created_at': str(created_at), 'fallback': None if accepted_at else 'saved_materials'}
    return {**scope,
            'history_start': accepted_at, 'history_end': created_at,
            'history_context': context}


def card_history_projection(cur, scope):
    # This is the employee's live case interval. AI and previously shared
    # evidence continue to use the original, frozen material scope.
    cur.execute('''SELECT created_at,resolved_at,status,now() AS viewed_at
      FROM saas_support_tickets WHERE tenant_id=%s::uuid AND id=%s::uuid AND deleted_at IS NULL''',
      (scope['tenant_id'], scope['ticket_id']))
    row = cur.fetchone()
    if not row:
        raise TenantLinearError('Обращение недоступно.', 404)
    start = scope.get('history_started_at') or row['created_at']
    end = (row['resolved_at'] or row['created_at']) if row['status'] == 'resolved' else row['viewed_at']
    return {**scope, 'kind':'conversation', 'dialog_episode_id':None, 'history_start':start, 'history_end':end,
            'history_context':{'boundary_status':'case_interval','started_at':start.isoformat(),
                               'ended_at':end.isoformat(),'resolved':row['status']=='resolved'}}



def require_card_message(profile, ticket_id, channel_id, conversation_id, lead_id, message_id):
    """Authorize a media row against the same exact interval shown on the card."""
    from tenant_support_access import require
    from tenant_platform_core import _connect
    if not channel_id or not conversation_id:
        raise TenantLinearError('Вложение недоступно в этом обращении.', 403)
    with _connect() as conn, conn.cursor() as cur:
        tenant, _, _ = require(cur, profile, ticket_id)
        scope = card_history_projection(cur, load_scope(cur, tenant, ticket_id, channel_id, conversation_id))
        if str(scope['lead_id']) != str(lead_id):
            raise TenantLinearError('Вложение недоступно в этом обращении.', 403)
        where, args = predicate(scope)
        cur.execute('SELECT 1 FROM saas_crm_messages m WHERE ' + where + ' AND m.id=%s::uuid',
                    (*args, identifier(message_id)))
        if not cur.fetchone():
            raise TenantLinearError('Вложение недоступно в этом обращении.', 403)


def predicate(scope):
    if scope.get('dialog_episode_id'):
        sql = '''m.tenant_id=%s::uuid AND m.channel=%s AND m.direction IN ('incoming','outgoing')'''
        args = [scope['tenant_id'], 'connect:' + scope['channel_id']]
    else:
        sql = '''m.tenant_id=%s::uuid AND m.kommo_lead_id=%s AND m.channel=%s
          AND m.direction IN ('incoming','outgoing')'''
        args = [scope['tenant_id'], scope['lead_id'], 'connect:' + scope['channel_id']]
    interval, interval_args = [], []
    if scope.get('history_start'):
        interval.append('COALESCE(m.happened_at,m.created_at)>=%s::timestamptz')
        interval_args.append(scope['history_start'])
    if scope.get('history_end'):
        # Provider clocks can be ahead of ours. Without a proven acceptance
        # interval, local admission (not the provider timestamp) freezes history.
        if not scope.get('dialog_episode_id') and scope.get('history_start'):
            interval.append('COALESCE(m.happened_at,m.created_at)<=%s::timestamptz')
            interval_args.append(scope['history_end'])
        interval.append('m.created_at<=%s::timestamptz')
        interval_args.append(scope['history_end'])
    if interval:
        bounded = ' AND '.join(interval)
        if not scope.get('dialog_episode_id') and scope['kind'] != 'conversation':
            # Preserve explicit, authorized legacy material additions. They do
            # not redefine the initial episode or admit other later messages.
            # New lifecycle snapshots never use this compatibility exception.
            bounded = '(' + bounded + """ OR EXISTS(SELECT 1 FROM saas_support_ticket_messages am
              WHERE am.tenant_id=m.tenant_id AND am.ticket_id=%s::uuid AND am.message_id=m.id
                AND (am.event_key LIKE 'support-media-picker:%%'
                     OR am.event_key LIKE 'support-material-picker:%%')))"""
            interval_args.append(scope['ticket_id'])
        sql += ' AND (' + bounded + ')'
        args.extend(interval_args)
    if scope['kind'] != 'conversation' or scope.get('dialog_episode_id'):
        sql += ''' AND EXISTS(SELECT 1 FROM saas_support_ticket_messages cm
          WHERE cm.tenant_id=m.tenant_id AND cm.ticket_id=%s::uuid AND cm.message_id=m.id)'''
        args.append(scope['ticket_id'])
    if scope.get('dialog_episode_id'):
        sql += ''' AND EXISTS(SELECT 1 FROM saas_support_ticket_messages em
          WHERE em.tenant_id=m.tenant_id AND em.ticket_id=%s::uuid AND em.message_id=m.id AND em.event_key=%s)'''
        args.extend([scope['ticket_id'],'dialog-episode:'+scope['dialog_episode_id']])
    return sql, args


def freeze_scope(cur, tenant, ticket_id):
    """Pin legacy interpretation before an authorized material addition.

    Readers never backfill. Mutating callers serialize on the ticket so a new
    handoff/followup row cannot redefine an existing full transcript as selected.
    """
    cur.execute('SELECT history_scope FROM saas_support_tickets WHERE tenant_id=%s::uuid AND id=%s::uuid FOR UPDATE',
                (tenant, ticket_id))
    row = cur.fetchone()
    if row and row['history_scope'] == 'legacy':
        scope = load_scope(cur, tenant, ticket_id)
        cur.execute("UPDATE saas_support_tickets SET history_scope=%s WHERE tenant_id=%s::uuid AND id=%s::uuid AND history_scope='legacy'",
                    (scope['kind'], tenant, ticket_id))


def messages(cur, scope, limit=80, before=None):
    """Return the newest bounded page chronologically; never download media."""
    limit = max(1, min(int(limit), 1000))
    where, args = predicate(scope)
    if before:
        cursor_where, cursor_args = predicate(scope)
        where += ''' AND (COALESCE(m.happened_at,m.created_at),m.id)<(
          SELECT COALESCE(m.happened_at,m.created_at),m.id FROM saas_crm_messages m
          WHERE ''' + cursor_where + ' AND m.id=%s::uuid)'
        args.extend([*cursor_args, identifier(before)])
    cur.execute('''SELECT m.id::text AS id,m.external_id,m.direction,m.author_name,m.body,m.message_type,
        COALESCE(m.happened_at,m.created_at) AS happened_at,m.created_at,m.channel,m.raw,m.media_url
      FROM saas_crm_messages m WHERE ''' + where + '''
      ORDER BY COALESCE(m.happened_at,m.created_at) DESC,m.id DESC LIMIT %s''', (*args, limit))
    return list(reversed(cur.fetchall()))


def all_messages(cur, scope):
    """Full bounded case evidence for an immutable share; no message-count cap."""
    where, args = predicate(scope)
    cur.execute('''SELECT m.id::text AS id,m.external_id,m.direction,m.author_name,m.body,m.message_type,
        COALESCE(m.happened_at,m.created_at) AS happened_at,m.created_at,m.channel,m.raw,m.media_url
      FROM saas_crm_messages m WHERE ''' + where + '''
      ORDER BY COALESCE(m.happened_at,m.created_at),m.id''', tuple(args))
    return cur.fetchall()


def metadata(cur, scope):
    where, args = predicate(scope)
    cur.execute('''SELECT count(*) AS message_count,
        count(*) FILTER(WHERE m.message_type IN ('image','audio','voice','video','document')) AS media_count
      FROM saas_crm_messages m WHERE ''' + where, tuple(args))
    counts = cur.fetchone()
    cur.execute('''SELECT m.id,COALESCE(m.happened_at,m.created_at) AS at
      FROM saas_crm_messages m WHERE ''' + where + '''
      ORDER BY COALESCE(m.happened_at,m.created_at),m.id LIMIT 1''', tuple(args))
    first = cur.fetchone()
    cur.execute('''SELECT m.id FROM saas_crm_messages m WHERE ''' + where + '''
      ORDER BY COALESCE(m.happened_at,m.created_at) DESC,m.id DESC LIMIT 1''', tuple(args))
    last = cur.fetchone()
    earlier = False
    if first:
        cur.execute('''SELECT EXISTS(SELECT 1 FROM saas_crm_messages m
          WHERE m.tenant_id=%s::uuid AND m.kommo_lead_id=%s AND m.channel=%s
            AND m.direction IN ('incoming','outgoing')
            AND (COALESCE(m.happened_at,m.created_at),m.id)<(%s::timestamptz,%s::uuid)) AS earlier''',
            (scope['tenant_id'], scope['lead_id'], 'connect:' + scope['channel_id'], first['at'], first['id']))
        earlier = bool((cur.fetchone() or {}).get('earlier'))
    return {'kind': scope['kind'], 'message_count': int(counts['message_count']),
            'media_count': int(counts['media_count']),
            'first_message_id': str(first['id']) if first else None,
            'last_message_id': str(last['id']) if last else None,
            'initial_limit': SNAPSHOT_LIMIT if scope['kind'] == 'snapshot' and not scope.get('dialog_episode_id') else None,
            'has_earlier_source': earlier,
            **({'history_context': scope['history_context']} if scope.get('history_context') else {})}


def summary_messages(cur, scope):
    """Keep the original problem and recent evidence within 80 source rows."""
    recent = messages(cur, scope, limit=60)
    where, args = predicate(scope)
    cur.execute('''SELECT m.id::text AS id,m.external_id,m.direction,m.author_name,m.body,m.message_type,
        COALESCE(m.happened_at,m.created_at) AS happened_at,m.created_at,m.channel,m.raw,m.media_url
      FROM saas_crm_messages m WHERE ''' + where + '''
      ORDER BY COALESCE(m.happened_at,m.created_at),m.id LIMIT 20''', tuple(args))
    oldest = cur.fetchall()
    by_id = {row['id']: row for row in oldest + recent}
    return sorted(by_id.values(), key=lambda row: (str(row['happened_at']), str(row['id'])))


def fingerprint(cur, scope, rows=None):
    """Bind a generated summary to exact consumed rows and case boundaries."""
    from tenant_media_evidence import publication_fingerprint
    rows = summary_messages(cur, scope) if rows is None else rows
    sources = []
    for row in rows:
        source = {key: row.get(key) for key in ('id','external_id','direction','body','message_type','happened_at','raw')}
        # A transcript/visual receipt can arrive without changing CRM body/raw.
        # Bind its exact source/version and saved result in this transaction;
        # this helper never opens media or asks a provider to analyze it.
        source['media_evidence'] = publication_fingerprint(cur, scope['tenant_id'], row)
        sources.append(source)
    value = {'scope': metadata(cur, scope), 'rows': sources}
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def selection(cur, tenant, ticket_id, channel_id, conversation_id, message_ids):
    """Validate a contiguous <=50-message subset of an authorized case route."""
    scope = load_scope(cur, tenant, ticket_id, channel_id, conversation_id)
    return _selection(cur, history_projection(cur, scope), message_ids, 50)


def _selection(cur, scope, message_ids, maximum):
    if not isinstance(message_ids, (list, tuple)) or not 1 <= len(message_ids) <= maximum:
        raise TenantLinearError('Выберите ограниченный фрагмент обращения.', 400)
    keys = [identifier(value) for value in message_ids]
    if len(set(keys)) != len(keys):
        raise TenantLinearError('Сообщения фрагмента повторяются.', 400)
    where, args = predicate(scope)
    cur.execute('''SELECT m.id::text AS id,m.external_id,m.direction,m.author_name,m.body,m.message_type,
        COALESCE(m.happened_at,m.created_at) AS happened_at,m.created_at,m.channel,m.raw,m.media_url,
        COALESCE(m.happened_at,m.created_at) AS ordered_at
      FROM saas_crm_messages m WHERE ''' + where + ''' AND m.id=ANY(%s::uuid[])
      ORDER BY COALESCE(m.happened_at,m.created_at),m.id''', (*args, keys))
    rows = cur.fetchall()
    if len(rows) != len(keys) or [str(row['id']) for row in rows] != keys:
        raise TenantLinearError('Выбранные сообщения недоступны или изменился их порядок.', 409)
    cur.execute('''SELECT m.id FROM saas_crm_messages m WHERE ''' + where + '''
      AND (COALESCE(m.happened_at,m.created_at),m.id)>=(%s::timestamptz,%s::uuid)
      AND (COALESCE(m.happened_at,m.created_at),m.id)<=(%s::timestamptz,%s::uuid)
      ORDER BY COALESCE(m.happened_at,m.created_at),m.id LIMIT %s''',
      (*args, rows[0]['ordered_at'], rows[0]['id'], rows[-1]['ordered_at'], rows[-1]['id'], maximum + 1))
    if [str(row['id']) for row in cur.fetchall()] != keys:
        raise TenantLinearError('Выберите непрерывный фрагмент обращения.', 409)
    return rows
