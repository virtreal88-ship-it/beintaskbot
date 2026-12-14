import json
from datetime import timezone
from unittest import TestCase

from tenant_moizvonki_calls import CallEventError
from tenant_moizvonki_provider import (
    ExistingSubscriptionError, ProviderAccessError, callback_digest, finish_event,
    finish_subscription_plan, recording_lookup_plan, select_recording_url,
)


TOKEN = "fixture_callback_token_32_characters_only"
OPTIONS = {"expected_account_id": "83", "expected_digest": callback_digest(TOKEN),
           "presented_token": TOKEN, "azerbaijan": True}


def payload(event=None, **meta):
    return {"webhook": {"action": "call.finish", "account_id": "83",
                        "user_id": "7", **meta},
            "event": {"event_type": 4, "direction": 0, "client_number": "0501234567",
                      "event_created": 1767600000, "event_pbx_call_id": "tmp.89",
                      "start_time": 1767598112, "end_time": 1767598121, "duration": 9,
                      "answered": 1, "db_call_id": 1224,
                      "recording": "https://media.example.test/fictional.wav",
                      **(event or {})}}


def parse(value=None, **opts):
    return finish_event(json.dumps(value or payload()).encode(), **{**OPTIONS, **opts})


class ProviderTests(TestCase):
    def test_finish_stores_by_permanent_id_and_calls_start_not_webhook_arrival(self):
        normalized = parse()
        self.assertEqual(normalized.external_id, "db:1224")
        self.assertEqual(normalized.customer_phone, "+994501234567")
        self.assertEqual(normalized.employee_ref, "user:7")
        self.assertEqual(int(normalized.occurred_at.timestamp()), 1767598112)
        self.assertEqual(normalized.occurred_at.tzinfo, timezone.utc)
        self.assertEqual((normalized.direction, normalized.status, normalized.duration_seconds),
                         ("incoming", "answered", 9))
        self.assertTrue(normalized.recording_available)
        self.assertNotIn("https", repr(normalized))

    def test_offline_finish_needs_no_start_and_handles_missing_recording(self):
        data = payload({"direction": "1", "answered": "0", "duration": "0", "recording": ""})
        data["event"].pop("event_pbx_call_id")
        normalized = parse(data)
        self.assertEqual((normalized.direction, normalized.status), ("outgoing", "missed"))
        self.assertFalse(normalized.recording_available)

    def test_credentials_and_account_are_independent(self):
        with self.assertRaises(ProviderAccessError):
            parse(presented_token=TOKEN + "x")
        with self.assertRaises(ProviderAccessError):
            parse(payload(account_id="84"))
        with self.assertRaises(ProviderAccessError):
            parse(expected_digest=None)

    def test_other_events_do_not_create_calls(self):
        for action in ["call.start", "call.answer", "sms.message"]:
            self.assertIsNone(parse(payload(action=action)))
        with self.assertRaises(CallEventError):
            parse(payload({"event_type": 1}))

    def test_malformed_or_duplicate_input_rejected(self):
        for body in (b'{"event":{},"event":{}}', b'{"event":NaN}', b" " * 32769):
            with self.assertRaises(CallEventError):
                finish_event(body, **OPTIONS)
        for values in ({"start_time": 0}, {"end_time": 1767598110},
                       {"db_call_id": "tmp.1"}, {"direction": 2}, {"answered": True}):
            with self.assertRaises(CallEventError):
                parse(payload(values))

    def test_subscription_does_not_replace_existing_crm(self):
        url = "https://app.example.test/integrations/moizvonki/test"
        self.assertEqual(finish_subscription_plan({"call.start": "https://other.example.test/start"}, url),
                         {"action": "webhook.subscribe", "hooks": {"call.finish": url}})
        self.assertIsNone(finish_subscription_plan({"call.finish": url}, url))
        with self.assertRaises(ExistingSubscriptionError):
            finish_subscription_plan({"call.finish": "https://other.example.test/receive"}, url)

    def test_recording_requires_exact_id_and_an_explicit_allowed_host(self):
        self.assertEqual(recording_lookup_plan("db:1224"),
                         {"action": "calls.list", "from_id": 1224, "max_results": 1, "supervised": 1})
        url = "https://media.example.test/mock-recording.wav"
        for id_ in (1223, 1225):
            self.assertIsNone(select_recording_url(
                {"results": [{"db_call_id": id_, "recording": url}]}, "db:1224",
                allowed_hostnames={"media.example.test"}))
        ok = {"results": [{"db_call_id": 1224, "recording": url}]}
        self.assertEqual(select_recording_url(ok, "db:1224", allowed_hostnames={"media.example.test"}), url)
        with self.assertRaises(ProviderAccessError):
            select_recording_url(ok, "db:1224", allowed_hostnames={"other.example.test"})
