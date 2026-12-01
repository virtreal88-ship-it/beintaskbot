import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qr_login import QRPage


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
                response = Mock(ok=True, json=AsyncMock(return_value=payload))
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
