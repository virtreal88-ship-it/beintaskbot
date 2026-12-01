import asyncio
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from uuid import uuid4

from cryptography.exceptions import InvalidTag

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from journal import Conflict, Journal
from browser_slot import open_browser
from profiles import ProfileVault
from scheduler import Scheduler, exclusive_worker
from web_history import normalize, sync_open_thread


def row(number, text="same incoming text", sender="peer"):
    return {"id": str(number), "text": text, "sender": sender, "outgoing": sender == "owner"}


class Store:
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.journal = Journal(self.root / "journal.sqlite")
        self.scope = str(uuid4()), str(uuid4())
        self.journal.configure(*self.scope, 60)

    def seed(self):
        self.journal.page(*self.scope, "thread", [row(11), row(12)], previous=None)

    def enqueue(self):
        request = str(uuid4())
        self.journal.queue(*self.scope, request, "thread", "test outbound")
        return request


class HistoryTests(Store, unittest.TestCase):
    def test_repeated_text_refresh_and_incremental_append(self):
        self.seed()
        window = [row(11), row(12), row(13, "answer", "owner")]
        self.journal.page(*self.scope, "thread", window, previous="12")
        journal = Journal(self.journal.path)
        journal.page(*self.scope, "thread", window, previous="13")
        page = journal.history(*self.scope, "thread", limit=2)
        self.assertEqual([item["message"] for item in page], ["11", "12"])
        following = journal.history(*self.scope, "thread", after=page[-1]["sequence"])
        self.assertEqual([(r["message"], r["outgoing"]) for r in following], [("13", 1)])

    def test_history_gap_conflicting_facts_and_stale_reader_do_not_advance(self):
        self.seed()
        for rows, cursor in (([row(13)], "12"), ([row(12), row(13)], "11"),
                             ([row(12, "changed"), row(13)], "12")):
            with self.assertRaises(Conflict):
                self.journal.page(*self.scope, "thread", rows, previous=cursor)
        with self.assertRaises(ValueError):
            self.journal.page(*self.scope, "thread", [row(12), row(13), row(14, " ")], previous="12")
        self.assertEqual(self.journal.checkpoint(*self.scope, "thread"), "12")
        self.assertEqual(len(self.journal.history(*self.scope, "thread")), 2)

    def test_tenant_account_and_thread_isolation(self):
        self.seed()
        for other in ((str(uuid4()), self.scope[1]), (self.scope[0], str(uuid4()))):
            self.journal.configure(*other, 300)
            self.assertEqual(self.journal.history(*other, "thread"), [])
            with self.assertRaises(LookupError):
                self.journal.queue(*other, str(uuid4()), "thread", "send")
            self.journal.page(*other, "thread", [row(11, "another account")], previous=None)
        self.assertEqual(self.journal.history(*self.scope, "other"), [])
        self.assertEqual(self.journal.history(*self.scope, "thread")[0]["body"], "same incoming text")

    def test_outbox_idempotency_and_unknown_after_restart(self):
        self.seed()
        request = self.enqueue()
        for body, thread in (("changed", "thread"), ("test outbound", "other")):
            with self.assertRaises(Conflict):
                self.journal.queue(*self.scope, request, thread, body)
        job = self.journal.claim({}, time.time())
        self.assertEqual(job["kind"], "send")
        restarted = Journal(self.journal.path)
        restarted.recover()
        self.assertEqual(restarted.queue(*self.scope, request, "thread", "test outbound"), "unknown")
        self.assertEqual(restarted.claim({}, time.time())["kind"], "sync")
        restarted.complete_send(job, "late")
        self.assertEqual(restarted.command(*self.scope, request), {"status": "unknown", "receipt": None})

    def test_disconnect_cancels_queued_and_blocks_writes(self):
        self.seed()
        sent, pending = self.enqueue(), self.enqueue()
        job = self.journal.claim({}, time.time())
        self.journal.complete_send(job, "confirmed")
        self.journal.disconnect(*self.scope)
        self.assertEqual(self.journal.command(*self.scope, sent)["status"], "accepted")
        self.assertEqual(self.journal.command(*self.scope, pending)["status"], "cancelled")
        self.assertIsNone(self.journal.claim({}, time.time()))
        with self.assertRaises(LookupError):
            self.enqueue()

    def test_worker_exclusive(self):
        with exclusive_worker(self.root / "lock"), self.assertRaises(OSError):
            with exclusive_worker(self.root / "lock"):
                self.fail("Two processes could own this volume")
        with exclusive_worker(self.root / "lock"):
            pass


