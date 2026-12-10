"""Unmounted manual TikTok Direct dispatcher; no runtime registration.

Attaching this requires a verified active send fence and route, real exact
CRM/claim and provider window proof, least-privilege client access, and
positive receipt verification against a controlled live test. The legacy
archive coordinator is not a fresh-install activation path.
"""
import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from time import monotonic

import tenant_zernio_outbox as outbox
from tenant_zernio_client import APIError


@dataclass(frozen=True)
class CurrentSendAccess:
    """Proof loaded inside the permit transaction, never accepted from a request.

    `command` must be constructed from current authoritative CRM facts rather
    than echoed from input. `may_reply` means source/update ACL, assignment and
    lifecycle allow this exact human actor. Worker dispatch declines AI jobs.
    Set `outbound_since_inbound` only when coverage is proven, counting prior
    uncertain sends conservatively. A freshly verified new inbound resets it.
    """
    command: outbox.Command
    may_reply: bool
    dm_enabled: bool
    latest_inbound_at: datetime
    outbound_since_inbound: int | None
    image: bytes | None = field(default=None, repr=False)
    provider_owns_quota: bool = False
    provider_owns_image_quota: bool = False


_MAX_HTTP_SECONDS = 13
_MAX_PERMIT_DELAY_SECONDS = 3


def _send_arguments(access, command, body, now):
    if (not isinstance(access, CurrentSendAccess) or access.command != command
            or access.may_reply is not True or access.dm_enabled is not True
            or not isinstance(access.latest_inbound_at, datetime)
            or access.latest_inbound_at.utcoffset() is None
            or not now - (timedelta(hours=48) - timedelta(seconds=_MAX_HTTP_SECONDS)) < access.latest_inbound_at <= now
            or not (
                (type(access.outbound_since_inbound) is int and 0 <= access.outbound_since_inbound < 10)
                or (access.provider_owns_quota is True and access.outbound_since_inbound is None
                    and type(body) is dict and (body.keys()=={'text'}
                        or access.provider_owns_image_quota is True and body.keys()=={'image'}))
            )):
        return None
    if 'text' in body:
        return {'text': body['text']}
    meta = body['image']
    if (not isinstance(access.image, bytes) or len(access.image) != meta['size']
            or sha256(access.image).hexdigest() != meta['digest']):
        return None
    mime = meta['mime']
    magic = {'image/jpeg': b'\xff\xd8\xff', 'image/png': b'\x89PNG\r\n\x1a\n'}.get(mime)
    if not magic or not access.image.startswith(magic):
        return None
    return {'image': access.image, 'mime': mime}


def _native_receipt(response, command):
    """Return a native candidate and whether the response echoes the exact route.

    The send API may omit conversationId on success. Retain the candidate for
    exact scoped readback, but never confirm it from that response alone.
    """
    if not isinstance(response, dict) or response.get('success') is not True:
        return None, False
    data = response.get('data')
    if (not isinstance(data, dict) or 'partialFailure' in data or 'messageIds' in data
            or 'conversationId' in data and data['conversationId'] != command.provider_conversation
            or 'accountId' in data and data['accountId'] != command.account):
        return None, False
    native = data.get('messageId')
    if not (isinstance(native, str) and 0 < len(native) <= 256
            and all(33 <= ord(ch) <= 126 for ch in native)):
        return None, False
    return native, 'conversationId' in data


async def dispatch_lease(scope, request_id, lease_token, *, transaction, load_current, client):
    """Execute at most one network call for a specific DB lease.

    `transaction(fn)` must be an async server-owned adapter executing fn(cur)
    in a fresh bounded transaction, committing before returning its value.
    `load_current` must read current local data under permit locks and must not
    perform network IO (including media downloads); it must fail closed on
    missing authoritative facts. Neither callback is provided by this module.
    """
    return await _dispatch_lease(scope, request_id, lease_token, transaction=transaction,
        load_current=load_current, client=client,
        actor_matches=lambda command, _body: command.agent_ref is None and command.agent_version is None)


