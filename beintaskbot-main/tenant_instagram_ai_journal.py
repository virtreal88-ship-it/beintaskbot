"""Owner-only redacted journal for one verified Instagram conversation."""
from datetime import datetime, timedelta, timezone

from tenant_instagram_work import principal, require_route, route_key
from tenant_linear_policy import TenantLinearError
from tenant_platform_core import _connect

_STATUS = {'queued', 'processing', 'sent', 'skipped', 'unknown'}
_REASONS = {
    'settings_changed': ('agent_configuration_changed', 'company_policy_changed', 'reply_rules_changed'),
    'conversation_changed': ('history_route_changed', 'history_incoming_changed', 'history_scope_mismatch',
                             'dispatch_context_changed', 'source_scope_changed', 'cursor_changed', 'cursor_reset'),
    'staff_control': ('conversation_human_control', 'staff_takeover_or_transfer',
                      'staff_claim_not_resumed', 'incoming_before_resume', 'conversation_ai_paused'),
    'needs_employee': ('customer_handoff',),
    'expired': ('expired', 'incoming_not_fresh', 'gateway_outside_window'),
    'schedule': ('agent_outside_schedule',),
    'limit': ('conversation_reply_limit', 'tenant_daily_limit', 'ai_spend_budget_exhausted'),
    'disabled': ('company_policy_blocks', 'automatic_agent_not_found', 'conversation_agent_unselected'),
    'no_reply': ('model_no_reply', 'agent_no_answer_policy', 'history_latest_not_text_incoming', 'incoming_dismissed'),
    'delivery_unconfirmed': ('gateway_dispatch', 'gateway_rejected', 'gateway_receipt_unknown'),
}
_PUBLIC_REASON = {code: name for name, codes in _REASONS.items() for code in codes}
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def authorize(profile):
    """Avoid external reads for a caller who cannot inspect diagnostics."""
    with _connect() as conn, conn.cursor() as cur:
        _, _, current = principal(cur, profile)
        if current.get('role') != 'owner':
            raise TenantLinearError('dialog_unavailable', 404)


def read(profile, thread, expected_revision, proof):
    """Reconfirm authorization after network I/O; do not mutate route or AI state."""
    with _connect() as conn, conn.cursor() as cur:
        tenant, _, current = principal(cur, profile)
        if current.get('role') != 'owner':
            raise TenantLinearError('dialog_unavailable', 404)
        if proof.get('provider') != 'instagram' or proof.get('thread') != thread:
            raise TenantLinearError('external_route_unproven', 409)
        peer, generation = proof.get('peer'), proof.get('generation')
        key = route_key(current, thread, peer, generation)
        if key[-1] != expected_revision:
            raise TenantLinearError('external_route_changed', 409)
        require_route(cur, current, thread, peer, generation)
        cur.execute("SELECT to_regclass('saas_instagram_automatic_arrivals') IS NOT NULL AS ready")
        arrivals = []
        if cur.fetchone()['ready']:
            cur.execute("""SELECT status,ts_us,model_started_us,
                   to_jsonb(q)->>'stop_reason' AS stop_reason
                FROM saas_instagram_automatic_arrivals q
                WHERE tenant_id=%s AND source_id=%s AND thread=%s
                  AND source_revision=%s AND generation=%s AND peer=%s
                ORDER BY ts_us DESC, seen_us DESC LIMIT 10""",
                (tenant, key[1], thread, key[-1], generation, peer))
            arrivals = [{'kind':'attempt', 'status':row['status'],
                         'at':(_EPOCH+timedelta(microseconds=row['ts_us'])).isoformat(),
                         'model_started':row['model_started_us'] is not None,
                         **({'reason':_PUBLIC_REASON.get(row['stop_reason'],'other')} if row['stop_reason'] else {})}
                        for row in cur.fetchall() if row['status'] in _STATUS and
                        0 < row['ts_us'] < 253402300799000000]
        from tenant_ai_dialog_activity import page
        events = page(cur, tenant, 'instagram', key[1], thread, revision=key[-1]).get('ai_activity_events', [])
        # The shared activity already verifies committed tool outcomes; omit
        # even the internal event and CRM object IDs from this surface.
        activity = [{'kind':row['kind'], 'at':row['at']} for row in events]
        return {'entries': sorted([*arrivals, *activity], key=lambda row: row['at'], reverse=True)[:20]}
