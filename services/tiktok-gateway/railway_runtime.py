"""Single Railway browser slot. Only the owner's admitted account can use the pilot."""
import asyncio
import base64
import hmac
import json
import logging
import os
import re
import time
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import ClientSession, ClientTimeout, web
from playwright.async_api import Error as BrowserError, TimeoutError as BrowserTimeout

from browser_slot import open_browser
from journal import Conflict, Journal
from owner_desktop import OWNER_LOGIN_SECONDS, owner_desktop
from private_api import application
from profiles import ProfileVault
from qr_login import QRPage
from web_history import (LIST, THREAD, PendingMessageIdentity, capture_media, handle, inbox_head, open_thread, sync_open_thread,
                         sync_thread_list)

INBOX = "https://www.tiktok.com/business-suite/messages"
LOGIN = "https://www.tiktok.com/login/qrcode"
PASSWORD_LOGIN = "https://www.tiktok.com/login/phone-or-email/email"
SELF = 'a[data-e2e="nav-profile"][href*="/@"], a[data-e2e="profile-icon"][href*="/@"], [data-e2e="profile-icon"] a[href*="/@"]'
SUITE_AVATAR = ".tiktok-sdk-menu-wrapper .tiktok-sdk-icon-wrap.avatar"
SUITE_INBOX_TAB = "#web_message_tab.active"
QR = '[data-e2e="qr-code"] canvas, [data-e2e="qr-code"] img, [data-e2e="qr-code"] svg'
VERIFICATION = ':is([data-e2e="captcha"], iframe[src*="captcha"], input[autocomplete="one-time-code"]):visible'
EMPTY = '[data-e2e="dm-empty-conversation-list"], [data-e2e="dm-new-empty-inbox"]'
EDITOR = '[data-e2e="message-input-area"] [contenteditable="true"], [data-e2e="dm-new-input"] [contenteditable="true"], [contenteditable="true"][role="textbox"]'
SEND = 'button[data-e2e="message-send"], [data-e2e="dm-new-send-btn"][role="button"], button[aria-label="Send"]'
log = logging.getLogger(__name__)
CARD_LEASE_SECONDS = 35
POST_SCAN_HANDOFF_SECONDS = 60
OWNER_PROOF_RECHECK_SECONDS = 5


class PairingPostponed(Exception):
    """The browser must close and release the slot before any waiting starts."""


def check_qr_result(observation):
    if observation.pause_reason:
        raise PairingPostponed()
    if observation.failed:
        raise Conflict("QR login declined or unavailable")


def first_party(url):
    parts = urlsplit(url)
    return parts.scheme == "https" and parts.hostname == "www.tiktok.com" and parts.port in (None, 443)


def login_origin(url):
    parts = urlsplit(url)
    return (parts.scheme == "https" and parts.port in (None, 443) and parts.username is None and
            parts.hostname in ("www.tiktok.com", "tiktok.com", "accounts.tiktok.com", "login.tiktok.com"))


async def identity(page):
    if not first_party(page.url):
        raise Conflict("Unexpected browser origin")
    links = await page.locator(SELF).evaluate_all("items => items.map(item => item.getAttribute('href'))")
    handles = {handle(link) for link in links}
    return handles.pop() if len(handles) == 1 else None


def navigation_changed(exc):
    return "navigation" in str(exc).lower() or "context was destroyed" in str(exc).lower()


def on_inbox(page):
    return first_party(page.url) and urlsplit(page.url).path.rstrip("/") in ("/business-suite/messages", "/messages")


async def suite_menu_identity(page):
    avatar = page.locator(SUITE_AVATAR)
    trigger = avatar.locator(".tiktok-sdk-tiktok-header-avatar:visible")
    profile = avatar.locator(".header-setting-wrap a.option.profile:visible")
    try:
        await trigger.first.wait_for(state="visible",timeout=4000)
        if await trigger.count()!=1:
            return None
        if not await profile.first.is_visible():
            await trigger.hover(timeout=3000)
            try:
                await profile.first.wait_for(timeout=800)
            except BrowserTimeout:
                await trigger.click(timeout=3000)
                await profile.first.wait_for(timeout=3000)
        if (await profile.count() != 1 or not on_inbox(page)
                or not await page.locator(SUITE_INBOX_TAB).is_visible()
                or await page.locator(VERIFICATION).first.is_visible()):
            return None
        return handle(await profile.get_attribute("href") or "")
    except (BrowserTimeout, ValueError):
        return None