async def dispatch_automatic_lease(scope, request_id, lease_token, *, agent_id, agent_version,
                                   transaction, load_current, client):
    # Internal text-only send; the caller must prove a live exact AI job.
    if not agent_id or type(agent_version) is not int or agent_version <= 0:
        raise ValueError('invalid automatic identity')
    return await _dispatch_lease(scope, request_id, lease_token, transaction=transaction,
        load_current=load_current, client=client,
        actor_matches=lambda command,body: (command.agent_ref==agent_id
            and command.agent_version==agent_version and type(body) is dict and body.keys()=={'text'}))


async def _dispatch_lease(scope, request_id, lease_token, *, transaction, load_current, client, actor_matches):
    def prepare(cur):
        args = None

        def validate(cur, command, body):
            nonlocal args
            if client.account_id != command.account or not actor_matches(command,body):
                return False
            args = _send_arguments(load_current(cur, command, body), command, body, datetime.now(timezone.utc))
            return args is not None

        permit = outbox.authorize_dispatch(cur, *scope, request_id, lease_token, authorize=validate)
        return permit, args, monotonic()

    permit, args, granted_at = await transaction(prepare)
    if permit is None:
        return {'state': 'cancelled', 'reason': 'preflight_denied'}
    command = permit['command']
    receipt, confirmed, not_sent, reason = None, False, False, 'unconfirmed_response'
    deadline = permit['dispatch_deadline']
    # PGlite's bridge and native psycopg expose the same timestamp in different forms.
    if isinstance(deadline, str):
        try:
            deadline = datetime.fromisoformat(deadline)
        except ValueError:
            deadline = None
    remaining = ((deadline - datetime.now(timezone.utc)).total_seconds()
                 if isinstance(deadline, datetime) and deadline.utcoffset() is not None else 0)
    if (monotonic() - granted_at <= _MAX_PERMIT_DELAY_SECONDS
            and remaining > _MAX_HTTP_SECONDS and client.account_id == command.account):
        try:
            async with asyncio.timeout(_MAX_HTTP_SECONDS):
                response = await client.send_message(command.provider_conversation, key=permit['idempotency_key'], **args)
            receipt, confirmed = _native_receipt(response, command)
        except APIError as error:
            if not error.uncertain and (
                error.status in (401, 403, 404, 413, 415, 429)
                or error.status == 400 and error.code in ('PLATFORM_LIMITATION', 'invalid_content')
            ):
                # These refusals never authorize repeating the same request.
                # They are not ambiguous sends that should block future work.
                not_sent, reason = True, 'provider_restricted'
        except (TimeoutError, OSError, ValueError):
            pass
    else:
        not_sent, reason = True, 'dispatch_permit_expired'

    if receipt and not confirmed and callable(getattr(client, 'list_messages', None)):
        try:
            async with asyncio.timeout(4):
                observation = await client.list_messages(command.provider_conversation, limit=20)
            rows = observation.get('messages') if type(observation) is dict else None
            if isinstance(rows, list):
                matched = [row for row in rows if type(row) is dict and row.get('id') == receipt]
                confirmed = len(matched) == 1 and all(
                    row.get('conversationId') == command.provider_conversation
                    and row.get('accountId') == command.account and row.get('platform') == 'tiktok'
                    and row.get('direction') == 'outgoing' for row in matched
                )
        except (APIError, TimeoutError, OSError, ValueError):
            pass

    def finish(cur):
        return outbox.record_result(
            cur, *scope, request_id, lease_token, provider_message_id=receipt,
            confirmed=confirmed, not_sent=not_sent, verify_receipt=lambda _cur, cmd, mid: cmd == command and mid == receipt,
        )

    state = await transaction(finish)
    return {'state': state, 'provider_message_id': receipt} if confirmed else {'state': state, 'reason': reason}
