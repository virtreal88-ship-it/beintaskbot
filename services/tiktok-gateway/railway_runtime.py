"""Single Railway browser slot. Only the owner's admitted account can use the pilot."""
import asyncio
import base64
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import web
from playwright.async_api import Error as BrowserError

from browser_slot import open_browser
from journal import Conflict, Journal
from private_api import application
from profiles import ProfileVault
from web_history import (LIST, THREAD, handle, open_thread, sync_open_thread,
                         sync_thread_list)

INBOX = "https://www.tiktok.com/business-suite/messages"
LOGIN = "https://www.tiktok.com/login/qrcode"
SELF = 'a[data-e2e="nav-profile"][href*="/@"], a[data-e2e="profile-icon"][href*="/@"], [data-e2e="profile-icon"] a[href*="/@"]'
QR = '[data-e2e="qr-code"] canvas, [data-e2e="qr-code"] img, [data-e2e="qr-code"] svg'
EMPTY = '[data-e2e="dm-empty-conversation-list"], [data-e2e="dm-new-empty-inbox"]'
EDITOR = '[data-e2e="message-input-area"] [contenteditable="true"], [data-e2e="dm-new-input"] [contenteditable="true"], [contenteditable="true"][role="textbox"]'
SEND = 'button[data-e2e="message-send"], [data-e2e="dm-new-send-btn"][role="button"], button[aria-label="Send"]'
log = logging.getLogger(__name__)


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
        self.state = "resuming" if vault.exists(*scope) else "disconnected"
        self.after = ""

    def status(self):
        return {"state": self.state, "handle": self.owner, "qr": self.qr if self.state == "pairing" else None}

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

    def connect(self):
        if self.state not in ("connected","pairing") and (not self.pairing or self.pairing.done()):
            self.state = "pairing"
            self.pairing = asyncio.create_task(self.pair())
        return self.status()

    async def pair(self):
        try:
            async with asyncio.timeout(180), self.page() as page:
                if self.vault.exists(*self.scope):
                    await page.goto(INBOX, wait_until="domcontentloaded")
                if not first_party(page.url) or await identity(page) != self.owner:
                    await page.goto(LOGIN, wait_until="domcontentloaded")
                    while True:
                        if not first_party(page.url):
                            raise Conflict("Unexpected login origin")
                        if await page.locator('[data-e2e="captcha"], iframe[src*="captcha"]').first.is_visible():
                            raise Conflict("Login requires platform verification")
                        try:
                            who = await identity(page)
                        except BrowserError as exc:
                            if "navigation" in str(exc).lower() or "context was destroyed" in str(exc).lower():
                                await asyncio.sleep(.3)
                                continue
                            raise
                        if who:
                            if who != self.owner:
                                raise Conflict("Wrong account")
                            break
                        qr = page.locator(QR)
                        if await qr.count() == 1 and await qr.is_visible():
                            image = await qr.screenshot(type="png", timeout=3000)
                            self.qr = base64.b64encode(image).decode("ascii")
                        else:
                            self.qr = None
                        if "/login" not in urlsplit(page.url).path and self.qr is None:
                            await page.locator(SELF).first.wait_for(timeout=12000)
                        await asyncio.sleep(1)
                await page.goto(INBOX, wait_until="domcontentloaded")
                await page.locator(SELF).first.wait_for(timeout=12000)
                if await identity(page) != self.owner:
                    raise Conflict("Unverified inbox account")
            self.journal.enable(*self.scope)
            self.state = "connected"
        except Exception as exc:
            if self.state != "browser_unavailable":
                self.state = "login_required"
            log.warning("TikTok pairing requires owner attention (%s)", type(exc).__name__)
        finally:
            self.qr = None

    async def stop(self):
        if self.pairing and not self.pairing.done():
            self.pairing.cancel()
            await asyncio.gather(self.pairing, return_exceptions=True)
        self.qr = None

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
