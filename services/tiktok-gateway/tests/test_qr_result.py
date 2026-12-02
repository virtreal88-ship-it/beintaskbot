import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qr_login import QRPage, retry_deadline


class QRResultTests(unittest.IsolatedAsyncioTestCase):
    async def test_provider_events(self):
        cases = (
            ({"message": "error", "data": {"status": "rejected"}}, "declined", True, False),
            ({"message": "error", "data": {"description": "private text"}}, "provider_error", True, False),
            ({"message": "error", "data": {"status": "expired"}}, "expired", False, False),
            ({"data": {"status": "confirmed"}}, "confirmed", False, True),
            ({"data": {"status": "scanned"}}, "scanned", False, True),
        )
        for payload, event, failed, scanned in cases:
            with self.subTest(event=event):
                events = []
                qr = QRPage(Mock(), events.append)
                qr.request = object()
                response = Mock(ok=True, headers={}, json=AsyncMock(return_value=payload))
                await qr.read(response, "/passport/web/check_qrconnect", qr.request)
                self.assertEqual(events, [event])
                self.assertEqual((qr.failed, qr.scanned), (failed, scanned))

    async def test_late_event_cannot_reject_replacement_qr(self):
        events = []
        qr = QRPage(Mock(), events.append)
        qr.request = object()
        response = Mock(ok=False, status=403)
        await qr.read(response, "/passport/web/check_qrconnect", object())
        self.assertFalse(qr.failed)
        self.assertEqual(events, [])

    async def test_code_seven_during_status_and_issuance(self):
        for path, reason in (("/passport/web/get_qrcode", "issue_try_later"),
                             ("/passport/web/check_qrconnect", "scan_try_later")):
            events = []
            qr = QRPage(Mock(), events.append)
            qr.request = object()
            response = Mock(ok=True, headers={}, json=AsyncMock(return_value={
                "message": "error", "data": {"error_code": 7, "description": "try again later"}
            }))
            with patch("qr_login.time.time", return_value=1000):
                await qr.read(response, path, qr.request)
            self.assertEqual(events, [reason])
            self.assertEqual(qr.retry_at, 1300)
            self.assertTrue(qr.failed)
            self.assertFalse(qr.scanned)

    async def test_rate_limit_and_wait_deadlines(self):
        qr = QRPage(Mock(), Mock())
        qr.request = object()
        with patch("qr_login.time.time", return_value=1000):
            await qr.read(Mock(ok=False, status=429, headers={"retry-after":"1200"}),
                          "/passport/web/check_qrconnect", qr.request)
            self.assertEqual(retry_deadline("Thu, 01 Jan 1970 00:36:40 GMT"), 2200)
            self.assertEqual(retry_deadline("invalid"), 1300)
        self.assertEqual(qr.pause_reason, "rate_limited")
        self.assertEqual(qr.retry_at, 2200)

    async def test_transient_status_read_recovers_in_same_session(self):
        qr = QRPage(Mock(), Mock())
        qr.request = object()
        qr.expiry = 2600
        path = "/passport/web/check_qrconnect"
        await qr.read(Mock(ok=False, status=502, headers={}), path, qr.request)
        self.assertTrue(qr.check_unavailable)
        self.assertFalse(qr.failed)
        self.assertEqual(qr.expiry, 2600)
        await qr.read(Mock(ok=True, headers={}, json=AsyncMock(return_value={"data":{"status":"new"}})),
                      path, qr.request)
        self.assertFalse(qr.check_unavailable)
        self.assertFalse(qr.scanned)

    async def test_explicit_refusal_supersedes_a_simultaneous_temporary_error(self):
        qr = QRPage(Mock(), Mock())
        qr.request = object()
        with patch("qr_login.time.time", return_value=1000):
            qr.postpone("scan_try_later", "1200")
            await qr.read(Mock(ok=True, headers={}, json=AsyncMock(return_value={"data":{"status":"denied"}})),
                          "/passport/web/check_qrconnect", qr.request)
        self.assertEqual(qr.pause_reason, "declined")
        self.assertEqual(qr.retry_at, 2200)