async def inbox_identity(page, owner):
    """Business Suite can display only an avatar in its account menu."""
    if not on_inbox(page) or await page.locator(VERIFICATION).first.is_visible():
        return None
    who = await identity(page)
    if who:
        return who
    # Wait for the private inbox to render before opening the profile. A redirect
    # to login or an access error can briefly keep the inbox URL in the address bar.
    try:
        await inbox_frame(page, allow_business_shell=True)
    except TimeoutError:
        return None
    if not on_inbox(page) or await page.locator(VERIFICATION).first.is_visible():
        return None
    who = await identity(page)
    if who:
        return who
    if (urlsplit(page.url).path.rstrip("/") == "/business-suite/messages"
            and await page.locator(SUITE_INBOX_TAB).is_visible()
            and await page.locator(SUITE_AVATAR).count()):
        who=await suite_menu_identity(page)
        if who or not on_inbox(page) or await page.locator(VERIFICATION).first.is_visible():
            return who
        # The Business Suite shell can paint before the account menu is usable.
        # Re-read only the visible menu in this tab, preserving all verification gates.
        return await suite_menu_identity(page)
    # Inspect the ordinary profile in the same browser session. A public profile
    # or its username alone is visible to anyone. Only its owner can edit it.
    profile = await page.context.new_page()
    profile_url = "https://www.tiktok.com/@" + owner
    try:
        edit = profile.locator('[data-e2e="edit-profile-entrance"]:visible')
        title = profile.locator('[data-e2e="user-title"]:visible')
        try:
            response = await profile.goto(profile_url, wait_until="domcontentloaded", timeout=10000)
            if (not response or not response.ok or not first_party(profile.url)
                    or urlsplit(profile.url).path.rstrip("/") != "/@" + owner):
                return None
            await edit.first.wait_for(timeout=5000)
        except BrowserTimeout:
            return None
        if (not first_party(profile.url) or urlsplit(profile.url).path.rstrip("/") != "/@" + owner
                or await edit.count() != 1 or await title.count() != 1
                or (await title.inner_text()).strip().lstrip("@").lower() != owner
                or await profile.locator(VERIFICATION).first.is_visible()):
            return None
        if on_inbox(page) and not await page.locator(VERIFICATION).first.is_visible():
            return await identity(page) or owner
        return None
    finally:
        await profile.close()


async def inbox_frame(page, *, allow_business_shell=False):
    async with asyncio.timeout(15):
        while True:
            candidates = []
            for frame in page.frames:
                if not first_party(frame.url):
                    continue
                if (allow_business_shell and frame == page.main_frame and on_inbox(page)
                        and await frame.locator(SUITE_INBOX_TAB).is_visible()
                        and await frame.locator("#web_comment_tab").is_visible()
                        and await frame.locator(SUITE_AVATAR).count()):
                    return frame
                if await frame.locator(THREAD).first.is_visible() or await frame.locator(EMPTY).first.is_visible():
                    candidates.append(frame)
                elif (allow_business_shell and on_inbox(page)
                      and await frame.get_by_role("heading", name="Messages", exact=True).first.is_visible()
                      and await frame.get_by_text("Unread only", exact=True).first.is_visible()):
                    return frame
            if len(candidates) == 1:
                return candidates[0]
            await asyncio.sleep(.3)


