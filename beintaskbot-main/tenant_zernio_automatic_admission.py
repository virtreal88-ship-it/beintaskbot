"""Identify fresh verified TikTok Direct text turns without provider side effects."""
from datetime import datetime, timedelta
from uuid import NAMESPACE_URL, uuid5
import json

from tenant_zernio_client import Event, Message
from tenant_zernio_projection import Projection


MAX_INGRESS_AGE = timedelta(minutes=10)


def _timestamp(value):
    return isinstance(value, datetime) and value.utcoffset() is not None


def eligible_turn(receiver, event, projection, *, enabled_since, now):
    """Return a stable exact-route request UUID, not permission to generate/send.

    Only call with a typed event and projection from the locked verified inbox
    lease. A separate current-authority check is required for each side effect.
    """
    if (not _timestamp(enabled_since) or not _timestamp(now)
            or type(event) is not Event or type(projection) is not Projection
            or event.test or event.truncated or event.kind != "message.received"
            or event.account_id != receiver.account_id
            or projection.kind != event.kind or not projection.inserted
            or projection.live_observation is not True or type(event.item) is not Message):
        return None
    message = event.item
    if (message.direction != "incoming" or message.standby or message.sent_via is not None
            or message.attachments or not isinstance(message.text, str) or not message.text.strip()
            or projection.native_id != message.platform_message_id
            or not _timestamp(event.occurred_at) or not _timestamp(message.sent_at)):
        return None
    after = max(enabled_since, now - MAX_INGRESS_AGE)
    if not (after < min(event.occurred_at, message.sent_at)
            <= max(event.occurred_at, message.sent_at) <= now):
        return None
    exact = (*receiver.scope, receiver.account_id, message.conversation_id, message.platform_message_id)
    return str(uuid5(NAMESPACE_URL, "beinone-tiktok-direct-auto:" + json.dumps(exact, separators=(",", ":"))))
