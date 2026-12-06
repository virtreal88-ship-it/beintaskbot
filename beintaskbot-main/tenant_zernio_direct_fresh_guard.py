"""Unmounted, read-only authority for one approved synthetic TikTok text reply.

No producer for retirement or complete provider history is installed. The
existing HTTPS read projection proves arrivals, not completeness, and Worker
environment checks do not prove an isolated legacy process cannot still send.
Missing evidence always denies. This module cannot activate the outbox or
write a legacy archive receipt for a fresh install.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from hmac import compare_digest
import json

from tenant_linear_policy import TenantLinearError
from tenant_zernio_direct_work import _at, _authorized, _get
from tenant_zernio_client import ProtocolError, ZernioClient
from tenant_zernio_dispatch import CurrentSendAccess, _send_arguments
import tenant_zernio_outbox as outbox
from tenant_zernio_webhook import Receiver, configured_receiver


@dataclass(frozen=True)
class PilotApproval:
    """Server-owned, one synthetic route, request, body, actor and inbound."""
    route: tuple[str, str, str, str, str]
    request_id: str
    actor: int
    work_revision: int
    inbound_id: str
    text_digest: str
    expires_at: datetime
    actor_scope: str = "owner"


@dataclass(frozen=True)
class LegacyRetirement:
    """Only a trusted persisted receipt reader may produce this evidence.

    A future reader must pin it to the current rollout, confirm the legacy
    sender is retired and credentials revoked, and verify its queue drained.
    """
    route_scope: tuple[str, str, str, str]
    deployment_id: str
    checked_at: datetime
    retired: bool
    drained: bool
    revoked: bool


@dataclass(frozen=True)
class CompleteProviderWindow:
    """Trusted exact provider evidence, not a list-page guess or UI input."""
    route: tuple[str, str, str, str, str]
    inbound_id: str
    inbound_at: datetime
    checked_at: datetime
    outbound_ids: tuple[str, ...]
    complete: bool
    direct_available: bool


@dataclass(frozen=True)
class ProviderPilotIdentity:
    """Fresh exact-route observation, not a claim about remaining quota."""
    route: tuple[str, str, str, str, str]
    participant: str
    checked_at: datetime


async def read_pilot_identity(client, route):
    row = await client.get_conversation(route[4])
    if row.get("status") != "active":
        return None
    return ProviderPilotIdentity(route, outbox._id(row.get("participantId")), _now())


def direct_client(session, scope, *, env):
    """Use only the dedicated Messages credential on the exact active receiver.

    A missing dedicated key disables this path. The account/provisioning and
    comment credentials are deliberately never considered for Direct.
    Creating this client performs no requests and does not authorize a send.
    """
    if type(scope) is not Receiver or configured_receiver(env) != scope:
        return None
    key=env.get("ZERNIO_TIKTOK_DIRECT_API_KEY")
    try:
        return ZernioClient(session,key,scope.account_id)
    except ProtocolError:
        return None


def _now():
    return datetime.now(timezone.utc)


def _timestamp(value):
    return isinstance(value, datetime) and value.utcoffset() is not None


def _fresh(value, now, seconds):
    return _timestamp(value) and now - timedelta(seconds=seconds) <= value <= now


def reply_window(route, inbound_id, inbound, proof, local_outgoing, now):
    """Shared, server-only eligibility for an existing conversation.

    A locally observed inbound can close the known window, not prove replies remain.
    Only fresh, exact and complete provider evidence can authorize reopening.
    The separate send gate still checks ACL, ownership, and dispatch deadline.
    Return a stable status and the proven conservative count (when known).
    """
    if not _timestamp(inbound) or not _timestamp(now) or inbound > now:
        return "unknown", None
    if now-inbound >= timedelta(hours=48):
        return "expired", None
    if (type(proof) is not CompleteProviderWindow or proof.route!=route
            or proof.inbound_id!=inbound_id or proof.inbound_at!=inbound
            or not _fresh(proof.checked_at,now,30) or proof.checked_at<inbound
            or type(proof.direct_available) is not bool):
        return "unknown", None
    if proof.direct_available is False:
        return "unavailable", None
    if (proof.complete is not True or type(proof.outbound_ids) is not tuple
            or len(proof.outbound_ids)>10 or not isinstance(local_outgoing,(set,frozenset))):
        return "unknown", None
    try:
        inbound_id=outbox._id(inbound_id)
        provider={outbox._id(mid) for mid in proof.outbound_ids}
        local={outbox._id(mid) for mid in local_outgoing}
    except (ValueError,TypeError):
        return "unknown", None
    if len(provider)!=len(proof.outbound_ids) or inbound_id in provider|local:
        return "unknown", None
    count=len(provider|local)
    return ("quota_reached" if count>=10 else "available"), count


def _body_digest(body):
    if type(body) is not dict or body.keys() != {"text"}:
        raise outbox.OutboxError("text_only")
    outbox._body(body["text"], None)
    return sha256(json.dumps(body, sort_keys=True, separators=(",", ":"),
                             ensure_ascii=False).encode()).hexdigest()


def _latest(cur, scope, conversation):
    # Select the newest exact genuine participant observation, never staged,
    # generic test handshake, outgoing echo, or data from a previous binding.
    cur.execute("""SELECT m.platform_message_id,m.sent_at,c.participant_id
      FROM saas_zernio_tiktok_messages m
      JOIN saas_zernio_tiktok_conversations c USING(tenant_id,source_id,account_id,conversation_id)
      JOIN saas_zernio_tiktok_inbox i ON (i.tenant_id,i.source_id,i.account_id,i.event_id)
        =(m.tenant_id,m.source_id,m.account_id,m.first_event_id)
      JOIN saas_zernio_tiktok_bindings b ON (b.tenant_id,b.source_id,b.account_id,b.incarnation)
        =(i.tenant_id,i.source_id,i.account_id,i.incarnation)
      WHERE m.tenant_id=%s::uuid AND m.source_id=%s::uuid AND m.account_id=%s
        AND i.incarnation=%s::uuid AND m.conversation_id=%s AND b.state='active'
        AND m.sender_id=c.participant_id AND m.direction='incoming' AND NOT m.standby
        AND i.state='done' AND i.kind='message.received' AND i.live_arrival
        AND m.sent_at BETWEEN b.activated_at AND i.received_at
        AND m.first_observed_at BETWEEN b.activated_at AND i.received_at
      ORDER BY m.sent_at DESC,m.platform_message_id DESC LIMIT 1 FOR SHARE OF m,i""",
      (*scope.scope[:2],scope.account_id,scope.incarnation,conversation))
    return cur.fetchone()


def _locally_safe(cur, scope, conversation, command, inbound):
    # Explicit one approved request per route; an unknown outcome on another
    # request always blocks, even if the provider returns an empty history.
    cur.execute("""SELECT 1 FROM saas_zernio_tiktok_outbox
      WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND incarnation=%s::uuid
        AND account_id=%s AND conversation_id=%s AND request_id<>%s::uuid AND state<>'cancelled'
      LIMIT 1""", (*scope.scope,scope.account_id,conversation,command.request_id))
    if cur.fetchone():
        return None
    cur.execute("""SELECT platform_message_id FROM saas_zernio_tiktok_messages
      WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND account_id=%s AND conversation_id=%s
        AND direction='outgoing' AND sent_at>=%s
      ORDER BY sent_at DESC,platform_message_id DESC LIMIT 10""",
      (*scope.scope[:2],scope.account_id,conversation,inbound))
    # >= protects against second-resolution direction ordering ambiguity.
    return {row["platform_message_id"] for row in cur.fetchall()}


def load_current(scope, *, env, approved=None, read_retirement=None, read_window=None, provider_identity=None):
    """Return a dispatcher callback, not a route, privilege, or rollout switch.

    env must be the current deployment's trusted environment, and both proof
    readers server-owned bounded local DB adapters. Dispatcher must call under
    its committed one-attempt fence. No request may supply these arguments.
    """
    def read(cur,command,body):
        try:
            if (type(scope) is not Receiver or configured_receiver(env) != scope
                    or env.get("TIKTOK_PILOT_ENABLED") != "0"
                    or type(command) is not outbox.Command or type(approved) is not PilotApproval
                    or not callable(read_retirement)
                    or not (callable(read_window) or type(provider_identity) is ProviderPilotIdentity)):
                return None
            route_scope=(*scope.scope,scope.account_id)
            conversation=outbox._id(command.conversation)
            route=(*route_scope,conversation)
            if ((command.tenant,command.source,command.incarnation,command.account)!=route_scope
                    or command.provider_conversation!=conversation or approved.route!=route
                    or command.agent_ref is not None or command.agent_version is not None
                    or (command.request_id,command.actor,command.work_revision)!=
                       (outbox._uuid(approved.request_id),outbox._positive(approved.actor),
                        outbox._positive(approved.work_revision))
                    or not compare_digest(_body_digest(body),outbox._digest(approved.text_digest))):
                return None
            now=_now()
            if (not _timestamp(approved.expires_at)
                    or not now+timedelta(seconds=13)<approved.expires_at<=now+timedelta(minutes=20)):
                return None
            deployment=outbox._uuid(env.get("RAILWAY_DEPLOYMENT_ID"))
            retired=read_retirement(cur,route_scope)
            if (type(retired) is not LegacyRetirement or retired.route_scope!=route_scope
                    or retired.deployment_id!=deployment or not _fresh(retired.checked_at,now,120)
                    or retired.retired is not True or retired.drained is not True or retired.revoked is not True):
                return None

            identity={"tenant_id":command.tenant,"telegram_id":command.actor}
            if approved.actor_scope=="owner":
                key, actor=_authorized(cur,identity,scope,conversation)
                work=_get(cur,key,lock=False)
            elif approved.actor_scope=="staff" and env.get("ZERNIO_TIKTOK_STAFF_SEND_PILOT")=="1":
                from tenant_zernio_staff_access import principal, reply_claim, work_enabled
                if not work_enabled(env):
                    return None
                subject=principal(cur,identity,scope.source_id,scope.account_id,scope.incarnation,receiver=scope)
                if subject.owner:
                    return None
                actor=subject.actor
                work=reply_claim(cur,subject,conversation,expected_revision=subject.revision(conversation),
                                 expected_work_revision=command.work_revision)
            else:
                return None
            if (not work or work["state"]!="accepted" or work["operator_id"]!=actor
                    or work["revision"]!=command.work_revision or work["last_inbound_id"]!=approved.inbound_id):
                return None
            observed=_latest(cur,scope,conversation)
            if not observed or observed["platform_message_id"]!=approved.inbound_id:
                return None
            inbound=_at(observed["sent_at"])
            if inbound!=_at(work["last_inbound_at"]):
                return None

            if type(provider_identity) is ProviderPilotIdentity:
                # TikTok owns and enforces the actual reply quota. An exact
                # signed inbound + exact fresh participant read is necessary
                # for this single approved text attempt, not a guarantee that
                # TikTok will accept it. No inference from truncated history.
                if (approved.actor_scope != "staff" or provider_identity.route != route
                        or provider_identity.participant != observed["participant_id"]
                        or not _fresh(provider_identity.checked_at, now, 30)):
                    return None
                local=_locally_safe(cur,scope,conversation,command,inbound)
                current=_now()
                if (local is None or len(local)>=10
                        or not _fresh(retired.checked_at,current,120)
                        or not _fresh(provider_identity.checked_at,current,30)
                        or current+timedelta(seconds=13)>=approved.expires_at):
                    return None
                access=CurrentSendAccess(command,True,True,inbound,None,provider_owns_quota=True)
                return access if _send_arguments(access,command,body,current) is not None else None

            proof=read_window(cur,route)
            if reply_window(route,approved.inbound_id,inbound,proof,set(),_now())[0]!="available":
                return None
            local=_locally_safe(cur,scope,conversation,command,inbound)
            current=_now()
            if (not _fresh(retired.checked_at,current,120)
                    or current+timedelta(seconds=13)>=approved.expires_at):
                return None
            status, count=reply_window(route,approved.inbound_id,inbound,proof,local,current)
            if status!="available":
                return None
            access=CurrentSendAccess(command,True,True,inbound,count)
            return access if _send_arguments(access,command,body,current) is not None else None
        except (TenantLinearError, ValueError, TypeError, AttributeError, KeyError, OverflowError):
            return None
    return read
