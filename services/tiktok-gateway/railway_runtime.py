"""Single Railway browser slot. Only the owner's admitted account can use the pilot."""
import asyncio
import base64
import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import web
from playwright.async_api import Error as BrowserError

from browser_slot import open_browser
from journal import Conflict, Journal
from private_api import application
from profiles import ProfileVault
from qr_login import QRPage
from web_history import (LIST, THREAD, handle, open_thread, sync_open_thread,
                         sync_thread_list)

INBOX = "https://www.tiktok.com/business-suite/messages"
LOGIN = "https://www.tiktok.com/login/qrcode"
SELF = 'a[data-e2e="nav-profile"][href*="/@"], a[data-e2e="profile-icon"][href*="/@"], [data-e2e="profile-icon"] a[href*="/@"]'
QR = '[data-e2e="qr-code"] canvas, [data-e2e="qr-code"] img, [data-e2e="qr-code"] svg'
VERIFICATION = ':is([data-e2e="captcha"], iframe[src*="captcha"], input[autocomplete="one-time-code"]):visible'
EMPTY = '[data-e2e="dm-empty-conversation-list"], [data-e2e="dm-new-empty-inbox"]'
EDITOR = '[data-e2e="message-input-area"] [contenteditable="true"], [data-e2e="dm-new-input"] [contenteditable="true"], [contenteditable="true"][role="textbox"]'
SEND = 'button[data-e2e="message-send"], [data-e2e="dm-new-send-btn"][role="button"], button[aria-label="Send"]'
log = logging.getLogger(__name__)
CARD_LEASE_SECONDS = 35


class PairingPostponed(Exception):
    """The browser must close and release the slot before any waiting starts."""


def first_party(url):
    parts = urlsplit(url)
    return parts.scheme == "https" and parts.hostname == "www.tiktok.com" and parts.port in (None, 443)


async def identity(page):
    if not first_party(page.url):
        raise Conflict("Unexpected browser origin")
    links = await page.locator(SELF).evaluate_all("items => items.map(item => item.getAttribute('href'))")
    handles = {handle(link) for link in links}
    return handles.pop() if len(handles) == 1 else None


async def inbox_frame(page):
    async with asyncio.timeout(15):
        while True:
            candidates = []
            for frame in page.frames:
                if first_party(frame.url) and (await frame.locator(THREAD).first.is_visible()
                                               or await frame.locator(EMPTY).first.is_visible()):
                    candidates.append(frame)
            if len(candidates) == 1:
                return candidates[0]
            await asyncio.sleep(.3)


