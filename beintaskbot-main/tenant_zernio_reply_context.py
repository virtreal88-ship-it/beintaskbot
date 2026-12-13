"""Bounded, read-only context for an already authorized Zernio Direct turn."""
import asyncio
from datetime import datetime, timezone

from tenant_dialog_greeting import greeting_context
from tenant_zernio_automatic_history import history_union
from tenant_zernio_client import APIError, ProtocolError, _date, _id
from tenant_zernio_dialog_read import _STAFF_BINDING, _STAFF_MESSAGE_PROOF

LIMIT = 16
GREETING_CONTINUITY = (
    " The transcript is chronological: customer means the client, operator means an already sent reply. "
    "Continue the existing conversation. Greet briefly only if the customer explicitly greeted in the "
    "current inbound burst (after the last sent reply) and that greeting has not already been answered. "
    "Do not restart the conversation or ask again for information already supplied. "
    "Use greeting_context.start_index as the zero-based start of that burst, not as a reason to greet."
)


def greeting_evidence(lines):
    normalized = [{'speaker': 'CLIENT' if line['speaker'] == 'customer' else 'EMPLOYEE'} for line in lines]
    return {'greeting_context': greeting_context(normalized)}


def _stamp(value):
    return _date(value) if isinstance(value, str) else value


def local_history(cur, scope, thread):
    """Call only after the exact employee claim or automatic admission check."""
    route = (scope.tenant_id, scope.source_id, scope.account_id)
    binding = (*route, scope.incarnation)
    cur.execute(f"""WITH binding AS ({_STAFF_BINDING})
      SELECT b.activated_at,c.participant_id FROM binding b JOIN saas_zernio_tiktok_conversations c
        USING(tenant_id,source_id,account_id) WHERE c.conversation_id=%s""", (*binding, thread))
    proof = cur.fetchone()
    if not proof or not proof['participant_id']:
        return None
    extra, params, _ = history_union(cur, route, scope.incarnation, thread, include_zernio_alias=True)
    cur.execute(f"""WITH binding AS ({_STAFF_BINDING})
      SELECT * FROM (
        SELECT m.platform_message_id,m.zernio_message_id,m.direction,m.sent_at,m.body,m.sender_id,
               m.quote_id,m.attachments
        FROM saas_zernio_tiktok_messages m JOIN binding b USING(tenant_id,source_id,account_id)
        WHERE m.conversation_id=%s AND {_STAFF_MESSAGE_PROOF}
        {extra}
      ) replies WHERE direction='outgoing' OR sender_id=%s
      ORDER BY sent_at DESC,platform_message_id DESC LIMIT %s""",
        (*binding, thread, *params, proof['participant_id'], LIMIT))
    local=list(cur.fetchall())
    from tenant_zernio_direct_work import EVENTS, KEY, _key
    cur.execute('SELECT to_regclass(%s) IS NOT NULL AS ready',(EVENTS,))
    closed=None
    if cur.fetchone()['ready']:
        cur.execute(f"SELECT created_at FROM {EVENTS} WHERE {KEY} AND action='close' ORDER BY created_at DESC,id DESC LIMIT 1",_key(scope,thread))
        closed=(cur.fetchone() or {}).get('created_at')
    return (_stamp(proof['activated_at']), proof['participant_id'], local, _stamp(closed))


async def provider_page(client, account, thread):
    if client is None or client.account_id != account:
        return None
    try:
        async with asyncio.timeout(4):
            return await client.list_messages(thread, limit=LIMIT)
    except (APIError, ProtocolError, TimeoutError, OSError, ValueError):
        return None


def combine(history, page, account, thread, inbound, *, automatic, now=None):
    """No text from unscoped rows, stale conversations or before the current binding."""
    rows = page.get('messages') if isinstance(page, dict) else None
    if history is None or not isinstance(rows, list) or not 1 <= len(rows) <= LIMIT:
        return None
    activated, participant, local = history[:3]
    closed = history[3] if len(history)>3 else None
    if closed is not None:
        local=[row for row in local if _stamp(row['sent_at'])>closed]
    now = now or datetime.now(timezone.utc)
    anchors = [row for row in local if row['platform_message_id'] == inbound and row['direction'] == 'incoming']
    if len(anchors) != 1:
        return None
    anchor = anchors[0]
    aliases = {inbound, anchor['zernio_message_id']}
    start = _stamp(anchor['sent_at'])
    matched, known, merged = False, set(), []
    try:
        for row in rows:
            if (not isinstance(row, dict) or row.get('accountId') != account or
                    row.get('conversationId') != thread or row.get('platform') != 'tiktok' or
                    row.get('direction') not in {'incoming','outgoing'} or
                    not isinstance(row.get('attachments'), list)):
                return None
            ident = _id(row.get('id'))
            alias = _id(row.get('platformMessageId'), optional=True)
            ids = {ident, alias} - {None}
            stamp = _date(row.get('sentAt'))
            if stamp < activated or (closed is not None and stamp<=closed):
                continue
            if ids & known or stamp > now:
                return None
            outgoing = row['direction'] == 'outgoing'
            if not outgoing and row.get('senderId') != participant:
                return None
            if ids & aliases:
                if outgoing or row.get('isDeleted') is True or bool(row['attachments']) != bool(anchor['attachments']):
                    return None
                if row.get('message') != anchor['body']:
                    return None
                matched = True
                ident, stamp = inbound, start
            elif stamp >= start and (automatic or not outgoing):
                return None
            if ids & {key for old in local if old['direction'] != row['direction']
                      for key in (old['platform_message_id'],old['zernio_message_id'])}:
                return None
            known.update(ids)
            body = row.get('message')
            if body is not None and (not isinstance(body, str) or len(body) > 24000):
                return None
            if row.get('isDeleted') is not True:
                merged.append((stamp, ident, outgoing, body, bool(row['attachments'])))
        if not matched:
            return None
        for row in local:
            ident, stamp = row['platform_message_id'], _stamp(row['sent_at'])
            if {ident,row['zernio_message_id']} & known:
                continue
            outgoing = row['direction'] == 'outgoing'
            if stamp >= start and (automatic or not outgoing):
                return None
            merged.append((stamp, ident, outgoing, row['body'], bool(row['attachments'])))
    except (ProtocolError, TypeError, ValueError, OverflowError):
        return None
    # Identities, not text equality, deduplicate replies. Keep attachment
    # positions as conversational boundaries without downloading any content.
    return [{'message': ident, 'body': body, 'outgoing': outgoing,
             'media_kind': 'unsupported' if media else None}
            for _, ident, outgoing, body, media in sorted(merged, key=lambda item:item[:2])[-LIMIT:]]