class RailwayBrowser:
    def __init__(self, journal, scope, vault, owner, peer, *, browser=open_browser, desktop=None, dispatch_access=None):
        self.journal, self.scope, self.vault = journal, scope, vault
        self.owner, self.peer = handle("/@" + owner), handle("/@" + peer)
        if self.owner == self.peer:
            raise ValueError("Use separate pilot accounts")
        self.dispatch_access = dispatch_access
        self.browser = browser
        self.desktop = desktop
        self.window_key = None
        self.window_ready = False
        self.window_opened = False
        self.login_deadline = 0
        self.slot = asyncio.Lock()
        self.job_lock = asyncio.Lock()
        self.job_context = self.job_tab = self.idle_close = None
        self.job_opened = 0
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
        self.head_cursor = 0
        self.next_full_list_scan = 0
        self.inbox_order = {}
        self.last_history_batch = None
        self.requested_history = None
        self.older_requests = {}
        self.older_complete = set()

    def status(self, card=None):
        if self.card is not None and self.card != card:
            return {"state": "pairing_elsewhere", "handle": self.owner}
        now = time.time()
        remaining = max(0, self.qr_expiry - now) if self.qr_expiry else 0
        visible = self.state == "pairing" and self.retry_at <= now and remaining > 0 and self.qr is not None
        result = {"state": self.state, "handle": self.owner, "qr": self.qr if visible else None,
                  "qr_remaining_ms": int(remaining * 1000) if visible else None}
        if self.desktop:
            result["server_sign_in"] = True
        if self.last_history_batch is not None and self.state in ("sync_error","connected"):
            result["history_batch"] = self.last_history_batch.copy()
        if self.last_pairing is not None:
            result["last_pairing"] = self.last_pairing.copy()
        if card and self.card == card and self.window_ready and self.window_key:
            remaining_ms = self.window_remaining_ms()
            if remaining_ms > 0:
                result.update(owner_window=True, window_remaining_ms=remaining_ms)
        if self.retry_at > now:
            result.update(retry_reason=self.pause_reason, retry_remaining_ms=int((self.retry_at - now) * 1000) + 1,
                          retry_scheduled=self.retry_ready is not None)
        return result

    def touch(self, card):
        if card and self.card == card and self.pairing and not self.pairing.done():
            self.lease.cancel()
            # A backgrounded owner card can have its timers throttled while the viewer is in front.
            lease = 100 if self.window_opened else CARD_LEASE_SECONDS
            self.lease = asyncio.get_running_loop().call_later(lease, self.expire_card, card)
            if self.retry_ready is not None and time.time() >= self.retry_at:
                self.retry_ready.set()
        return self.status(card)

    def window_access(self, card):
        if (not card or self.card != card or not self.window_ready or not self.window_key
                or self.window_remaining_ms() <= 0):
            raise Conflict("Owner window is closed")
        self.window_opened = True
        self.touch(card)
        return {"window_key": self.window_key}

    def window_remaining_ms(self):
        return max(0, int((self.login_deadline - asyncio.get_running_loop().time()) * 1000))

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
            async with self.slot, AsyncExitStack() as stack:
                api = await stack.enter_async_context(async_playwright())
                kwargs = {}
                interactive = self.desktop and asyncio.current_task() is self.pairing
                if interactive:
                    env, self.window_key = await stack.enter_async_context(self.desktop())
                    kwargs = {"display_env": env, "headless": False}
                context = await stack.enter_async_context(self.browser(api.chromium, self.vault, *self.scope, **kwargs))
                page = context.pages[0] if context.pages else await context.new_page()
                opened = True
                try:
                    yield page
                finally:
                    if interactive:
                        self.window_ready = False
                        self.window_key = None
        except BlockingIOError:
            if not opened and self.vault.exists(*self.scope) and self.state in ("connected","sync_error","resuming"):
                self.state="resuming"
            raise
        except Exception:
            if not opened:
                self.state = "browser_unavailable"
            raise

    async def _release_job_page(self):
        if self.idle_close is not None:
            self.idle_close.cancel()
            self.idle_close = None
        context, self.job_context = self.job_context, None
        self.job_tab = None
        if context is not None:
            await context.__aexit__(None, None, None)

    async def close_job_page(self, idle_handle=None):
        async with self.job_lock:
            if idle_handle is None or idle_handle is self.idle_close:
                await self._release_job_page()

    @asynccontextmanager
    async def job_page(self):
        # Keep the one existing slot just long enough to hand it to a pending job.
        # Pairing and phone reads use the original, exclusive page context.
        async with self.job_lock:
            if self.idle_close is not None:
                self.idle_close.cancel()
                self.idle_close = None
            if self.job_tab is not None and (self.job_tab.is_closed() or time.monotonic()-self.job_opened > 90):
                await self._release_job_page()
            if self.job_tab is None:
                context = self.page()
                self.job_tab = await context.__aenter__()
                self.job_context = context
                self.job_opened = time.monotonic()
            try:
                yield self.job_tab
            except asyncio.CancelledError:
                # A preempted sync is read-only. The next send verifies owner, thread and peer again.
                raise
            except Exception:
                await self._release_job_page()
                raise
            finally:
                if self.job_context is not None:
                    # Cover a normal 15s poll without launching Chrome again. The
                    # profile still closes after idle time or 90s of continuous use.
                    handle = asyncio.get_running_loop().call_later(
                        18, lambda: asyncio.create_task(self.close_job_page(handle)))
                    self.idle_close = handle

    def connect(self, card):
        if self.closed_cards.get(card, 0) > time.monotonic():
            raise Conflict("Card has closed")
        if self.retry_at > time.time():
            return self.status(card)
        if self.state in ("disconnected","login_required","browser_unavailable") and (not self.pairing or self.pairing.done()):
            self.card = card
            self.before_pairing = self.state
            self.last_pairing = {"site_event": "not_observed", "scan_reported": False, "end": "pending"}
            self.state = "confirming" if self.desktop else "pairing"
            self.pairing = asyncio.create_task(self.pair())
            self.lease = asyncio.get_running_loop().call_later(CARD_LEASE_SECONDS, self.expire_card, card)
        return self.status(card)

    async def pair(self):
        try:
            await self.close_job_page()
            try:
                await self.timed_login()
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
                await self.timed_login()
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

    async def timed_login(self):
        limit = asyncio.timeout(OWNER_LOGIN_SECONDS)
        self.login_deadline = limit.when()
        self.window_opened = False
        try:
            async with limit:
                await self.authenticate()
        except TimeoutError:
            if limit.expired() and self.window_opened and self.last_pairing["site_event"] != "inbox_owner_unverified":
                self.last_pairing["site_event"] = "owner_window_expired"
            raise
        finally:
            self.login_deadline = 0
            self.window_opened = False

    async def authenticate(self):
        async with self.page() as page:
            if self.vault.exists(*self.scope):
                await page.goto(INBOX, wait_until="domcontentloaded")
                await self.check_login_page(page)
                if await inbox_identity(page, self.owner) == self.owner:
                    return
            if self.desktop:
                # Only the owner enters credentials on TikTok in the private viewer.
                self.last_pairing["site_event"] = "server_sign_in"
                await page.goto(PASSWORD_LOGIN, wait_until="domcontentloaded")
                self.window_ready = login_origin(page.url)
            else:
                await self.await_scan(page)
                if not on_inbox(page):
                    await page.goto(INBOX, wait_until="domcontentloaded")
            self.state = "confirming"
            self.qr = self.qr_expiry = None
            await self.check_login_page(page)
            if not self.window_key and not on_inbox(page):
                await page.locator(f':is({SELF}):visible, {VERIFICATION}').first.wait_for(timeout=12000)
            returned_to_inbox = False
            next_owner_check = 0.0
            while True:
                try:
                    await self.check_login_page(page)
                    who = await identity(page) if first_party(page.url) else None
                    if not who and on_inbox(page) and time.monotonic() >= next_owner_check:
                        who = await inbox_identity(page, self.owner)
                        next_owner_check = time.monotonic() + OWNER_PROOF_RECHECK_SECONDS
                        if not who:
                            self.last_pairing["site_event"] = "inbox_owner_unverified"
                except BrowserError as exc:
                    if not navigation_changed(exc):
                        raise
                    await asyncio.sleep(.3)
                    continue
                if who and who != self.owner:
                    raise Conflict("Unverified inbox account")
                if who == self.owner:
                    if on_inbox(page):
                        return
                    if not returned_to_inbox and "/login" not in urlsplit(page.url).path:
                        returned_to_inbox = True
                        await page.goto(INBOX, wait_until="domcontentloaded")
                        continue
                if not self.window_key:
                    raise Conflict("Unverified inbox account")
                self.window_ready = login_origin(page.url)
                await asyncio.sleep(.4)

    def release_card(self):
        if self.lease:
            self.lease.cancel()
        self.lease = self.card = self.qr = self.qr_expiry = None
        self.window_opened = False
        self.window_ready = False
        self.window_key = None
        self.retry_ready = None

    def postpone_pairing(self, reason, until):
        self.qr = self.qr_expiry = None
        self.pause_reason, self.retry_at = reason, max(self.retry_at, until)
        self.journal.postpone_pairing(*self.scope, reason, self.retry_at)

    async def check_login_page(self, page, observation=None):
        if not login_origin(page.url):
            raise Conflict("Unexpected login origin")
        while await page.locator(VERIFICATION).first.is_visible():
            if observation:
                check_qr_result(observation)
            self.last_pairing["site_event"] = "verification_required"
            if observation and observation.post_scan_error_at is not None:
                # Give the page time to finish its own navigation after the owner submits.
                observation.post_scan_error_at = time.monotonic()
            if not self.window_key:
                raise Conflict("Login requires platform verification")
            self.window_ready = True
            self.state = "confirming"
            self.qr = self.qr_expiry = None
            await asyncio.sleep(.4)
            if not login_origin(page.url):
                raise Conflict("Unexpected login origin")

    async def await_scan(self, page):
        def report(event):
            # Keep only a small, fixed vocabulary in memory. Never store the response or QR.
            self.last_pairing["site_event"] = event
            if observation.provider_phase and event in ("post_scan_check", "provider_error", "provider_busy", "native_wait"):
                self.last_pairing["qr_phase"] = observation.provider_phase
                if observation.provider_code is not None:
                    self.last_pairing["qr_error_code"] = observation.provider_code
            if event in ("scanned", "confirmed"):
                self.last_pairing["scan_reported"] = True
            if observation.pause_reason:
                self.postpone_pairing(observation.pause_reason, observation.retry_at)

        observation = QRPage(page, report, native_window=bool(self.window_key))
        try:
            await page.goto(LOGIN, wait_until="domcontentloaded")
            started = time.monotonic()
            saw_valid_qr = False
            while True:
                try:
                    check_qr_result(observation)
                    self.window_ready = bool(self.window_key and login_origin(page.url))
                    await self.check_login_page(page, observation)
                    who = await identity(page) if first_party(page.url) else None
                except BrowserError as exc:
                    if navigation_changed(exc):
                        await asyncio.sleep(.3)
                        continue
                    raise
                if who or on_inbox(page):
                    # A navigation can dispose an old QR response without finishing its body.
                    # Process callbacks already queued, then verify the account again in the inbox.
                    await asyncio.sleep(0)
                    check_qr_result(observation)
                    if who and who != self.owner:
                        raise Conflict("Wrong account")
                    return
                if observation.post_scan_error_at is not None:
                    self.qr = self.qr_expiry = None
                    self.state = "confirming"
                    # Once the owner requests the viewer, the same first-party page stays
                    # available until the existing login deadline. No new QR or navigation.
                    if not self.window_opened and time.monotonic() - observation.post_scan_error_at >= POST_SCAN_HANDOFF_SECONDS:
                        report("post_scan_unconfirmed")
                        raise Conflict("Scanned QR did not lead to a verified browser login")
                    await asyncio.sleep(.4)
                    continue
                if observation.scanned or "/login" not in urlsplit(page.url).path:
                    if self.state != "confirming":
                        started = time.monotonic()
                    self.state = "confirming"
                    self.qr = self.qr_expiry = None
                    if not self.window_ready and time.monotonic() - started > 90:
                        raise TimeoutError("Account confirmation timed out")
                elif observation.remaining() == 0:
                    # Reload the native login page only after TikTok's own deadline.
                    if observation.native_wait_until:
                        self.qr = self.qr_expiry = None
                        self.state = "confirming"
                        await asyncio.sleep(.4)
                        continue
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
                        if not self.window_ready and time.monotonic() - started > 30:
                            raise TimeoutError("No usable QR with provider expiry")
                await asyncio.sleep(.4)
        finally:
            if observation.native_wait_until and not observation.failed:
                self.postpone_pairing("scan_try_later", observation.native_wait_until)
            await observation.close()

    async def stop(self):
        await self.close_job_page()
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

    async def phone(self, thread):
        if (self.state not in ("connected","sync_error")
                or not self.journal.knows_thread(*self.scope,thread)):
            raise Conflict("Conversation unavailable")
        async with asyncio.timeout(80), self.job_page() as page:
            if self.state not in ("connected","sync_error"):
                raise Conflict("Account state changed")
            await page.goto(INBOX,wait_until="domcontentloaded",timeout=12000)
            if await inbox_identity(page,self.owner)!=self.owner:
                raise Conflict("Account changed")
            frame=await inbox_frame(page)
            await open_thread(frame,thread)
            header=frame.locator('[data-e2e="chat-uniqueid"]')
            await header.wait_for(state="visible",timeout=5000)
            peer=handle("/@"+(await header.inner_text()).strip().lstrip("@"))
            known=self.journal.peer(*self.scope,thread)
            if peer==self.owner or known and known!=peer:
                raise Conflict("Conversation identity changed")
            result=await visible_phone(page,frame,thread,peer)
            if known and (result.get("available") or result.get("absent")):
                await asyncio.to_thread(self.journal.update_verified_phone,*self.scope,thread,peer,result.get("phone"))
            return result

    async def sync_thread(self, frame, thread, *, read_older=False):
        await open_thread(frame, thread)
        known = self.journal.peer(*self.scope, thread)
        await sync_open_thread(frame, self.journal, *self.scope, self.owner, thread, known,
                               remember_peer=True, latest_first=not read_older, backfill=read_older)
        return self.journal.peer(*self.scope, thread)

    async def sync_inbox(self, frame):
        await asyncio.to_thread(self.journal.scan_phones,*self.scope)
        primed = self.journal.has_inbox_observations(*self.scope)
        head = await inbox_head(frame, self.journal, *self.scope, track_new=primed)
        self.inbox_order = {thread: rank for rank, thread in enumerate(head)}
        requested = self.requested_history
        older = next(iter(self.older_requests),None)
        visited = set()
        failed = 0

        async def sync_once(thread):
            nonlocal failed
            if thread in visited:
                return
            visited.add(thread)
            try:
                await self.sync_thread(frame, thread)
            except (LookupError, ValueError, TimeoutError, BrowserTimeout):
                failed += 1
                self.journal.resolve_activity(*self.scope,thread,False)
            else:
                self.journal.resolve_activity(*self.scope,thread,True)
                if frame is not None and not self.journal.has_queued_send(*self.scope):
                    try:
                        await capture_media(frame,self.journal,*self.scope,thread)
                        peer=self.journal.peer(*self.scope,thread)
                        if peer and self.journal.avatar_due(*self.scope,thread):
                            face=frame.locator(LIST).locator(f'a[href$="/@{peer}"] [data-e2e="chat-avatar"] img, [data-e2e="chat-avatar"] a[href$="/@{peer}"] img').last
                            image=None
                            if await face.count() and await face.evaluate("el=>el.complete && el.naturalWidth>0 && el.offsetWidth>0 && el.offsetWidth<=128 && el.offsetHeight<=128"):
                                image=await face.screenshot(type="png",timeout=1000)
                            self.journal.save_avatar(*self.scope,thread,peer,image)
                    except (LookupError,ValueError,BrowserError,TimeoutError):
                        pass

        # Revisit the top even when a second identical message has the same preview.
        # Rotate one more visible chat to catch unchanged previews outside the first three.
        rotating=[]
        if len(head)>3:
            rotating=[head[3+self.head_cursor%(len(head)-3)]]
            self.head_cursor+=1
        deadline = time.monotonic() + 18
        pending=self.journal.pending_threads(*self.scope,limit=4)
        deferred=self.journal.deferred_threads(*self.scope)
        hot = [thread for thread in pending if thread in self.inbox_order]
        archive = [thread for thread in pending if thread not in self.inbox_order]
        # A changed inbox row must never wait behind a slow historical scroll.
        for thread in hot+([requested] if requested else [])+head[:3]+rotating+archive:
            if thread in visited or (thread in deferred and thread!=requested):
                continue
            if time.monotonic() >= deadline or await asyncio.to_thread(self.journal.has_queued_send,*self.scope):
                if requested and requested not in visited and self.requested_history is None:
                    self.requested_history=requested
                self.last_history_batch={"checked":len(visited),"unavailable":failed}
                return failed == 0
            await sync_once(thread)
            if thread == requested and self.requested_history == requested:
                self.requested_history = None
        self.last_history_batch = {"checked":len(visited),"unavailable":failed}
        if await asyncio.to_thread(self.journal.has_queued_send,*self.scope):
            return failed == 0
        if older:
            try:
                await self.sync_thread(frame,older,read_older=True)
                self.older_complete.add(older)
            except (LookupError,ValueError,TimeoutError,BrowserTimeout):
                pass
            self.older_requests.pop(older,None)
        now=time.monotonic()
        full=now>=self.next_full_list_scan
        if not full and not older:
            return failed == 0
        try:
            await sync_thread_list(frame, self.journal, *self.scope, enqueue_new=primed, recent_only=not full)
        except (LookupError, Conflict, TimeoutError, BrowserTimeout):
            # The recent histories above have already been committed. A partial
            # directory scan has its own status and never invalidates those reads.
            self.last_history_batch["directory_incomplete"] = True
            if full:
                self.next_full_list_scan = now + 60
        else:
            if full:
                self.next_full_list_scan = now + 1800
        return failed == 0

    async def run(self, job):
        try:
            try:
                return await self._run(job)
            except (BrowserTimeout, TimeoutError, BrowserError):
                # Only initial read operations can be retried. All live access,
                # recipient and ownership checks run again in the new page.
                if (job["kind"] != "send" or job.get("_click_attempted")
                        or job.get("_stage") not in {"session", "owner", "history"}
                        or self.state not in {"connected", "sync_error", "resuming"}
                        or self.card is not None):
                    raise
                return await self._run(job)
        finally:
            if job["kind"] == "comment_reply":
                from comments import finish
                finish(self.journal,job,"cancelled")
            if job["kind"] == "send" and not job.get("_click_attempted"):
                self.journal.cancel_before_dispatch(job)

    async def wait_for_send_echo(self,frame,editor,job,previous,peer):
        # After the sole click Chromium can render the draft as a provisional bubble.
        # Retry only observation. A different route, unexpected markup or an expired
        # observation window leaves the original command submitted without a receipt.
        # Keep the sending tab alive while the ordinary web editor commits its draft.
        # A virtualized log can briefly be empty or lose its last row during commit.
        try:
            async with asyncio.timeout(40):
                while True:
                    draft = await editor.evaluate("""el=>{
                      const copy=el.cloneNode(true);
                      copy.querySelectorAll('[contenteditable=false],[data-placeholder]:not([contenteditable]),[aria-hidden=true]').forEach(n=>n.remove());
                      return copy.textContent.trim();
                    }""")
                    if not draft:
                        try:
                            await sync_open_thread(frame, self.journal, *self.scope, self.owner,
                                                   job["thread"], peer, latest_first=True)
                        except (PendingMessageIdentity, LookupError, BrowserTimeout):
                            pass
                        else:
                            receipt = self.journal.rendered_send_echo(job, previous)
                            if receipt:
                                return receipt
                    await asyncio.sleep(0.75)
        except TimeoutError:
            return None

    async def _run(self, job):
        if (job["kind"]=="sync" and self.state=="browser_unavailable" and self.vault.exists(*self.scope)
                and self.card is None and self.retry_at<=time.time()):
            self.state="resuming"
        job["_stage"]="session"
        if self.state not in ("resuming","connected","sync_error"):
            return
        async with self.job_page() as page:
            if not on_inbox(page):
                await page.goto(INBOX, wait_until="domcontentloaded")
            job["_stage"]="owner"
            try:
                if await inbox_identity(page, self.owner) != self.owner:
                    raise Conflict("Account changed")
            except Exception:
                # Sluggish or temporarily unavailable inboxes must not invalidate a saved login.
                expired = first_party(page.url) and (urlsplit(page.url).path.startswith("/login")
                                                     or await page.locator(VERIFICATION).first.is_visible())
                self.state = "sync_error"
                if expired or (first_party(page.url) and await identity(page) not in (None, self.owner)):
                    self.state = "login_required"
                raise
            try:
                job["_stage"]="history"
                frame = await inbox_frame(page)
                if job["kind"] == "comment_reply":
                    from comments import publish
                    return await publish(self,page,job)
                if job["kind"] == "send":
                    target = job["thread"]
                    try:
                        verified = await self.sync_thread(frame,target)
                    except PendingMessageIdentity:
                        # The peer history can still be painting after the selected row changes.
                        # Repeat the read before creating a draft, keeping every peer check.
                        await asyncio.sleep(0.5)
                        verified = await self.sync_thread(frame,target)
                    job["_stage"]="assignment"
                    previous = self.journal.checkpoint(*self.scope, target)
                    operator = job.get("operator")
                    if operator:
                        work = self.journal.work_state(*self.scope,target)
                        # A command queued by this operator remains admitted when
                        # the same operator completes their own conversation.
                        revision = job.get("work_revision")
                        accepted = work["state"]=="accepted" and revision in (None,work["revision"])
                        completed = work["state"]=="closed" and revision==work["revision"]-1
                        if work["operator"]!=operator or not (accepted or completed):
                            raise Conflict("Conversation assignment changed")
                    if not verified or (not operator and not job.get("agent_id") and verified != self.peer):
                        raise Conflict("Unapproved recipient")
                    job["_stage"]="composer"
                    editor, send = frame.locator(EDITOR), frame.locator(SEND)
                    await editor.first.wait_for(state="visible", timeout=8000)
                    if await editor.count() != 1:
                        raise Conflict("Unrecognised composer")
                    # Business Suite may open its profile menu while proving the owner.
                    # Finish that interaction before composing: the first outside click
                    # can dismiss the menu without activating its intended control.
                    job["_stage"]="owner"
                    if await inbox_identity(page, self.owner) != self.owner:
                        raise Conflict("Account changed")
                    job["_stage"]="composer"
                    if job.get("file_digest"):
                        from outgoing_media import upload
                        return await upload(self,page,frame,job,previous,verified)
                    await editor.click(timeout=5000)
                    await editor.fill(job["body"])
                    await send.first.wait_for(state="visible", timeout=8000)
                    selected = frame.locator(THREAD+'[aria-selected="true"]')
                    job["_stage"]="access"
                    if operator and (not self.dispatch_access or not await self.dispatch_access(job)):
                        self.journal.cancel_before_dispatch(job)
                        raise PermissionError("Operator no longer has source access")
                    if job.get("agent_id") and (not self.dispatch_access or not await self.dispatch_access(job,phase="dispatch")):
                        raise PermissionError("AI policy no longer allows dispatch")
                    # From here to the single send click, inspect the current page without
                    # moving focus or reopening the account menu.
                    job["_stage"]="target"
                    if (not on_inbox(page) or await page.locator(VERIFICATION).first.is_visible()
                            or await frame.locator(VERIFICATION).first.is_visible()
                            or await selected.count()!=1 or await selected.get_attribute("data-conv-id")!=target):
                        raise Conflict("Target changed")
                    job["_stage"]="composer"
                    if (await send.count()!=1 or not await send.is_enabled()
                            or (await editor.inner_text()).strip()!=job["body"].strip()):
                        raise Conflict("Unrecognised composer or changed draft")
                    # Commit through the visible Send control used by Business Suite.
                    # A keyboard submission can repaint the draft as a local bubble.
                    rich, focused = await editor.evaluate("""el => [
                        el.matches('.public-DraftEditor-content'), el === el.ownerDocument.activeElement]""")
                    if rich and not focused:
                        raise Conflict("Composer lost focus")
                    if job.get("agent_id") and not self.journal.can_dispatch_ai(job):
                        raise Conflict("AI reply superseded")
                    job["_click_attempted"] = True
                    await send.click(timeout=5000)
                    self.journal.submitted(job)
                    receipt = None
                    first_observation = await submission_observation(editor, job)
                    try:
                        receipt = await self.wait_for_send_echo(frame, editor, job, previous, verified)
                        return receipt
                    finally:
                        if receipt is None:
                            observation = await submission_observation(editor, job)
                            if first_observation in {"privacy", "verification", "network", "send_failed"}:
                                observation = first_observation
                            self.journal.note_submission(job, observation)
                else:
                    self.last_history_batch = None
                    empty = await frame.locator(EMPTY).first.is_visible() and not await frame.locator(THREAD).first.is_visible()
                    synced = empty or await self.sync_inbox(frame)
                    try:
                        from comments import scan
                        await scan(self,page)
                    except (LookupError,ValueError,TimeoutError,BrowserError):
                        log.info("TikTok comments temporarily unavailable")
                    if not synced:
                        self.state = "sync_error"
                        return
                if job["kind"] != "send" or self.state == "resuming":
                    self.state = "connected"
            except Exception:
                if job["kind"] != "send":
                    self.state = "sync_error"
                raise


