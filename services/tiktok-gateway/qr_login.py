"""Observe the first-party login page's QR lifecycle without issuing passport requests."""
import asyncio
import time
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit
from playwright.async_api import Error as BrowserError


# TikTok may ask the browser to wait without giving a Retry-After deadline.
DEFAULT_QR_PAUSE_SECONDS = 300
DECLINED = ("rejected", "denied", "cancelled", "canceled", "blocked", "forbidden", "failed")


def retry_deadline(header):
    now = time.time()
    if isinstance(header, str) and header.strip():
        try:
            value = header.strip()
            if value.isascii() and value.isdigit():
                deadline = now + int(value)
            else:
                deadline = parsedate_to_datetime(value).timestamp()
            if deadline > now:
                return deadline
        except (ValueError, TypeError, OverflowError, OSError):
            pass
    return now + DEFAULT_QR_PAUSE_SECONDS


class QRPage:
    def __init__(self, page, report, *, native_window=False):
        self.native_window = native_window
        self.native_wait_until = 0
        self.post_scan_error_at = None
        self.provider_code = None
        self.provider_phase = None
        self.page = page
        self.report = report
        self.expiry = None
        self.scanned = False
        self.failed = False
        self.pause_reason = None
        self.retry_at = 0
        self.check_unavailable = False
        self.request = None
        self.checks = {}
        self.tasks = set()
        page.on("request", self.requested)
        page.on("response", self.responded)

    def endpoint(self, request):
        url = urlsplit(request.url)
        path = url.path.rstrip("/")
        if (path in ("/passport/web/get_qrcode", "/passport/web/check_qrconnect") and url.scheme == "https"
                and (url.hostname == "tiktok.com" or (url.hostname or "").endswith(".tiktok.com"))
                and url.port in (None, 443) and request.frame == self.page.main_frame):
            return path
        return ""

    def requested(self, request):
        path = self.endpoint(request)
        if path == "/passport/web/get_qrcode":
            self.request = request
            self.expiry = None
            self.scanned = False
            self.post_scan_error_at = None
            self.provider_code = self.provider_phase = None
            self.check_unavailable = False
            self.checks.clear()
        elif path == "/passport/web/check_qrconnect":
            self.checks[request] = self.request

    def responded(self, response):
        path = self.endpoint(response.request)
        if path not in ("/passport/web/get_qrcode", "/passport/web/check_qrconnect"):
            return
        generation = response.request if path.endswith("/get_qrcode") else self.checks.pop(response.request, None)
        if generation is None or generation != self.request:
            return
        task = asyncio.create_task(self.read(response, path, generation))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    def postpone(self, reason, header=None):
        self.failed = True
        self.pause_reason = reason
        self.retry_at = max(self.retry_at, retry_deadline(header))
        self.report(reason)

    async def read(self, response, path, generation):
        try:
            if generation != self.request:
                return
            checking = path.endswith("/check_qrconnect")
            retry_after = response.headers.get("retry-after")
            # A concurrent hard refusal wins over a temporary error for this QR.
            if self.failed and self.pause_reason != "scan_try_later":
                return
            if not response.ok:
                if response.status == 429:
                    self.postpone("rate_limited", retry_after)
                elif response.status in (401, 403):
                    if retry_after or self.retry_at:
                        self.postpone("http_denied", retry_after)
                    else:
                        self.failed = True
                        self.report("http_denied")
                elif self.failed:
                    return
                elif retry_after or (response.status >= 500 and not checking):
                    self.postpone("provider_busy", retry_after)
                elif response.status >= 500 and checking:
                    self.check_unavailable = True
                    self.report("check_unavailable")
                return
            payload = await response.json()
            if generation != self.request or not isinstance(payload, dict):
                return
            data = payload.get("data")
            data = data if isinstance(data, dict) else {}
            status = data.get("status")
            if self.failed and not (self.pause_reason == "scan_try_later" and status in DECLINED):
                return
            if status == "expired" and retry_after:
                self.postpone("provider_busy", retry_after)
            elif status == "expired":
                if not self.scanned:
                    self.expiry = 0
                    self.report("expired")
            elif status in DECLINED:
                if retry_after or self.retry_at:
                    self.postpone("declined", retry_after)
                else:
                    self.failed = True
                    self.report("declined")
            elif payload.get("message") == "error":
                raw_code = data.get("error_code", payload.get("error_code"))
                value = str(raw_code)
                self.provider_code = int(value) if value.isascii() and value.isdigit() and len(value) <= 8 else None
                self.provider_phase = "check" if checking else "issue"
                if raw_code in (7, "7"):
                    if checking and self.native_window and not retry_after:
                        # Keep the existing page in charge. No new navigation or explicit polling.
                        if not self.native_wait_until:
                            self.native_wait_until = retry_deadline(None)
                        self.report("native_wait")
                    else:
                        self.postpone("scan_try_later" if checking else "issue_try_later", retry_after)
                elif retry_after:
                    self.postpone("provider_busy", retry_after)
                elif checking and self.scanned and self.native_window:
                    # A QR status response can arrive as the page hands off to verification.
                    # Only the authenticated inbox identifies the account; this event never does.
                    if self.post_scan_error_at is None:
                        self.post_scan_error_at = time.monotonic()
                    self.report("post_scan_check")
                else:
                    self.failed = True
                    self.report("provider_error")
            elif path.endswith("/get_qrcode") and response.request == generation:
                expiry = int(data.get("expire_time") or 0)
                if expiry > 0:
                    self.expiry = expiry
                    self.report("issued")
            elif status in ("scanned", "confirmed", "confirmed_login"):
                self.native_wait_until = 0
                self.post_scan_error_at = None
                self.check_unavailable = False
                self.scanned = True
                self.report("scanned" if status == "scanned" else "confirmed")
            elif (self.check_unavailable or self.native_wait_until) and status in ("new", "waiting", "pending"):
                self.check_unavailable = False
                self.native_wait_until = 0
                self.report("waiting")
        except (AttributeError, TypeError, ValueError, BrowserError):
            # Navigation or cancellation can dispose an in-flight response.
            pass

    async def close(self):
        self.page.remove_listener("request", self.requested)
        self.page.remove_listener("response", self.responded)
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)

    def remaining(self):
        return max(0, self.expiry - time.time()) if self.expiry is not None else None
