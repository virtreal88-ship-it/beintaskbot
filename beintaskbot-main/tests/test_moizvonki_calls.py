import sys
from datetime import datetime, timedelta, timezone
from unittest import TestCase, main
from unittest.mock import patch
from types import ModuleType

from tenant_moizvonki_calls import (
    CallEvent, CallEventError, contact_timeline, ingest, merge_event, normalize_phone,
)


NOW = datetime(2026, 1, 5, 8, 1, tzinfo=timezone.utc)
TENANT = "6b43ad01-294a-4ad1-8957-ae82b3c05b76"
CONNECTION = "413fa79d-656f-4f4f-8a13-4307b56343a0"
CONTACT = "37be022d-91d0-49d3-adf4-5bb6534deac0"
OTHER = "b9d6ef26-5dfa-4ad5-97b9-76f5c957e8ad"


def call(**overrides):
    return CallEvent(**{
        "external_id": "fixture-call-1",
        "customer_phone": "+994501234567",
        "occurred_at": NOW,
        "direction": "incoming",
        "status": "unknown",
        **overrides,
    })


class Cursor:
    """A narrow transaction fixture. PostgreSQL DDL is tested separately."""
    def __init__(self, *, stored=None, contacts=(), timeline=()):
        self.stored, self.contacts, self.timeline = stored, list(contacts), list(timeline)
        self.calls = []
        self.one = None
        self.many = []

    def execute(self, sql, args):
        self.calls.append((sql, args))
        if "SELECT * FROM saas_moizvonki_calls" in sql:
            self.one = self.stored
        elif "FROM saas_crm_native_contacts" in sql:
            self.many = [{"id": x} for x in self.contacts]
        elif "SELECT id,occurred_at" in sql:
            self.many = self.timeline

    def fetchone(self):
        return self.one

    def fetchall(self):
        return self.many


