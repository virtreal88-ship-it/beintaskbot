"""Shared policy for the agent-level one-message repeat-contact rule."""

from datetime import datetime, timedelta

from tenant_ai_agent_schedule import next_open
from tenant_ai_follow_up_policy import Decision

DELAY = timedelta(hours=24)
# Keep enough time for the provider request and its duration guard.
MIN_SEND_MARGIN = timedelta(seconds=15)


def _clock(value):
    return isinstance(value, datetime) and value.utcoffset() is not None


def decide_repeat(*, confirmed_reply_at, last_customer_at, now, facts, schedule,
                  adapter_verified, send_until=None, already_attempted=False, delay=None):
    """Use the confirmed auto reply for the delay and the inbound for expiry.

    The adapter supplies only its verified deadline for the original route.
    No recognized adapter means no send; a send never changes source or time.
    """
    if already_attempted:
        return Decision('stop', 'repeat_already_attempted')
    if not facts.ai_available or not facts.route_authorized:
        return Decision('stop', 'permission_or_ai_unavailable')
    if facts.customer_opted_out:
        return Decision('stop', 'customer_opted_out')
    if facts.customer_replied:
        return Decision('stop', 'customer_replied')
    if facts.staff_replied:
        return Decision('stop', 'staff_replied')
    if facts.dialog_changed:
        return Decision('stop', 'dialog_changed')
    if facts.deal_changed or not facts.relevant:
        return Decision('stop', 'scenario_no_longer_relevant')
    if not all(map(_clock, (confirmed_reply_at, last_customer_at, now))) or not (
            last_customer_at <= confirmed_reply_at <= now):
        return Decision('stop', 'reply_timestamp_unavailable')
    if adapter_verified is not True:
        return Decision('skip', 'source_send_unverified')
    if send_until is not None and (not _clock(send_until) or send_until <= last_customer_at):
        return Decision('skip', 'source_send_unverified')
    due = max(confirmed_reply_at + (DELAY if delay is None else delay), now)
    due = next_open(schedule, now=due) or due
    if send_until is not None and due + MIN_SEND_MARGIN >= send_until:
        return Decision('skip', 'source_window_closed', due_at=due)
    if now < due:
        return Decision('wait', 'not_due', due_at=due)
    return Decision('ready', due_at=due)