async def submission_observation(editor, job):
    # Keep only categorical evidence. The page may display private messages and numbers.
    try:
        return await editor.evaluate("""(el, body) => {
            const doc = el.ownerDocument;
            const rows = [...doc.querySelectorAll('[data-e2e="dm-new-chat-item"]')];
            const matching = rows.filter(row =>
                row.querySelector('[data-e2e="dm-new-message-text"]')?.innerText?.trim() === body.trim());
            const alerts = [...doc.querySelectorAll('[role="alert"],[role="dialog"],[data-e2e*="toast"]')]
                .concat(matching.flatMap(row=>Array.from(row.querySelectorAll('[data-e2e="dm-warning"]'))))
                .filter(n => n.getClientRects().length).map(n => n.innerText || n.getAttribute('aria-label') || '').join(' ');
            const reason = /privacy|конфиденц|məxfilik/i.test(alerts) ? 'privacy'
                : /verification|captcha|проверку|təsdiqləmə/i.test(alerts) ? 'verification'
                : /network|сеть|соединен|şəbəkə|bağlantı/i.test(alerts) ? 'network'
                : /failed|couldn.t send|не удалось|göndərilmədi/i.test(alerts) ? 'send_failed'
                : alerts ? 'notice' : 'none';
            if (reason !== 'none') return reason;
            if (el.innerText.trim() === body.trim()) return 'draft_retained';
            return matching.length ? 'bubble_without_receipt' : 'no_echo';
        }""", job["body"], timeout=2000)
    except BrowserError:
        return "page_unavailable"