class RailwayBrowser:
    def __init__(self, journal, scope, vault, owner, peer, *, browser=open_browser):
        self.journal, self.scope, self.vault = journal, scope, vault
        self.owner, self.peer = handle("/@" + owner), handle("/@" + peer)
        if self.owner == self.peer:
            raise ValueError("Use separate pilot accounts")
        self.browser = browser
        self.slot = asyncio.Lock()
        self.pairing = None
        self.qr = None
        self.qr_expiry = None
        self.card = None
        self.lease = None
        self.closed_cards = {}
        self.last_pairing = None
        self.state = "resuming" if vault.exists(*scope) else "disconnected"
        self.pause_reason, self.retry_at = journal.pairing_pause(*scope)
        self.retry_ready = None
        if self.retry_at > time.time():
            self.state = "login_required"
        self.after = ""

    def status(self, card=None):
        if self.card is not None and self.card != card:
            return {"state": "pairing_elsewhere", "handle": self.owner}
        now = time.time()
        remaining = max(0, self.qr_expiry - now) if self.qr_expiry else 0
        visible = self.state == "pairing" and self.retry_at <= now and remaining > 0 and self.qr is not None
        result = {"state": self.state, "handle": self.owner, "qr": self.qr if visible else None,
                  "qr_remaining_ms": int(remaining * 1000) if visible else None}
        if self.last_pairing is not None:
            result["last_pairing"] = self.last_pairing.copy()
        if self.retry_at > now:
            result.update(retry_reason=self.pause_reason, retry_remaining_ms=int((self.retry_at - now) * 1000) + 1,
                          retry_scheduled=self.retry_ready is not None)
        return result

    def touch(self, card):
        if card and self.card == card and self.pairing and not self.pairing.done():
            self.lease.cancel()
            self.lease = asyncio.get_running_loop().call_later(CARD_LEASE_SECONDS, self.expire_card, card)
            if self.retry_ready is not None and time.time() >= self.retry_at:
                self.retry_ready.set()
        return self.status(card)

    def expire_card(self, card, reason="heartbeat_expired"):
        if self.card == card and self.pairing and not self.pairing.done():
            self.last_pairing["end"] = reason
            self.state = "login_required" if self.retry_at > time.time() else self.before_pairing
            self.qr = self.qr_expiry = None
            self.pairing.cancel()

    async def close_card(self, card):
        now = time.monotonic()
        self.closed_cards = {key: end for key, end in self.closed_cards.items() if end > now}
        self.closed_cards[card] = now + CARD_LEASE_SECONDS
        if self.card == card:
            self.expire_card(card, "card_closed")
            await self.stop()
        return self.status(card)

    @asynccontextmanager
    async def page(self):
        from playwright.async_api import async_playwright
        opened = False
        try:
            async with self.slot, async_playwright() as api, self.browser(api.chromium, self.vault, *self.scope) as context:
                page = context.pages[0] if context.pages else await context.new_page()
                opened = True
                yield page
        except Exception:
            if not opened:
                self.state = "browser_unavailable"
            raise

    def connect(self, card):
        if self.closed_cards.get(card, 0) > time.monotonic():
            raise Conflict("Card has closed")
        if self.retry_at > time.time():
            return self.status(card)
        if self.state in ("disconnected","login_required","browser_unavailable") and (not self.pairing or self.pairing.done()):
            self.card = card
            self.before_pairing = self.state
            self.last_pairing = {"site_event": "not_observed", "scan_reported": False, "end": "pending"}
            self.state = "pairing"
            self.pairing = asyncio.create_task(self.pair())
            self.lease = asyncio.get_running_loop().call_later(CARD_LEASE_SECONDS, self.expire_card, card)
        return self.status(card)

    async def pair(self):
        try:
            try:
                await self.authenticate()
            except PairingPostponed:
                # Only the observed temporary status-check error is eligible for one retry.
                # No Chromium, QR renewal or TikTok requests while the card waits.
                if self.pause_reason != "scan_try_later":
                    raise
                # Require a fresh owner-card read after the deadline. A stale lease,
                # or another tab merely observing the account, cannot restart login.
                self.retry_ready = asyncio.Event()
                await self.retry_ready.wait()
                self.retry_ready = None
                self.last_pairing["site_event"] = "not_observed"
                self.last_pairing["scan_reported"] = False
                await self.authenticate()
            self.journal.enable(*self.scope)
            self.pause_reason, self.retry_at = None, 0
            self.state = "connected"
            self.last_pairing["end"] = "connected"
        except Exception as exc:
            if self.state != "browser_unavailable":
                self.state = "login_required"
            self.last_pairing["end"] = self.state
            log.warning("TikTok pairing requires owner attention (%s)", type(exc).__name__)
        finally:
            self.release_card()

    async def authenticate(self):
        async with self.page() as page:
            if self.vault.exists(*self.scope):
                await page.goto(INBOX, wait_until="domcontentloaded")
            if not first_party(page.url) or await identity(page) != self.owner:
                await self.await_scan(page)
            self.state = "confirming"
            self.qr = self.qr_expiry = None
            await page.goto(INBOX, wait_until="domcontentloaded")
            await self.check_login_page(page)
            await page.locator(f':is({SELF}):visible, {VERIFICATION}').first.wait_for(timeout=12000)
            await self.check_login_page(page)
            if await identity(page) != self.owner:
                raise Conflict("Unverified inbox account")

    def release_card(self):
        if self.lease:
            self.lease.cancel()
        self.lease = self.card = self.qr = self.qr_expiry = None
        self.retry_ready = None

    def postpone_pairing(self, reason, until):
        self.qr = self.qr_expiry = None
        self.pause_reason, self.retry_at = reason, max(self.retry_at, until)
        self.journal.postpone_pairing(*self.scope, reason, self.retry_at)

    async def check_login_page(self, page):
        if not first_party(page.url) or await page.locator(VERIFICATION).first.is_visible():
            self.last_pairing["site_event"] = "verification_required"
            raise Conflict("Login requires platform verification")

    async def await_scan(self, page):
        def report(event):
            # Keep only a small, fixed vocabulary in memory. Never store the response or QR.
            self.last_pairing["site_event"] = event
            if event in ("scanned", "confirmed"):
                self.last_pairing["scan_reported"] = True
            if observation.pause_reason:
                self.postpone_pairing(observation.pause_reason, observation.retry_at)

        observation = QRPage(page, report)
        try:
            await page.goto(LOGIN, wait_until="domcontentloaded")
            started = time.monotonic()
            saw_valid_qr = False
            while True:
                try:
                    await self.check_login_page(page)
                    if observation.pause_reason:
                        raise PairingPostponed()
                    if observation.failed:
                        raise Conflict("Login declined or unavailable")
                    who = await identity(page)
                except BrowserError as exc:
                    if "navigation" in str(exc).lower() or "context was destroyed" in str(exc).lower():
                        await asyncio.sleep(.3)
                        continue
                    raise
                if who:
                    if who != self.owner:
                        raise Conflict("Wrong account")
                    return
                if observation.scanned or "/login" not in urlsplit(page.url).path:
                    if self.state != "confirming":
                        started = time.monotonic()
                    self.state = "confirming"
                    self.qr = self.qr_expiry = None
                    if time.monotonic() - started > 90:
                        raise TimeoutError("Account confirmation timed out")
                elif observation.remaining() == 0:
                    # Reload the native login page only after TikTok's own deadline.
                    if observation.check_unavailable:
                        observation.postpone("provider_busy")
                        raise PairingPostponed()
                    if not saw_valid_qr:
                        raise Conflict("TikTok issued no usable QR")
                    saw_valid_qr = False
                    self.qr = self.qr_expiry = None
                    observation.expiry = None
                    started = time.monotonic()
                    await page.goto(LOGIN, wait_until="domcontentloaded")
                else:
                    qr = page.locator(QR)
                    if observation.expiry and await qr.count() == 1 and await qr.is_visible():
                        self.state = "pairing"
                        if self.qr_expiry != observation.expiry or not self.qr:
                            expiry = observation.expiry
                            image = await qr.screenshot(type="png", timeout=3000)
                            if observation.expiry == expiry and not observation.scanned and not observation.failed:
                                self.qr = base64.b64encode(image).decode("ascii")
                                self.qr_expiry = expiry
                                saw_valid_qr = True
                        started = time.monotonic()
                    else:
                        self.qr = self.qr_expiry = None
                        if time.monotonic() - started > 30:
                            raise TimeoutError("No usable QR with provider expiry")
                await asyncio.sleep(.4)
        finally:
            await observation.close()

    async def stop(self):
        if self.pairing and not self.pairing.done():
            self.pairing.cancel()
            await asyncio.gather(self.pairing, return_exceptions=True)
        self.release_card()

    async def disconnect(self):
        self.state = "disconnected"
        await self.stop()
        async with self.slot:
            await asyncio.to_thread(self.vault.forget, *self.scope)
        return self.status()

    async def sync_thread(self, frame, thread):
        await open_thread(frame, thread)
        known = self.journal.peer(*self.scope, thread)
        await sync_open_thread(frame, self.journal, *self.scope, self.owner, thread, known, remember_peer=True)
        return self.journal.peer(*self.scope, thread)

    async def run(self, job):
        if self.state not in ("resuming","connected","sync_error"):
            return
        async with self.page() as page:
            await page.goto(INBOX, wait_until="domcontentloaded")
            try:
                await page.locator(SELF).first.wait_for(timeout=12000)
                if await identity(page) != self.owner:
                    raise Conflict("Account changed")
            except Exception:
                self.state = "login_required"
                raise
            try:
                frame = await inbox_frame(page)
                if job["kind"] == "send":
                    target = job["thread"]
                    if await self.sync_thread(frame,target) != self.peer:
                        raise Conflict("Unapproved recipient")
                    editor, send = frame.locator(EDITOR), frame.locator(SEND)
                    if await editor.count() != 1 or await send.count() != 1:
                        raise Conflict("Unrecognised composer")
                    await editor.fill(job["body"])
                    selected = frame.locator(THREAD+'[aria-selected="true"]')
                    if (await identity(page) != self.owner or await selected.count() != 1
                            or await selected.get_attribute("data-conv-id") != target):
                        raise Conflict("Target changed")
                    # Single visible UI submission. A click is not a delivery receipt.
                    await send.click(timeout=5000)
                    self.journal.submitted(job)
                    await self.sync_thread(frame, target)
                else:
                    if await frame.locator(EMPTY).first.is_visible() and not await frame.locator(THREAD).first.is_visible():
                        self.state = "connected"
                        return
                    await sync_thread_list(frame, self.journal, *self.scope)
                    batch = self.journal.threads(*self.scope, self.after, 5)
                    if not batch:
                        self.after = ""
                        batch = self.journal.threads(*self.scope, "", 5)
                    partial = False
                    for item in batch:
                        self.after = item["thread"]
                        try:
                            await self.sync_thread(frame, self.after)
                        except (Conflict, LookupError, ValueError, TimeoutError):
                            partial = True
                    if partial:
                        self.state = "sync_error"
                        return
                self.state = "connected"
            except Exception:
                self.state = "sync_error"
                raise