class EventTests(TestCase):
    def test_exact_number_normalization(self):
        for phone in ("+994 (50) 123-45-67", "00994501234567", "0501234567", "994501234567"):
            self.assertEqual(normalize_phone(phone, azerbaijan=True), "+994501234567")
        for phone in ("1234567", "+99450123456", "+994501234567 ext 5", "0501234567"):
            with self.subTest(phone=phone), self.assertRaises(CallEventError):
                normalize_phone(phone)

    def test_offset_becomes_utc_and_naive_is_rejected(self):
        self.assertEqual(call(occurred_at=NOW.astimezone(timezone(timedelta(hours=4)))).occurred_at, NOW)
        with self.assertRaises(CallEventError):
            call(occurred_at=NOW.replace(tzinfo=None))

    def test_requires_known_limited_fields(self):
        for overrides in ({"external_id": "http://somewhere"}, {"status": "invalid"},
                          {"duration_seconds": True}, {"recording_available": "true"},
                          {"status": "missed", "recording_available": True}):
            with self.subTest(overrides=overrides), self.assertRaises(CallEventError):
                call(**overrides)

    def test_late_recording_and_old_retry_do_not_duplicate_or_erase(self):
        first = call()
        ended = call(status="answered", duration_seconds=41)
        audio = call(recording_available=True)
        enriched = merge_event(merge_event(first, ended), audio)
        self.assertEqual(merge_event(enriched, first), enriched)
        self.assertEqual(merge_event(enriched, ended), enriched)
        self.assertTrue(enriched.recording_available)
        self.assertEqual(enriched.duration_seconds, 41)

    def test_conflicting_identity_or_terminal_state_is_rejected(self):
        first = call(status="answered")
        for newer in (call(status="missed"), call(direction="outgoing"),
                      call(customer_phone="+994501234568"),
                      call(occurred_at=NOW + timedelta(seconds=1))):
            with self.subTest(newer=newer), self.assertRaises(CallEventError):
                merge_event(first, newer)

    def test_ingest_uses_tenant_bound_exact_matching_only_on_first_event(self):
        cur = Cursor(contacts=[CONTACT])
        result = ingest(cur, tenant_id=TENANT, connection_id=CONNECTION, event=call(), azerbaijan=True)
        self.assertTrue(result["matched"])
        select, args = next((sql, args) for sql, args in cur.calls if "regexp_replace" in sql)
        self.assertIn("tenant_id=%s::uuid", select)
        self.assertIn("i.identity_type='whatsapp_phone'", select)
        self.assertEqual(args, (TENANT, ["994501234567", "00994501234567", "0501234567", "501234567"],
                                "994501234567"))
        self.assertEqual(cur.calls[-1][1][4], CONTACT)

    def test_ambiguous_or_unknown_number_stays_unmatched(self):
        for contacts in ([], [CONTACT, OTHER]):
            cur = Cursor(contacts=contacts)
            result = ingest(cur, tenant_id=TENANT, connection_id=CONNECTION, event=call())
            self.assertFalse(result["matched"])
            self.assertIsNone(cur.calls[-1][1][4])

    def test_repeat_and_audio_update_avoid_contact_rematch(self):
        stored = dict(call(status="answered").__dict__, id=OTHER, contact_id=CONTACT)
        cur = Cursor(stored=stored)
        repeated = ingest(cur, tenant_id=TENANT, connection_id=CONNECTION, event=call(status="answered"))
        self.assertEqual(repeated, {"id": OTHER, "matched": True, "changed": False})
        self.assertEqual(len(cur.calls), 2)
        cur = Cursor(stored=stored)
        result = ingest(cur, tenant_id=TENANT, connection_id=CONNECTION,
                        event=call(status="answered", recording_available=True))
        self.assertEqual(result, {"id": OTHER, "matched": True, "changed": True})
        sql, args = cur.calls[-1]
        self.assertIn("UPDATE saas_moizvonki_calls", sql)
        self.assertIn("tenant_id=%s::uuid AND connection_id=%s::uuid", sql)
        self.assertEqual(args[-3:], (TENANT, CONNECTION, "fixture-call-1"))
        self.assertTrue(args[3])

    def test_read_fails_before_select_on_access_loss(self):
        mock = ModuleType("tenant_crm_native_access")
        mock.CRMAccessError = PermissionError
        mock.current_access = lambda *args: {"active": True}
        mock.locked_resource = lambda *args: None
        cur = Cursor()
        with patch.dict(sys.modules, {mock.__name__: mock}), self.assertRaises(PermissionError):
            contact_timeline(cur, tenant_id=TENANT, contact_id=CONTACT, actor=7)
        self.assertEqual(cur.calls, [])

    def test_timeline_uses_occurrence_order_and_no_raw_provider_identifiers(self):
        mock = ModuleType("tenant_crm_native_access")
        mock.CRMAccessError = PermissionError
        mock.current_access = lambda *args: {"active": True}
        mock.locked_resource = lambda *args: {"id": CONTACT}
        event = dict(id=OTHER, occurred_at=NOW, direction="incoming", status="answered",
                     duration_seconds=12, recording_available=True)
        cur = Cursor(timeline=[event, dict(event, id=CONTACT)])
        with patch.dict(sys.modules, {mock.__name__: mock}):
            result = contact_timeline(cur, tenant_id=TENANT, contact_id=CONTACT, actor=7,
                                      limit=1, before=(NOW + timedelta(hours=1), OTHER))
        self.assertEqual(result, {"calls": [dict(event, source="moizvonki")],
                                  "next_before": (NOW, OTHER)})
        sql, args = cur.calls[0]
        self.assertIn("ORDER BY occurred_at DESC,id DESC", sql)
        self.assertIn("(occurred_at,id)<", sql)
        self.assertNotIn("external_id", sql)
        self.assertEqual(args, [TENANT, CONTACT, NOW + timedelta(hours=1), OTHER, 2])


if __name__ == "__main__":
    main()