class VaultTests(Store, unittest.TestCase):
    def test_restore_isolation_tamper_and_interrupted_write(self):
        vault = ProfileVault(self.root / "vault", self.root / "scratch", os.urandom(32))
        value = b"synthetic persistence marker"
        with vault.open(*self.scope) as profile:
            (profile / "session").write_bytes(value)
            cache = profile / "Cache"
            cache.mkdir()
            (cache / "entry").write_bytes(b"cache")
        sealed, = vault.store.glob("*.enc")
        self.assertNotIn(value, sealed.read_bytes())
        original = sealed.read_bytes()
        with self.assertRaises(RuntimeError), vault.open(*self.scope) as profile:
            self.assertEqual((profile / "session").read_bytes(), value)
            self.assertFalse((profile / "Cache").exists())
            (profile / "session").write_bytes(b"unfinished")
            raise RuntimeError()
        self.assertEqual(sealed.read_bytes(), original)
        other = str(uuid4()), self.scope[1]
        with vault.open(*other) as profile:
            self.assertFalse((profile / "session").exists())
        destination, = (p for p in vault.store.glob("*.enc") if p != sealed)
        shutil.copyfile(sealed, destination)
        with self.assertRaises(InvalidTag), vault.open(*other):
            self.fail("An archive was accepted by another tenant")
        sealed.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
        with self.assertRaises(InvalidTag), vault.open(*self.scope):
            self.fail("Corrupt archive accepted")
        self.assertEqual(list(vault.scratch.iterdir()), [])
        vault.forget(*self.scope)
        self.assertFalse(sealed.exists())


class WorkerTests(Store, unittest.IsolatedAsyncioTestCase):
    async def test_priority_single_sender_and_disconnect(self):
        self.seed()
        first, second = self.enqueue(), self.enqueue()
        other = self.scope[0], str(uuid4())
        self.journal.configure(*other, 60)
        started = asyncio.Event()
        jobs = []

        async def handler(job):
            jobs.append(job)
            if len(jobs) == 2:
                started.set()
            await asyncio.Event().wait()

        scheduler = Scheduler(self.journal, handler, slots=2)
        runner = asyncio.create_task(scheduler.run())
        try:
            await asyncio.wait_for(started.wait(), 3)
            self.assertEqual([(j["account"], j["kind"]) for j in jobs],
                             [(self.scope[1], "send"), (other[1], "sync")])
            await scheduler.disconnect(*self.scope)
            self.assertEqual(self.journal.command(*self.scope, first)["status"], "unknown")
            self.assertEqual(self.journal.command(*self.scope, second)["status"], "cancelled")
        finally:
            runner.cancel()
            await asyncio.gather(runner, return_exceptions=True)


class MarkupTests(Store, unittest.IsolatedAsyncioTestCase):
    async def test_chromium_restarts_with_its_encrypted_profile(self):
        from playwright.async_api import async_playwright

        vault = ProfileVault(self.root / "vault", self.root / "scratch", os.urandom(32))
        other = self.scope[0], str(uuid4())
        async with async_playwright() as api:
            for scope, expected in ((self.scope, None), (other, None), (self.scope, "test marker")):
                async with open_browser(api.chromium, vault, *scope,
                                        channel=os.getenv("TIKTOK_TEST_BROWSER", "chrome")) as context:
                    await context.set_offline(True)
                    await context.route("https://gateway-test.invalid/",
                                        lambda route: route.fulfill(body="<title>Offline fixture</title>",
                                                                    content_type="text/html"))
                    page = await context.new_page()
                    await page.goto("https://gateway-test.invalid/")
                    self.assertEqual(await page.evaluate("localStorage.getItem('example')"), expected)
                    await page.evaluate("localStorage.setItem('example', 'test marker')")
                    with self.assertRaises(OSError), vault.open(*scope):
                        self.fail("The active profile was opened twice")
                self.assertEqual(list(vault.scratch.iterdir()), [])

    async def test_visible_history_in_offline_chromium(self):
        from playwright.async_api import async_playwright

        def bubble(number, sender, body):
            return (f'<div data-e2e="dm-new-chat-item"><a href="/@{sender}"></a>'
                    f'<span data-e2e="dm-new-message-text">{body}</span>'
                    f'<button id="more-action-icon-msg-{number}"></button></div>')

        async with async_playwright() as api:
            browser = await api.chromium.launch(channel=os.getenv("TIKTOK_TEST_BROWSER", "chrome"))
            try:
                context = await browser.new_context(offline=True)
                page = await context.new_page()
                await page.set_content(
                    '<div data-e2e="dm-new-conversation-item" data-conv-id="thread" aria-selected="true"></div>'
                    '<div role="log" data-e2e="dm-new-message-list">'
                    + bubble(11, "peer", "test") + bubble(12, "peer", "test") + bubble(13, "owner", "reply")
                    + '</div>')
                for _ in range(2):
                    await sync_open_thread(page, self.journal, *self.scope, "owner", "thread", "peer")
                self.assertEqual(len(self.journal.history(*self.scope, "thread")), 3)
                for thread, peer in (("other", "peer"), ("thread", "stranger")):
                    with self.assertRaises(Conflict):
                        await sync_open_thread(page, self.journal, *self.scope, "owner", thread, peer)
                await page.locator("#more-action-icon-msg-12").evaluate("el => el.removeAttribute('id')")
                with self.assertRaises(ValueError):
                    await sync_open_thread(page, self.journal, *self.scope, "owner", "thread", "peer")
            finally:
                await browser.close()

    def test_invalid_sender_is_rejected(self):
        item = {"marker": "more-action-icon-msg-11", "sender": "https://example.org/@peer", "body": "x"}
        with self.assertRaises(ValueError):
            normalize([item], "owner")