async def health(request):
    return web.json_response({"status":"ok"})


async def visible_phone(page,frame,thread,peer):
    panel=page.locator('.contact-card-container')
    link=panel.locator('a[href*="/@"]:visible')
    selected=frame.locator(THREAD+'[aria-selected="true"]')
    async def matches():
        return (await selected.count()==1 and await selected.get_attribute("data-conv-id")==thread and
                await link.count()==1 and handle(await link.get_attribute("href") or "")==peer)
    await link.first.wait_for(state="visible",timeout=5000)
    if not await matches():
        raise Conflict("Contact card changed")
    field=panel.locator('[data-testid^="basic-info-index-"][data-testid$="-phone"]')
    if await field.count()!=1 or not await field.is_visible():
        return {"available":False}
    eye=field.locator('[data-testid^="phone-index-"]')
    if await eye.count()!=1:
        return {"available":False}
    value=eye.locator("..")
    opened=False
    try:
        if "*" in await value.inner_text():
            await eye.click(timeout=3000)
            opened=True
        for _ in range(12):
            text=(await value.inner_text()).strip()
            normalized=re.sub(r"[\s().-]","",text)
            if re.fullmatch(r"\+[1-9][0-9]{6,14}",normalized):
                if not await matches():
                    raise Conflict("Contact card changed")
                return {"available":True,"phone":normalized}
            await asyncio.sleep(.15)
        return {"available":False}
    finally:
        if opened and await matches() and "*" not in await value.inner_text():
            await eye.click(timeout=3000)


