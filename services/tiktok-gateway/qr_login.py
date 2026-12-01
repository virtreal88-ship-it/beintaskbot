"""Observe the first-party login page's QR lifecycle without issuing passport requests."""
import asyncio
import time
from urllib.parse import urlsplit
from playwright.async_api import Error as BrowserError


class QRPage:
    def __init__(self, page):
        self.page = page
        self.expiry = None
        self.scanned = False
        self.failed = False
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

    async def read(self, response, path, generation):
        try:
            if not response.ok:
                if response.status in (401, 403, 429):
                    self.failed = True
                return
            data = (await response.json()).get("data")
            if generation != self.request or not isinstance(data, dict):
                return
            if path.endswith("/get_qrcode") and response.request == generation:
                expiry = int(data.get("expire_time") or 0)
                if expiry > 0:
                    self.expiry = expiry
            elif data.get("status") in ("scanned", "confirmed", "confirmed_login"):
                self.scanned = True
            elif data.get("status") == "expired" and not self.scanned:
                self.expiry = 0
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
