from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import pytest

from tenant_zernio_automatic_admission import eligible_turn
from tenant_zernio_client import Event, Message
from tenant_zernio_projection import Projection


NOW = datetime(2026, 12, 10, 22, 0, tzinfo=timezone.utc)
RECEIVER = SimpleNamespace(scope=("tenant", "source", "incarnation"), account_id="account")
STAMP = NOW - timedelta(seconds=30)
MSG = Message("thread", "provider-event-id", "native-message", "incoming", STAMP, "hello", "sender",
              None, None, None, (), None, False)
EVENT = Event("event", "message.received", "account", STAMP, MSG, False, False)
PLACE = Projection("message.received", True, True, "native-message")


def admit(event=EVENT, projection=PLACE, receiver=RECEIVER, since=NOW-timedelta(minutes=5)):
    return eligible_turn(receiver, event, projection, enabled_since=since, now=NOW)


def test_distinct_webhook_delivery_of_same_native_turn_has_one_request_id():
    assert admit() and admit() == admit(replace(EVENT, event_id="different-envelope"))
    assert admit(replace(EVENT, item=replace(MSG, conversation_id="another-thread"))) != admit()
    assert admit(receiver=SimpleNamespace(scope=("tenant", "source", "reconnected"), account_id="account")) != admit()


@pytest.mark.parametrize("event,projection", [
    (replace(EVENT, test=True), PLACE),
    (replace(EVENT, truncated=True), PLACE),
    (replace(EVENT, kind="comment.received"), PLACE),
    (replace(EVENT, account_id="foreign-account"), PLACE),
    (replace(EVENT, item=replace(MSG, direction="outgoing")), PLACE),
    (replace(EVENT, item=replace(MSG, standby=True)), PLACE),
    (replace(EVENT, item=replace(MSG, text=None)), PLACE),
    (replace(EVENT, item=replace(MSG, text="  ")), PLACE),
    (replace(EVENT, item=replace(MSG, attachments=(object(),))), PLACE),
    (replace(EVENT, item=replace(MSG, sent_at=NOW - timedelta(hours=1))), PLACE),
    (replace(EVENT, occurred_at=NOW + timedelta(seconds=1)), PLACE),
    (EVENT, replace(PLACE, inserted=False)),
    (EVENT, replace(PLACE, live_observation=False)),
    (EVENT, replace(PLACE, native_id="wrong")),
])
def test_excludes_ineligible_or_unverified_turns(event, projection):
    assert admit(event, projection) is None


def test_excludes_messages_at_or_before_explicit_activation():
    assert admit(since=STAMP) is None
    assert admit(since=NOW) is None
    assert admit(since=None) is None
