import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qr_login import QRPage, retry_deadline


class QRResultTests(unittest.IsolatedAsyncioTestCase):
    async def test_post_scan_error_only_observes_original_native_handoff(self):
        path = "/passport/web/check_qrconnect"
        err = {"message":"error", "data":{"error_code":4242}}
        async def deliver(qr, payload, *, headers=None, endpoint=path):
            await qr.read(Mock(ok=True, headers=headers or {}, json=AsyncMock(return_value=payload)),
                          endpoint, qr.request)
        for native, scanned, endpoint in ((False,True,path),(True,False,path),
                                         (True,True,"/passport/web/get_qrcode")):
            qr = QRPage(Mock(), Mock(), native_window=native)
            qr.request = object()
            qr.scanned = scanned
            await deliver(qr, err, endpoint=endpoint)
            self.assertTrue(qr.failed)
            self.assertIsNone(qr.post_scan_error_at)
        for final, headers, reason in (({"data":{"status":"denied"}},{},None),(err,{"retry-after":"120"},"provider_busy")):
            qr = QRPage(Mock(), Mock(), native_window=True)
            qr.request = object()
            await deliver(qr, {"data":{"status":"scanned"}})
            await deliver(qr, err)
            first = qr.post_scan_error_at
            self.assertIsNotNone(first)
            self.assertFalse(qr.failed)
            self.assertEqual((qr.provider_phase, qr.provider_code), ("check",4242))
            await deliver(qr, err)
            self.assertEqual(qr.post_scan_error_at,first)
            await deliver(qr, final, headers=headers)
            self.assertTrue(qr.failed)
            self.assertEqual(qr.pause_reason, reason)

    async def test_native_window_keeps_same_qr_until_explicit_wait_or_refusal(self):
        for status, expected in ((403, 'http_denied'), (429, 'rate_limited')):
            events = []
            qr = QRPage(Mock(), events.append, native_window=True)
            qr.request = object()
            qr.expiry = 1500
            checking = "/passport/web/check_qrconnect"
            with patch("qr_login.time.time", return_value=1000):
                await qr.read(Mock(ok=True, headers={}, json=AsyncMock(return_value={
                    "message":"error","data":{"error_code":7}})), checking, qr.request)
                self.assertEqual(events, ["native_wait"])
                self.assertEqual(qr.remaining(), 500)
                self.assertFalse(qr.failed)
                await qr.read(Mock(ok=False, status=status, headers={"retry-after":"300"}), checking, qr.request)
            self.assertTrue(qr.failed)
            self.assertEqual(qr.pause_reason, expected)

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
