"""Compose PostgreSQL CRM authority for the optional TikTok Direct dispatcher.

No scheduler, Gateway calls or storage side effects. On current main the
Gateway owns the only live TikTok acceptance/revision, and the shadow inbox
does not attest complete provider windows. Until authoritative producers are
attached, this adapter declines, including for owners.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from hmac import compare_digest
import json
from zoneinfo import ZoneInfoNotFoundError

from tenant_ai_agent_schedule import is_open
from tenant_linear_policy import TenantLinearError
from tenant_operator_access import access
from tenant_tiktok_source import policy_key, source_access, source_for
from tenant_zernio_dispatch import CurrentSendAccess
from tenant_zernio_outbox import Command


@dataclass(frozen=True)
class Route:
    tenant: str
    source: str
    incarnation: str
    account: str
    conversation: str
    provider_conversation: str
    mapping_receipt: str


@dataclass(frozen=True)
class Work:
    route: Route
    state: str
    operator: int
    revision: int


@dataclass(frozen=True)
class ProviderWindow:
    """Only issue after scoped direct-provider verification of availability and
    complete history since the newest inbound; never from a webhook count.
    No window if account health, Direct capability, order or pages are unknown.
    """
    route: Route
    checked_at: datetime
    inbound_id: str
    inbound_at: datetime
    outgoing_ids: tuple[str, ...]


@dataclass(frozen=True)
class Submission:
    """Immutable server-owned approval; not a user field or mutable draft."""
    route: Route
    request_id: str
    actor: int
    work_revision: int
    payload_sha256: str
    image: bytes | None = None
    ai_state_revision: int | None = None
    ai_job_revision: int | None = None
    ai_job_lease: str | None = None


def _scope(cmd):
    return cmd.tenant, cmd.source, cmd.incarnation, cmd.account, cmd.conversation, cmd.provider_conversation


def _route(cur, cmd):
    cur.execute("""SELECT r.identity_receipt::text
       FROM saas_zernio_tiktok_send_routes r
       JOIN saas_zernio_tiktok_bindings b USING(tenant_id,source_id,incarnation)
       JOIN saas_zernio_tiktok_send_fences f USING(tenant_id,source_id,incarnation)
       WHERE r.tenant_id=%s::uuid AND r.source_id=%s::uuid AND r.incarnation=%s::uuid
         AND b.account_id=%s AND f.account_id=b.account_id AND b.state='active' AND f.state='enabled'
         AND r.conversation_id=%s AND r.provider_conversation_id=%s
       FOR SHARE OF b,f""", _scope(cmd))
    row = cur.fetchone()
    return Route(*_scope(cmd), row['identity_receipt']) if row else None


def _now():
    return datetime.now(timezone.utc)


def _instant(value):
    return isinstance(value, datetime) and value.utcoffset() is not None


def _db_instant(value):
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return None
    return value if _instant(value) else None


def _id(value):
    return isinstance(value, str) and 0 < len(value) <= 256 and all(33 <= ord(c) <= 126 for c in value)


def _quota(cur, route, window, request, now):
    if (not isinstance(window, ProviderWindow) or window.route != route or not _instant(window.checked_at)
            or not now - timedelta(seconds=20) <= window.checked_at <= now
            or not _instant(window.inbound_at) or not window.inbound_at <= window.checked_at
            or not _id(window.inbound_id) or not isinstance(window.outgoing_ids, tuple)
            or len(window.outgoing_ids) >= 10 or not all(map(_id, window.outgoing_ids))
            or len(set(window.outgoing_ids)) != len(window.outgoing_ids)
            or window.inbound_id in window.outgoing_ids):
        return None
    scope = (route.tenant, route.source, route.account, route.provider_conversation)
    cur.execute("""SELECT platform_message_id,sent_at FROM saas_zernio_tiktok_messages
       WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND account_id=%s AND conversation_id=%s
         AND direction='incoming' ORDER BY sent_at DESC,platform_message_id LIMIT 2""", scope)
    newest = cur.fetchall()
    if (not newest or newest[0]['platform_message_id'] != window.inbound_id
            or _db_instant(newest[0]['sent_at']) != window.inbound_at
            or len(newest) > 1 and _db_instant(newest[1]['sent_at']) == window.inbound_at):
        return None
    # Verified snapshot IDs plus any outgoing observations that arrived afterward.
    # Also reserve each unknown/unreflected command conservatively; equal provider
    # timestamps do not establish the order of incoming versus outgoing.
    cur.execute("""SELECT platform_message_id FROM saas_zernio_tiktok_messages
       WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND account_id=%s AND conversation_id=%s
         AND direction='outgoing' AND sent_at>=%s LIMIT 10""", (*scope, window.inbound_at))
    seen = set(window.outgoing_ids) | {row['platform_message_id'] for row in cur.fetchall()}
    if len(seen) >= 10:
        return None
    cur.execute("""SELECT o.provider_message_id FROM saas_zernio_tiktok_outbox o
       LEFT JOIN saas_zernio_tiktok_messages m ON m.tenant_id=o.tenant_id
          AND m.source_id=o.source_id AND m.account_id=o.account_id
          AND m.conversation_id=o.provider_conversation_id
          AND m.platform_message_id=o.provider_message_id AND m.direction='outgoing'
       WHERE o.tenant_id=%s::uuid AND o.source_id=%s::uuid AND o.account_id=%s
         AND o.provider_conversation_id=%s AND o.request_id<>%s::uuid
         AND o.state IN ('dispatching','accepted','unknown')
         AND (m.sent_at IS NULL OR m.sent_at>=%s)
         AND (o.provider_message_id IS NULL OR NOT (o.provider_message_id=ANY(%s::text[])))
       LIMIT 10""", (*scope, request, window.inbound_at, sorted(seen)))
    count = len(seen) + len(cur.fetchall())
    return count if count < 10 else None


def _ai_allowed(cur, cmd, policy, content, window, now):
    from tenant_dialog_access import require_independent_ai

    if not policy.can_use_chat_ai():
        return False
    require_independent_ai(policy)
    cur.execute("""SELECT enabled,emergency_stop FROM saas_ai_agent_settings
       WHERE tenant_id=%s::uuid FOR SHARE""", (cmd.tenant,))
    settings = cur.fetchone()
    if not settings or settings['enabled'] is not True or settings['emergency_stop'] is not False:
        return False
    source_scope = json.dumps([{'provider':'tiktok','channel_id':cmd.source}])
    cur.execute("""SELECT version,schedule FROM saas_ai_agents WHERE tenant_id=%s::uuid AND id=%s::uuid
       AND role='primary' AND enabled AND archived_at IS NULL AND mode='automatic'
       AND (scopes @> %s::jsonb OR scopes @> '[{"provider":"all_channels"}]'::jsonb) FOR SHARE""",
       (cmd.tenant, cmd.agent_ref, source_scope))
    agent = cur.fetchone()
    if not agent or agent['version'] != cmd.agent_version or not is_open(agent['schedule'], now=now):
        return False
    cur.execute("""SELECT revision FROM saas_ai_conversation_state
       WHERE tenant_id=%s::uuid AND provider='tiktok' AND channel_id=%s AND conversation_id=%s
       AND agent_id=%s::uuid AND state='active' AND last_inbound_message_id=%s FOR SHARE""",
       (cmd.tenant, cmd.source, cmd.conversation, cmd.agent_ref, window.inbound_id))
    state = cur.fetchone()
    if (not state or type(content.ai_state_revision) is not int or content.ai_state_revision != state['revision']
            or type(content.ai_job_revision) is not int or content.ai_job_revision <= 0
            or not _id(content.ai_job_lease)):
        return False
    cur.execute("""SELECT j.revision FROM saas_ai_agent_jobs j
       JOIN saas_tenant_webhook_events e ON e.tenant_id=j.tenant_id AND e.fingerprint=j.event_fingerprint
       WHERE j.tenant_id=%s::uuid AND j.provider='tiktok' AND j.agent_id=%s::uuid
         AND j.channel_id=%s AND j.conversation_id=%s AND j.revision=%s
         AND j.lease_token::text=%s AND j.state='processing' AND j.lease_until>clock_timestamp()
         AND e.provider='tiktok' AND e.external_id=%s FOR SHARE OF j,e""",
       (cmd.tenant, cmd.agent_ref, cmd.source, cmd.conversation, content.ai_job_revision,
        content.ai_job_lease, window.inbound_id))
    return bool(cur.fetchone())


def load_authority(*, read_work=None, read_window=None, read_submission=None):
    """Create a `dispatch_lease(load_current=...)` adapter.

    Readers are server-local, bounded, transaction-aware and must lock the
    records protecting their assertions until permit commit. They must not use
    caller fields, browser data, old Gateway snapshots or network IO here.
    read_work(cur, route) returns live, exact generation-bound CRM acceptance.
    read_window(cur, route) returns a freshly staged provider-history receipt.
    read_submission(cur, route, request_id) returns immutable approved content,
    including locally stored uploaded image bytes and actor/route binding.
    """
    def current(cur, command, body):
        if not isinstance(command, Command) or not all(map(callable, (read_work, read_window, read_submission))):
            return None
        try:
            route = _route(cur, command)
            if not route or source_for(command.tenant) != command.source:
                return None
            tenant, actor, _ = access(cur, {'tenant_id':command.tenant,'telegram_id':command.actor}, 'dialogs', 'update')
            # Lock the TikTok-specific ACL row in addition to shared staff ACL.
            cur.execute("""SELECT value FROM saas_tenant_workflow_policies
               WHERE tenant_id=%s::uuid AND policy_key=%s FOR SHARE""", (tenant, policy_key(command.source)))
            cur.fetchone()
            # Re-read after source ACL lock; avoids using a stale employee list
            # when the locking SELECT waited for an overlapping change.
            from tenant_scoped_access_store import read_access_profile
            from tenant_policy import TenantPolicy
            profile = read_access_profile(cur, tenant, actor, lock=True)
            if not profile or not source_access({**profile, 'tenant_id':tenant}, 'update'):
                return None
            policy = TenantPolicy(profile)
            work = read_work(cur, route)
            if (not isinstance(work, Work) or work.route != route or work.state != 'accepted'
                    or type(work.operator) is not int or work.operator != actor
                    or type(work.revision) is not int or work.revision != command.work_revision):
                return None
            content = read_submission(cur, route, command.request_id)
            digest = sha256(json.dumps(body, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()
            if (not isinstance(content, Submission) or content.route != route or content.request_id != command.request_id
                    or type(content.actor) is not int or content.actor != actor
                    or type(content.work_revision) is not int or content.work_revision != work.revision
                    or not isinstance(content.payload_sha256, str) or not compare_digest(content.payload_sha256, digest)
                    or ('image' not in body and content.image is not None)):
                return None
            if 'image' in body:
                if (not isinstance(content.image, bytes) or len(content.image) != body['image']['size']
                        or not compare_digest(sha256(content.image).hexdigest(), body['image']['digest'])):
                    return None
            window = read_window(cur, route)
            now = _now()
            count = _quota(cur, route, window, command.request_id, now)
            if count is None or (command.agent_ref and not _ai_allowed(cur, command, policy, content, window, now)):
                return None
            effective = Command(route.tenant, route.source, route.incarnation, route.account,
                                route.conversation, route.provider_conversation, content.request_id,
                                work.operator, work.revision, command.agent_ref, command.agent_version)
            return CurrentSendAccess(effective, True, True, window.inbound_at, count, content.image)
        except (TenantLinearError, TypeError, ValueError, KeyError, ZoneInfoNotFoundError):
            return None
    return current
