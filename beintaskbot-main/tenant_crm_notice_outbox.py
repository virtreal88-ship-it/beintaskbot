"""Claim current recipients, checkpoint before provider I/O, no resend."""
from datetime import datetime, timezone
import uuid
from tenant_platform import _connect
from tenant_crm_notice_schema import ensure_schema
from tenant_crm_notice_store import profiles, resource, connection_id, connect_dialog_route, source_eligible, incoming_route
from tenant_crm_notice_policy import task_route, timestamp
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


def _current_connection(cur, item, row):
    # Native and Connect incoming are independent of the Kommo connection.
    if (item['channel'] == 'push' and item['event'] == 'incoming_message'
            and str((row or {}).get('channel') or '').startswith('connect:')):
        return True
    return item['payload'].get('connection') == connection_id(cur, str(item['tenant_id']))


def _incoming_id(cur, item, row):
    if not row or row.get('direction') != 'incoming' or not row.get('id'):
        return ''
    if datetime.now(timezone.utc).timestamp() - timestamp(item['event_created_at']) > 600:
        return ''
    stored = item['payload'].get('connect_dialog')
    if stored and stored != connect_dialog_route(row):
        return ''
    if not incoming_route(cur, row):
        return ''
    return str(uuid.UUID(str(row['id'])))


def claim(channel: str) -> dict | None:
    if channel not in {'telegram', 'push'}: raise ValueError('Invalid channel')
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            cur.execute("UPDATE saas_crm_notice_deliveries SET status='unknown',updated_at=now() WHERE channel=%s AND status='sending' AND updated_at<now()-interval '5 minutes'", (channel,))
            cur.execute('''SELECT d.*,e.event,e.kind,e.source_key,e.payload,e.created_at AS event_created_at,p.subscription,
              p.owner_telegram_id,b.active AS device_active FROM saas_crm_notice_deliveries d
              JOIN saas_crm_notice_events e ON e.tenant_id=d.tenant_id AND e.id=d.event_id
              LEFT JOIN saas_push_devices p ON p.endpoint_hash=d.endpoint_hash AND d.channel='push'
              LEFT JOIN saas_member_push_devices b ON b.tenant_id=d.tenant_id AND b.telegram_id=d.recipient_id
                AND b.endpoint_hash=d.endpoint_hash AND d.channel='push'
              WHERE d.channel=%s AND d.status='pending' ORDER BY d.updated_at,d.event_id
              LIMIT 1 FOR UPDATE OF d SKIP LOCKED''', (channel,))
            item = cur.fetchone()
            if not item:
                conn.commit(); return None
            tenant = str(item['tenant_id'])
            from tenant_dialog_rollout import guard as rollout_guard
            rollout_guard(cur, tenant)
            member = next((m for m in profiles(cur, tenant) if m['telegram_id'] == item['recipient_id']), None)
            row = resource(cur, tenant, item['kind'], item['source_key'])
            allowed = bool(member and _current_connection(cur, item, row)
                           and fresh(item['event'], row, item['payload'])
                           and source_eligible(cur, member, item['event'], row, channel))
            if channel == 'push':
                allowed = bool(allowed and item['device_active'] is True and item['subscription']
                               and item['owner_telegram_id'] == item['recipient_id'])
                if allowed and item['event'] == 'incoming_message':
                    message_id = _incoming_id(cur, item, row)
                    allowed = bool(message_id)
                    if allowed:
                        item['notification_id'] = message_id
            cur.execute('''UPDATE saas_crm_notice_deliveries SET status=%s,updated_at=now()
              WHERE tenant_id=%s::uuid AND event_id=%s::uuid AND recipient_id=%s AND channel=%s AND endpoint_hash=%s''',
              ('sending' if allowed else 'skipped', *key(item)))
            if row and member and item['event'].startswith('task_') and not TenantPolicy(member).can_access_deal(row.get('deal')):
                row = {**row, 'deal': None}  # Task-only users do not gain client contact access.
            item.update(send=allowed, resource=row, tenant_name=(member or {}).get('tenant_name', ''))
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
                cur.execute("""UPDATE saas_member_push_devices b SET active=FALSE,updated_at=now()
                  FROM saas_push_devices p WHERE b.endpoint_hash=p.endpoint_hash AND b.endpoint_hash=%s
                    AND b.telegram_id=%s AND p.owner_telegram_id=b.telegram_id
                    AND b.active AND p.subscription=%s""",
                  (item['endpoint_hash'], item['recipient_id'], item['subscription']))
        conn.commit()


def dispatch_guarded(item, callback):
    """Hold the current dialog grant through provider acceptance, never retry.

    The callback is the already prepared delivery, not a second queue claim.
    This also covers first activation of scoped rights after the claim.
    """
    if item.get('event') != 'incoming_message':
        return callback()
    from tenant_dialog_lifecycle import enabled as lifecycle_enabled
    from tenant_scoped_access import scoped_access_enabled
    from tenant_scoped_access_store import read_access_profile
    tenant, actor = str(item['tenant_id']), int(item['recipient_id'])
    with _connect() as conn:
        with conn.cursor() as cur:
            from tenant_dialog_rollout import guard as rollout_guard
            rollout_guard(cur, tenant)
            # Preserve the legacy non-Push delivery under its tenant rollout barrier.
            # Push still rechecks the current subscription even in legacy mode.
            if (item.get('channel') != 'push'
                    and not scoped_access_enabled() and not lifecycle_enabled(cur, tenant)):
                return callback()
            current = read_access_profile(cur, tenant, actor, lock=True)
            member = next((m for m in profiles(cur, tenant) if m['telegram_id'] == actor), None) if current else None
            row = resource(cur, tenant, item['kind'], item['source_key'])
            original = item.get('resource') or {}
            allowed = bool(member and row and str(row.get('channel') or '') == str(original.get('channel') or '')
                and row.get('kommo_lead_id') == original.get('kommo_lead_id')
                and _current_connection(cur, item, row)
                and fresh(item['event'],row,item['payload'])
                and source_eligible(cur,member,item['event'],row,item['channel']))
            if allowed and str(row.get('channel') or '').startswith('connect:'):
                allowed = bool(connect_dialog_route(row) and connect_dialog_route(row) == connect_dialog_route(original))
            if allowed and item['channel'] == 'push':
                allowed = bool(_incoming_id(cur, item, row))
                cur.execute("""SELECT 1 FROM saas_member_push_devices b JOIN saas_push_devices p USING(endpoint_hash)
                    WHERE b.tenant_id=%s::uuid AND b.telegram_id=%s AND b.endpoint_hash=%s AND b.active
                      AND p.owner_telegram_id=b.telegram_id AND p.subscription=%s""",
                    (tenant, actor, item['endpoint_hash'], item['subscription']))
                allowed = allowed and bool(cur.fetchone())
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