def worker_authorization(env):
    url=env.get("TIKTOK_CRM_PRIVATE_URL","http://worker.railway.internal:8080")
    parts=urlsplit(url)
    if not (parts.scheme=="http" and (parts.hostname or "").endswith(".railway.internal")
            and not parts.username and not parts.password and parts.path in ("","/")
            and not parts.query and not parts.fragment):
        raise ValueError("A private CRM origin is required")
    target=url.rstrip("/")+"/api/platform/integrations/tiktok/dialogs?dispatch_access=1"
    async def verify(job, *, phase=None):
        if phase:
            payload={k:job[k] for k in ("tenant","account","request","thread","generation","agent_id","policy_revision")}
            payload.update(phase=phase,time=int(time.time()),incoming_message_id=job.get("incoming_id") or job["incoming_message_id"])
            data=json.dumps(payload).encode()
            address=target.replace("?dispatch_access=1","?ai_dispatch_access=1")
            domain=b"tiktok-ai-dispatch-v1:"
        else:
            address,domain=target,b"tiktok-dispatch-v1:"
            data=json.dumps({"tenant":job["tenant"],"account":job["account"],"actor":job["operator"],
                         "request":job["request"],"time":int(time.time())}).encode()
        proof=hmac.digest(env["TIKTOK_GATEWAY_TOKEN"].encode(),domain+data,"sha256").hex()
        async with ClientSession(timeout=ClientTimeout(total=4)) as client:
            async with client.post(address,data=data,allow_redirects=False,
                                   headers={"Content-Type":"application/json","X-TikTok-Proof":proof}) as response:
                return response.status==204
    return verify