async def health(request):
    return web.json_response({"status":"ok"})


def configured_application(env):
    if env.get("TIKTOK_AUTOMATION_APPROVED") != "1" and not env.get("TIKTOK_PILOT_TENANT_ID"):
        app = web.Application()
    else:
        scope = env["TIKTOK_PILOT_TENANT_ID"], env["TIKTOK_PILOT_ACCOUNT_ID"]
        path = Path(env.get("TIKTOK_GATEWAY_JOURNAL", "/data/tiktok.sqlite"))
        journal = Journal(path)
        journal.configure(*scope, int(env.get("TIKTOK_SYNC_INTERVAL", "120")))
        runtime = None
        if env.get("TIKTOK_AUTOMATION_APPROVED") == "1":
            key = base64.b64decode(env["TIKTOK_PROFILE_KEY"], validate=True)
            vault = ProfileVault(path.parent / "profiles", env.get("TIKTOK_SCRATCH","/dev/shm/tiktok"), key)
            runtime = RailwayBrowser(journal, scope, vault, env["TIKTOK_PILOT_HANDLE"], env["TIKTOK_TEST_PEER"])
        app = application(journal, *scope, env["TIKTOK_GATEWAY_TOKEN"], runtime=runtime,
                          transport=runtime.run if runtime else None, send_enabled=bool(runtime))
    app.router.add_get("/healthz", health)
    return app


if __name__ == "__main__":
    web.run_app(configured_application(os.environ), host=os.getenv("TIKTOK_GATEWAY_HOST") or ["0.0.0.0","::"],
                port=int(os.getenv("PORT","8080")), access_log=None)
