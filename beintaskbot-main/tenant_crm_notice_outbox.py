"""Claim current recipients, checkpoint before provider I/O, no resend."""
from datetime import datetime, timezone
from urllib.parse import urlencode
from tenant_platform import _connect
from tenant_crm_notice_schema import ensure_schema
from tenant_crm_notice_store import profiles, resource, connection_id, connect_dialog_route, source_eligible
from tenant_crm_notice_policy import eligible, task_route, timestamp
from tenant_policy import TenantPolicy


def key(item: dict) -> tuple:
    return (str(item['tenant_id']), str(item['event_id']), item['recipient_id'], item['channel'], item['endpoint_hash'])


def fresh(event: str, row: dict | None, payload: dict) -> bool:
    if not row or row.get('deleted_at'): return False
    if event.startswith('task_'):
        if row.get('completed') is not False or task_route(row) != payload.get('route'): return False
        if event == 'task_overdue':
            return (timestamp(row.get('due_at')) == timestamp(payload.get('due_at'))
                    and 0 < timestamp(row.get('due_at')) <= datetime.now(timezone.utc).timestamp())
    return True


def _incoming_push_context(row: dict | None) -> dict | None:
    """Build a minimal preview from the exact persisted inbound message row."""
    if not row or row.get('direction') != 'incoming':
        return None
    deal = row.get('deal') or {}
    return {
        'conversation_kind': 'contact',
        'display_name': deal.get('contact_name') or deal.get('name') or row.get('author_name') or '',
        'phone': deal.get('phone') or '',
        'author': row.get('author_name') or '',
        'text': row.get('body') or row.get('text') or '',
        'message_type': row.get('message_type') or '',
    }


def claim(channel: str) -> dict | None:
    if channel not in {'telegram', 'push'}: raise ValueError('Invalid channel')
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            cur.execute("UPDATE saas_crm_notice_deliveries SET status='unknown',updated_at=now() WHERE channel=%s AND status='sending' AND updated_at<now()-interval '5 minutes'", (channel,))
            cur.execute('''SELECT d.*,e.event,e.kind,e.source_key,e.payload,p.subscription,
              p.owner_telegram_id,b.active AS device_active FROM saas_crm_notice_deliveries d
              JOIN saas_crm_notice_events e ON e.tenant_id=d.tenant_id AND e.id=d.event_id
              LEFT JOIN saas_push_devices p ON p.endpoint_hash=d.endpoint_hash AND d.channel='push'
              LEFT JOIN saas_member_push_devices b ON b.tenant_id=d.tenant_id AND b.telegram_id=d.recipient_id
                AND b.endpoint_hash=d.endpoint_hash AND d.channel='push'
              WHERE d.channel=%s AND d.status='pending' AND (e.kind<>'instagram' OR d.updated_at<=now()) ORDER BY d.updated_at,d.event_id
              LIMIT 1 FOR UPDATE OF d SKIP LOCKED''', (channel,))
            item = cur.fetchone()
            if not item:
                conn.commit(); return None
            tenant = str(item['tenant_id'])
            from tenant_dialog_rollout import guard as rollout_guard
            rollout_guard(cur, tenant)
            member = next((m for m in profiles(cur, tenant) if m['telegram_id'] == item['recipient_id']), None)
            if item['kind']=='instagram':
                from tenant_instagram_notices import prepare_push
                prepare_push(cur,member,item)
                conn.commit()
                return item
            row = resource(cur, tenant, item['kind'], item['source_key'])
            target_url=''
            connect_route=None
            connect_route_ok=True
            push_context=None
            if item['event']=='incoming_message' and item['kind']=='message':
                # Use the exact tenant-scoped message row for non-Connect sources.
                # Recipient and source access are rechecked below before context
                # is attached to the push delivery.
                push_context=_incoming_push_context(row)
            if item['event']=='incoming_message' and item['kind']=='message' and str((row or {}).get('channel') or '').startswith('connect:'):
                push_context=None
                connect_route=connect_dialog_route(row or {})
                stored_route=(item.get('payload') or {}).get('connect_dialog')
                connect_route_ok=bool(connect_route and (not stored_route or stored_route==connect_route))
                if connect_route_ok:
                    cur.execute('''SELECT c.conversation_kind,c.display_name,c.manual_display_name,c.contact_name,c.phone FROM saas_connect_conversations c
                      JOIN saas_connect_channels ch ON ch.tenant_id=c.tenant_id AND ch.connect_channel_id=c.connect_channel_id AND ch.active=TRUE
                      JOIN saas_tenant_integrations i ON i.tenant_id=c.tenant_id AND i.provider='connect' AND i.status='connected'
                      WHERE c.tenant_id=%s::uuid AND c.connect_channel_id=%s::uuid
                        AND c.conversation_id=%s AND c.lead_id=%s''',
                      (tenant,connect_route['channel_id'],connect_route['conversation_id'],connect_route['lead_id']))
                    conversation=cur.fetchone()
                    connect_route_ok=bool(conversation)
                if connect_route_ok:
                    target_url='/app?'+urlencode({'view':'dialogs','open_dialog':'1',**connect_route})
                    # Select only the latest persisted *incoming* message from this exact
                    # tenant/channel/conversation. Outgoing echoes, internal notes and
                    # Copilot drafts never become notification content.
                    cur.execute('''SELECT author_name,body,message_type FROM saas_crm_messages
                      WHERE tenant_id=%s::uuid AND kommo_lead_id=%s AND channel=%s
                        AND direction='incoming' AND raw->>'conversationId'=%s
                      ORDER BY happened_at DESC NULLS LAST,created_at DESC,id DESC LIMIT 1''',
                      (tenant,connect_route['lead_id'],'connect:'+connect_route['channel_id'],connect_route['conversation_id']))
                    latest=cur.fetchone()
                    if not latest and (row or {}).get('direction')=='incoming':
                        latest=row
                    if latest and latest.get('direction','incoming')=='incoming':
                        display_name=(conversation or {}).get('manual_display_name') or (conversation or {}).get('contact_name') or (conversation or {}).get('display_name') or ''
                        push_context={'conversation_kind':(conversation or {}).get('conversation_kind') or '',
                          'display_name':display_name,'phone':(conversation or {}).get('phone') or '',
                          'author':latest.get('author_name') or '',
                          'text':latest.get('body') or '', 'message_type':latest.get('message_type') or ''}
            allowed = bool(member and item['payload'].get('connection') == connection_id(cur, tenant)
                           and fresh(item['event'], row, item['payload']) and connect_route_ok
                           and source_eligible(cur,member, item['event'], row, channel))
            if channel == 'push':
                allowed = bool(allowed and item['device_active'] is True and item['subscription'] and item['owner_telegram_id'] == item['recipient_id'])
            cur.execute('''UPDATE saas_crm_notice_deliveries SET status=%s,updated_at=now()
              WHERE tenant_id=%s::uuid AND event_id=%s::uuid AND recipient_id=%s AND channel=%s AND endpoint_hash=%s''',
              ('sending' if allowed else 'skipped', *key(item)))
            if row and member and item['event'].startswith('task_') and not TenantPolicy(member).can_access_deal(row.get('deal')):
                row = {**row, 'deal': None}  # Task-only users do not gain client contact access.
            item.update(send=allowed, resource=row, tenant_name=(member or {}).get('tenant_name', ''),target_url=target_url)
            if allowed and channel=='push' and push_context:
                # Keep notification content's established shape unchanged.
                # The stable event ID only deduplicates this delivery in the
                # service worker; it must not replace another message in chat.
                item['notification_context']=push_context
                item['notification_id']=str(item['event_id'])
        conn.commit()
    return item