def configured_application(env):
    if env.get("TIKTOK_AUTOMATION_APPROVED") != "1" and not env.get("TIKTOK_PILOT_TENANT_ID"):
        app = web.Application()
    else:
        scope = env["TIKTOK_PILOT_TENANT_ID"], env["TIKTOK_PILOT_ACCOUNT_ID"]
        path = Path(env.get("TIKTOK_GATEWAY_JOURNAL", "/data/tiktok.sqlite"))
        journal = Journal(path)
        journal.configure(*scope, int(env.get("TIKTOK_SYNC_INTERVAL", "15")))
        runtime = None
        if env.get("TIKTOK_AUTOMATION_APPROVED") == "1":
            key = base64.b64decode(env["TIKTOK_PROFILE_KEY"], validate=True)
            desktop = owner_desktop if env.get("TIKTOK_OWNER_DESKTOP", "1") == "1" else None
            vault = ProfileVault(path.parent / "profiles", env.get("TIKTOK_SCRATCH","/dev/shm/tiktok"), key,
                                 cookies_only=desktop is not None)
            runtime = RailwayBrowser(journal, scope, vault, env["TIKTOK_PILOT_HANDLE"], env["TIKTOK_TEST_PEER"],
                                     desktop=desktop, dispatch_access=worker_authorization(env))
        app = application(journal, *scope, env["TIKTOK_GATEWAY_TOKEN"], runtime=runtime,
                          transport=runtime.run if runtime else None, send_enabled=bool(runtime))
    app.router.add_get("/healthz", health)
    return app


if __name__ == "__main__":
    web.run_app(configured_application(os.environ), host=os.getenv("TIKTOK_GATEWAY_HOST") or ["0.0.0.0","::"],
                port=int(os.getenv("PORT","8080")), access_log=None)