def finish(item: dict, status: str, message_id: int | None = None) -> None:
    if status not in {'delivered', 'unknown', 'expired'}: raise ValueError('Invalid result')
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            cur.execute('''UPDATE saas_crm_notice_deliveries SET status=%s,message_id=%s,updated_at=now()
              WHERE tenant_id=%s::uuid AND event_id=%s::uuid AND recipient_id=%s AND channel=%s
                AND endpoint_hash=%s AND status='sending' ''', (status, message_id, *key(item)))
            if status == 'expired' and item['channel'] == 'push':
                cur.execute('''UPDATE saas_member_push_devices SET active=FALSE,updated_at=now()
                  WHERE tenant_id=%s::uuid AND telegram_id=%s AND endpoint_hash=%s''',
                  (str(item['tenant_id']), item['recipient_id'], item['endpoint_hash']))
        conn.commit()


def dispatch_guarded(item, callback):
    """Hold the current dialog grant through provider acceptance, never retry.

    The callback is the already prepared delivery, not a second queue claim.
    This also covers first activation of scoped rights after the claim.
    """
    from tenant_scoped_access import scoped_access_enabled
    from tenant_dialog_lifecycle import enabled as lifecycle_enabled
    if item.get('event') != 'incoming_message':
        return callback()
    from tenant_scoped_access_store import read_access_profile
    tenant, actor = str(item['tenant_id']), int(item['recipient_id'])
    with _connect() as conn:
        with conn.cursor() as cur:
            from tenant_dialog_rollout import guard as rollout_guard
            rollout_guard(cur, tenant)
            if item.get('kind')=='instagram':
                from tenant_instagram_notices import dispatch_push
                return dispatch_push(cur,item,callback)
            # Even legacy dispatch retains the barrier: activation cannot race
            # a notification already admitted before the mode transition.
            if not scoped_access_enabled() and not lifecycle_enabled(cur, tenant):
                return callback()
            current = read_access_profile(cur, tenant, actor, lock=True)
            member = next((m for m in profiles(cur, tenant) if m['telegram_id'] == actor), None) if current else None
            row = resource(cur, tenant, item['kind'], item['source_key'])
            original = item.get('resource') or {}
            allowed = bool(member and row and str(row.get('channel') or '') == str(original.get('channel') or '')
                and row.get('kommo_lead_id') == original.get('kommo_lead_id')
                and item['payload'].get('connection') == connection_id(cur, tenant)
                and fresh(item['event'],row,item['payload'])
                and source_eligible(cur,member,item['event'],row,item['channel']))
            if allowed and str(row.get('channel') or '').startswith('connect:'):
                allowed = bool(connect_dialog_route(row) and connect_dialog_route(row) == connect_dialog_route(original))
            cur.execute('''SELECT status FROM saas_crm_notice_deliveries WHERE tenant_id=%s::uuid
              AND event_id=%s::uuid AND recipient_id=%s AND channel=%s AND endpoint_hash=%s FOR UPDATE''',key(item))
            allowed = allowed and (cur.fetchone() or {}).get('status') == 'sending'
            if not allowed:
                cur.execute('''UPDATE saas_crm_notice_deliveries SET status='skipped',updated_at=now()
                  WHERE tenant_id=%s::uuid AND event_id=%s::uuid AND recipient_id=%s AND channel=%s
                    AND endpoint_hash=%s AND status='sending' ''',key(item))
                conn.commit()
                return None
            if not TenantPolicy(current).can_access_deal((item.get('resource') or {}).get('deal')):
                item['resource'] = {**item['resource'], 'deal':None}
            result = callback()
        conn.commit()
    return result
