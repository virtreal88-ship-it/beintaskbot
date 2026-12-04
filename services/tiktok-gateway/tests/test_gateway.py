import asyncio
from contextlib import closing
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from cryptography.exceptions import InvalidTag

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from journal import Conflict, Journal, SendReceipt
from browser_slot import open_browser
from profiles import ProfileVault
from railway_runtime import RailwayBrowser
from scheduler import Scheduler, exclusive_worker
from web_history import normalize, sync_open_thread, sync_thread_list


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
    def test_profile_handle_comes_only_from_exact_verified_thread(self):
        j,sc=self.journal,self.scope
        j.observe_threads(*sc,[("linked","Display name"),("unlinked","@looks-like-a-handle")])
        j.bind_peer(*sc,"linked","provider_handle")
        rows={row["thread"]:row for row in j.threads(*sc,operator="41")}
        self.assertEqual(rows["linked"]["verified_peer_handle"],"provider_handle")
        self.assertNotIn("verified_peer_handle",rows["unlinked"])

    def test_inbox_changes_survive_restart_without_importing_old_histories(self):
        old=("archive","Archived chat","Old")
        first=("recent","Recent chat","Hello")
        self.journal.observe_threads(*self.scope,[old,first])
        self.assertEqual(self.journal.pending_threads(*self.scope),[])
        self.journal.observe_threads(*self.scope,[first],front=True,enqueue_new=True)
        self.journal.resolve_activity(*self.scope,"recent",True)
        new=("new","New chat","Hello")
        self.journal.observe_threads(*self.scope,[new,first],front=True,enqueue_new=True)
        reopened=Journal(self.journal.path)
        self.assertEqual(reopened.pending_threads(*self.scope),["new"])
        reopened.page(*self.scope,"new",[row(10,"Hello")],previous=None)
        reopened.resolve_activity(*self.scope,"new",True)
        reopened.observe_threads(*self.scope,[first,new],front=True,enqueue_new=True)
        self.assertEqual(reopened.pending_threads(*self.scope),["recent"])
        reopened.observe_threads(*self.scope,[("new","New chat","Different preview")])
        self.assertIn("new",reopened.pending_threads(*self.scope))
        reopened.page(*self.scope,"new",[row(10,"Hello"),row(11,"Hello")],previous="10")
        self.assertEqual([r['message'] for r in Journal(reopened.path).history(*self.scope,"new")],["10","11"])
        self.assertEqual(reopened.history(*self.scope,"archive"),[])

    def test_native_time_media_in_old_gap_and_contact_evidence_are_scoped(self):
        from journal import message_time
        j,sc=self.journal,self.scope
        epoch=1750000000
        old=str(epoch<<32)
        latest=str((epoch+3)<<32)
        voice=str((epoch+1)<<32)
        a,b=row(old,"old"),row(latest,"мой номер +994 50 123 4567")
        j.observe_threads(*sc,[("thread","Person")])
        j.page(*sc,"thread",[a,b],previous=None)
        j.bind_peer(*sc,"thread","peer")
        with_media=[a,dict(row(voice,"[Audio]"),kind="audio"),b]
        j.page(*sc,"thread",with_media,previous=latest)
        self.assertEqual([m["sequence"] for m in j.history(*sc,"thread")],[1,1.5,2])
        self.assertEqual(j.history(*sc,"thread",before=1.5)[0]["message"],old)
        self.assertEqual(j.threads(*sc,operator="41")[0]["last_message_at"],epoch+3)
        self.assertEqual(message_time("12"),None)
        self.assertEqual(message_time(latest,"2025-05-01T12:00:00+04:00"),1746086400)
        j.scan_phones(*sc)
        self.assertEqual(j.threads(*sc,operator="41")[0]["shared_phone"],"+994501234567")
        self.assertNotIn("confirmed_phone",j.thread_proof(*sc,"thread"))
        j.update_verified_phone(*sc,"thread","peer","+994501234567")
        self.assertEqual(j.thread_proof(*sc,"thread")["phone_origin"],"tiktok_contact_card")
        j.save_media(*sc,"thread",voice,"audio/ogg",b"OggS")
        self.assertEqual(j.media(*sc,"thread",voice),("audio/ogg",b"OggS"))
        with self.assertRaises(LookupError):
            j.media(*sc,"other",voice)
        self.assertEqual(Journal(j.path).threads(*sc,operator="41")[0]["state"],"idle")

    def test_shared_local_phone_is_recovered_from_the_exact_incoming_dialogue(self):
        self.seed()
        j,sc=self.journal,self.scope
        j.bind_peer(*sc,"thread","peer")
        j.page(*sc,"thread",[row(12),row(13,"(050) 123 45 67"),row(14,"Reference 051 987 65 43"),
                              row(15,"055 234 56 78","owner")],previous="12")
        with j.transaction() as conn:
            conn.execute("INSERT INTO phone_scan_cursor VALUES (?,?,(SELECT max(sequence) FROM messages))",sc)
        j.scan_phones(*sc)
        j.page(*sc,"other",[row(21,"077 000 00 00")],previous=None)
        self.assertEqual(j.dialogue_phone(*sc,"thread"),{
            "available":True,"phone":"+994501234567","phone_origin":"customer_message"})
        self.assertNotIn("confirmed_phone",j.thread_proof(*sc,"thread"))
        self.assertEqual(j.dialogue_phone(*sc,"other")["phone"],"+994770000000")
        j.page(*sc,"thread",[row(15,"055 234 56 78","owner"),row(16,"+994501234567")],previous="15")
        self.assertEqual(j.dialogue_phone(*sc,"thread")["phone"],"+994501234567")
        j.page(*sc,"thread",[row(16,"+994501234567"),row(17,"994 70 123 45 67")],previous="16")
        self.assertEqual(j.dialogue_phone(*sc,"thread"),{"available":False,"reason":"multiple_shared_numbers"})
        j.transition(*sc,"thread","41","accept",0)
        j.set_manual_phone(*sc,"thread","41","+994501234567","")
        self.assertEqual(j.dialogue_phone(*sc,"thread")["phone_origin"],"staff")
        self.assertNotIn("confirmed_phone",j.thread_proof(*sc,"thread"))

    def test_transfer_and_connection_generation(self):
        j,sc=self.journal,self.scope
        self.seed()
        generation=j.thread_proof(*sc,"thread")["generation"]
        j.transition(*sc,"thread","41","accept",0)
        with self.assertRaises(Conflict):
            j.transition(*sc,"thread","99","transfer",1,target="42")
        j.transition(*sc,"thread","41","transfer",1,target="42")
        self.assertEqual(j.work_state(*sc,"thread")["operator"],"42")
        with self.assertRaises(Conflict):
            j.transition(*sc,"thread","41","close",2)
        j.transition(*sc,"thread","42","close",2)
        j.transition(*sc,"thread","41","start",3)
        events=Journal(j.path).work_events(*sc,"thread")
        self.assertEqual([(e["kind"],e["operator"],e["target"]) for e in events],
                         [("accept","41",None),("transfer","41","42"),("close","42",None),("reopen","41",None)])
        self.assertEqual(j.work_events(*sc,"other"),[])
        self.assertEqual(j.thread_proof(*sc,"thread")["generation"],generation)
        j.disconnect(*sc);j.enable(*sc)
        self.assertNotEqual(j.thread_proof(*sc,"thread")["generation"],generation)

    def test_rendered_audio_upgrades_exact_placeholder_without_duplicating_it(self):
        j,sc=self.journal,self.scope
        j.observe_threads(*sc,[("voice","Contact")])
        before=dict(row("9","[TikTok: unsupported attachment]"),kind="unsupported")
        playable=dict(row("9","[Audio]"),kind="audio")
        j.page(*sc,"voice",[before],previous=None)
        j.page(*sc,"voice",[playable],previous="9")
        j.save_media(*sc,"voice","9","audio/ogg",b"OggS")
        j.page(*sc,"voice",[before],previous="9")
        messages=j.history(*sc,"voice")
        self.assertEqual([(msg["message"],msg["media_kind"],msg["media_ready"]) for msg in messages],[("9","audio",1)])

    def test_pending_recent_chats_precede_previously_discovered_archive(self):
        self.journal.observe_threads(*self.scope, [("old", "Archive", "old")], enqueue_new=True)
        self.journal.observe_threads(*self.scope, [("new", "Active", "new")], enqueue_new=True, front=True)
        self.assertEqual(self.journal.pending_threads(*self.scope), ["new", "old"])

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

    def test_staff_accept_send_close_and_reopen_on_new_incoming(self):
        self.seed()
        j, sc = self.journal, self.scope
        j.bind_peer(*sc, "thread", "peer")
        self.assertEqual(j.transition(*sc,"thread","41","accept",0)["revision"],1)
        with self.assertRaises(Conflict):
            j.transition(*sc,"thread","42","accept",0)
        with self.assertRaises(Conflict):
            j.queue(*sc,str(uuid4()),"thread","test",operator="42")
        self.assertTrue(j.threads(*sc,operator="41")[0]["can_reply"])
        req = str(uuid4())
        self.assertEqual(j.queue(*sc,req,"thread","test",operator="41"),"queued")
        with self.assertRaises(LookupError):
            j.command(*sc,req,operator="42")
        self.assertEqual(j.transition(*sc,"thread","41","close",1)["state"],"closed")
        job=j.claim(set(),time.time(),scope=sc)
        job["_stage"]="assignment"
        j.cancel_before_dispatch(job)
        self.assertEqual(j.command(*sc,req,operator="41"),{"status":"cancelled","receipt":None,"failure_stage":"assignment"})
        with self.assertRaises(LookupError):
            j.command(*sc,req,operator="42")
        job["_stage"]="composer"
        j.cancel_before_dispatch(job)
        self.assertEqual(j.command(*sc,req)["failure_stage"],"assignment")
        j.page(*sc,"thread",[row(11),row(12)],previous="12")
        self.assertEqual(j.work_state(*sc,"thread")["state"],"closed")
        j.page(*sc,"thread",[row(12),row(13)],previous="12")
        self.assertEqual(j.work_state(*sc,"thread")["state"],"waiting")
        j.transition(*sc,"thread","42","dismiss",3)
        self.assertEqual(Journal(j.path).work_state(*sc,"thread")["state"],"dismissed")
        self.assertEqual(j.transition(*sc,"thread","41","start",4)["state"],"accepted")

    def test_unread_is_per_employee_and_ignores_history_and_outgoing(self):
        self.seed()
        j, sc = self.journal, self.scope
        j.page(*sc, "thread", [row(10), row(11), row(12), row(13, "new"), row(14, "reply", "owner")], previous="12")
        inbox = lambda actor: Journal(j.path).threads(*sc, operator=actor)[0]
        self.assertEqual((inbox("41")["unread"], inbox("41")["last_incoming_id"]), (1, "13"))
        with self.assertRaises(LookupError):
            j.mark_read(*sc, "thread", "41", "14")
        j.mark_read(*sc, "thread", "41", "13")
        self.assertEqual(inbox("41")["unread"], 0)
        self.assertEqual(inbox("42")["unread"], 1)
        j.page(*sc, "thread", [row(14, "reply", "owner"), row(15, "new")], previous="14")
        self.assertEqual((inbox("41")["unread"], inbox("42")["unread"]), (1, 2))
        self.assertEqual([r["message"] for r in j.history(*sc, "thread") if r["new_incoming"]], ["13", "15"])

    def test_operator_reopens_submitted_command_after_restart(self):
        self.seed()
        j, sc = self.journal, self.scope
        j.bind_peer(*sc, "thread", "peer")
        j.transition(*sc, "thread", "41", "accept", 0)
        key=str(uuid4())
        j.queue(*sc,key,"thread","Pending reply",operator="41")
        job=j.claim(set(),time.time(),scope=sc)
        j.submitted(job)
        j.complete_send(job)
        reopened=Journal(j.path)
        self.assertEqual([(r["id"],r["text"],r["status"]) for r in reopened.unresolved_commands(*sc,"thread","41")],[(key,"Pending reply","submitted")])
        self.assertEqual(reopened.unresolved_commands(*sc,"thread","42"),[])
        self.assertFalse(reopened.has_queued_send(*sc))

    def test_manual_dialog_phone_does_not_become_verified_proof(self):
        self.seed()
        j, sc = self.journal, self.scope
        j.bind_peer(*sc, "thread", "peer")
        j.transition(*sc, "thread", "41", "accept", 0)
        with self.assertRaises(PermissionError):
            j.set_manual_phone(*sc, "thread", "42", "+12025550123", "")
        j.set_manual_phone(*sc, "thread", "41", "+12025550123", "")
        self.assertEqual(Journal(j.path).threads(*sc,operator="41")[0]["manual_phone"], "+12025550123")
        self.assertNotIn("confirmed_phone", j.thread_proof(*sc, "thread"))
        with self.assertRaises(Conflict):
            j.set_manual_phone(*sc, "thread", "41", "", "")
        j.set_manual_phone(*sc, "thread", "41", "", "+12025550123")
        self.assertNotIn("manual_phone", j.threads(*sc,operator="41")[0])

    def test_submitted_echo_survives_completion_and_has_one_exact_id(self):
        self.seed()
        j, sc = self.journal, self.scope
        j.bind_peer(*sc, "thread", "peer")
        j.transition(*sc, "thread", "41", "accept", 0)
        request = str(uuid4())
        j.queue(*sc, request, "thread", "reply", operator="41")
        job = j.claim(set(), time.time(), scope=sc)
        j.submitted(job)
        j.transition(*sc, "thread", "41", "close", 1)
        j.page(*sc, "thread", [row(12), row(13, "reply", "owner")], previous="12")
        j.complete_send(job, j.rendered_send_echo(job, "12"))
        self.assertEqual(j.command(*sc, request, operator="41"), {"status":"accepted","receipt":"13"})
        self.assertEqual(Journal(j.path).work_state(*sc, "thread")["state"], "closed")
        self.assertEqual(j.threads(*sc, operator="41")[0]["unread"], 0)

    def test_post_submit_observation_is_scoped_and_never_requeues(self):
        self.seed()
        j = self.journal
        request = self.enqueue()
        job = j.claim(set(), time.time(), scope=self.scope)
        j.submitted(job)
        j.note_submission(job, "no_echo")
        j.note_submission(dict(job, thread="other"), "privacy")
        j.note_submission(job, "arbitrary page text")
        with closing(j.connection()) as db:
            note = db.execute("SELECT submission_observation FROM outbox WHERE request=?", (request,)).fetchone()[0]
        self.assertEqual(note, "no_echo")
        j.complete_send(job)
        self.assertEqual(j.command(*self.scope, request), {"status":"submitted","receipt":None,"observation":"no_echo"})
        self.assertFalse(j.has_queued_send(*self.scope))

    def test_identical_command_awaiting_reconciliation_does_not_block_background_read(self):
        self.seed()
        first, second = self.enqueue(), self.enqueue()
        job = self.journal.claim(set(), time.time(), scope=self.scope)
        self.assertEqual(job["request"], first)
        self.journal.complete_send(job)
        self.assertEqual(self.journal.command(*self.scope, first)["status"], "unknown")
        self.assertEqual(self.journal.command(*self.scope, second)["status"], "queued")
        self.assertFalse(self.journal.has_queued_send(*self.scope))
        self.assertEqual(self.journal.claim(set(), time.time(), scope=self.scope)["kind"],"sync")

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
        self.journal.page(*self.scope, "thread", [row(12), row(13, job["body"], "owner")], previous="12")
        self.journal.complete_send(job, SendReceipt(*self.scope, "thread", sent, "13"))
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

    def test_backfill_negative_cursors_and_resume(self):
        self.seed()
        self.journal.page(*self.scope, "thread", [row(n) for n in range(8, 15)], previous="12")
        older = self.journal.history(*self.scope, "thread", before=1, limit=2)
        self.assertEqual([r["message"] for r in older], ["9", "10"])
        oldest = self.journal.history(*self.scope, "thread", before=older[0]["sequence"])
        self.assertEqual([r["message"] for r in oldest], ["8"])
        self.journal.page(*self.scope, "thread", [row(n) for n in range(8, 15)], previous="14")
        with self.assertRaises(Conflict):
            self.journal.page(*self.scope, "thread", [row(11), row(13), row(14), row(15)], previous="14")
        self.assertEqual(self.journal.checkpoint(*self.scope, "thread"), "14")

    def test_receipt_requires_correlation_context_and_one_new_outgoing(self):
        self.seed()
        text = "test outbound"
        self.journal.page(*self.scope, "thread", [row(12), row(13, text, "owner")], previous="12")
        first, second = self.enqueue(), self.enqueue()
        job = self.journal.claim({}, time.time())
        self.journal.page(*self.scope, "thread", [row(13, text, "owner"), row(14, text),
                          row(15, text, "owner"), row(16, text, "owner")], previous="13")
        for receipt in ("15", SendReceipt(*self.scope,"thread",second,"15"),
                        SendReceipt(*self.scope,"wrong",first,"15"),
                        SendReceipt(*self.scope,"thread",first,"13"), SendReceipt(*self.scope,"thread",first,"14")):
            self.journal.complete_send(job, receipt)
            self.assertEqual(self.journal.command(*self.scope, first)["status"], "unknown")
        with self.assertRaises(Conflict):
            self.enqueue()
        self.assertNotEqual(self.journal.claim({}, time.time())["kind"], "send")
        self.journal.complete_send(job, SendReceipt(*self.scope, "thread", first, "16"))
        self.assertEqual(self.journal.command(*self.scope, first)["receipt"], "16")
        next_job = self.journal.claim({}, time.time())
        self.journal.complete_send(next_job, SendReceipt(*self.scope, "thread", second, "16"))
        self.assertEqual(self.journal.command(*self.scope, second)["status"], "unknown")

    def test_receipt_before_echo_survives_restart(self):
        self.seed()
        request = self.enqueue()
        job = self.journal.claim({}, time.time())
        self.journal.complete_send(job, SendReceipt(*self.scope, "thread", request, "15"))
        db = Journal(self.journal.path)
        db.recover()
        db.page(*self.scope, "thread", [row(12), row(13,job["body"],"owner")], previous="12")
        self.assertEqual(db.command(*self.scope, request)["status"], "unknown")
        db.page(*self.scope, "thread", [row(13,job["body"],"owner"), row(15,job["body"],"owner")], previous="13")
        self.assertEqual(db.command(*self.scope, request), {"status":"accepted","receipt":"15"})


class VaultTests(Store, unittest.TestCase):
    def test_owner_login_vault_only_restores_cookie_store_and_key(self):
        vault = ProfileVault(self.root/"vault", self.root/"scratch", os.urandom(32), cookies_only=True)
        with vault.open(*self.scope) as profile:
            default = profile/"Default"
            default.mkdir()
            for name in ("Cookies","Login Data","Web Data","History","Sessions"):
                (default/name).write_text("fixture")
            (profile/"Local State").write_text('{"os_crypt":{"encrypted_key":"wrapping-key"},"other":"private marker"}')
        with vault.open(*self.scope) as profile:
            self.assertEqual([p.name for p in (profile/"Default").iterdir()],["Cookies"])
            state = (profile/"Local State").read_text()
            self.assertIn("wrapping-key",state)
            self.assertNotIn("private marker",state)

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
    async def test_phone_endpoint_returns_a_shared_number_without_a_browser_lookup(self):
        from types import SimpleNamespace
        from aiohttp.test_utils import TestClient, TestServer
        from private_api import application

        self.seed()
        j,sc=self.journal,self.scope
        j.page(*sc,"thread",[row(12),row(13,"050 123 45 67")],previous="12")
        runtime=SimpleNamespace(phone=AsyncMock(return_value={"available":False}))
        token="synthetic-token-"*3
        headers={"Authorization":"Bearer "+token,"X-Tenant-Id":sc[0],
                 "X-Account-Id":sc[1],"X-TikTok-Operator":"41"}
        async with TestClient(TestServer(application(j,*sc,token,runtime=runtime))) as client:
            reply=await client.post("/v1/dialogs?phone=1",json={"thread":"thread"},headers=headers)
            self.assertEqual(reply.status,200)
            self.assertEqual(await reply.json(),{
                "available":True,"phone":"+994501234567","phone_origin":"customer_message"})
            runtime.phone.assert_not_awaited()
            denied=await client.post("/v1/dialogs?phone=1",json={"thread":"thread"},
                                     headers={**headers,"X-Account-Id":str(uuid4())})
            self.assertEqual(denied.status,404)
            missing=await client.post("/v1/dialogs?phone=1",json={"thread":"unknown"},headers=headers)
            self.assertEqual(missing.status,404)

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
    async def test_temporary_read_failure_retries_only_before_dispatch(self):
        vault = ProfileVault(self.root/"vault", self.root/"scratch", os.urandom(32))
        runtime = RailwayBrowser(self.journal,self.scope,vault,"owner","peer")
        for stage, state, clicked, attempts in (("history","sync_error",False,2),("history","login_required",False,1),
                                                ("composer","connected",False,1),("history","connected",True,1)):
            with self.subTest(stage=stage,state=state,clicked=clicked):
                runtime.state=state
                job=dict(kind="send",tenant=self.scope[0],account=self.scope[1],request=str(uuid4()),_stage=stage,
                         _click_attempted=clicked)
                runtime._run=AsyncMock(side_effect=[TimeoutError(),None])
                if attempts==2:
                    await runtime.run(job)
                else:
                    with self.assertRaises(TimeoutError):
                        await runtime.run(job)
                self.assertEqual(runtime._run.await_count,attempts)

    async def test_preempted_requested_history_is_resumed(self):
        vault = ProfileVault(self.root/"vault", self.root/"scratch", os.urandom(32))
        runtime = RailwayBrowser(self.journal,self.scope,vault,"owner","peer")
        runtime.requested_history="requested"
        runtime.sync_thread=AsyncMock(side_effect=asyncio.CancelledError())
        with patch("railway_runtime.inbox_head",AsyncMock(return_value=[])):
            with self.assertRaises(asyncio.CancelledError):
                await runtime.sync_inbox(None)
        self.assertEqual(runtime.requested_history,"requested")

    async def test_directory_timeout_keeps_confirmed_recent_messages_available(self):
        vault = ProfileVault(self.root/"vault", self.root/"scratch", os.urandom(32))
        runtime = RailwayBrowser(self.journal, self.scope, vault, "owner", "peer")
        async def read(frame, thread):
            self.journal.page(*self.scope, thread, [row(1182)], previous=None)
        runtime.sync_thread = read
        with patch("railway_runtime.inbox_head", AsyncMock(return_value=["fresh"])), \
             patch("railway_runtime.sync_thread_list", AsyncMock(side_effect=TimeoutError)):
            self.assertTrue(await runtime.sync_inbox(None))
        self.assertEqual(runtime.last_history_batch, {"checked": 1, "unavailable": 0, "directory_incomplete": True})
        self.assertEqual(Journal(self.journal.path).history(*self.scope, "fresh")[0]["message"], "1182")

    async def test_inbox_head_and_owner_open_chat_precede_archive_scan(self):
        self.journal.observe_threads(*self.scope, [(f"a{i}", "old") for i in range(8)])
        vault = ProfileVault(self.root/"vault", self.root/"scratch", os.urandom(32))
        runtime = RailwayBrowser(self.journal, self.scope, vault, "owner", "peer")
        runtime.requested_history = "z-open"
        head=["z-open","z-second","z-latest"]
        self.journal.observe_threads(*self.scope,[(key,key,"preview") for key in head],enqueue_new=False)
        observed = []
        async def read(frame, thread, **options):
            observed.append(thread)
            if thread == "z-second":
                raise LookupError("No text in this conversation")
        runtime.sync_thread = read
        with patch("railway_runtime.inbox_head", AsyncMock(return_value=["z-open", "z-second", "z-latest"])), \
             patch("railway_runtime.sync_thread_list", AsyncMock()):
            self.assertFalse(await runtime.sync_inbox(None))
            self.assertEqual(observed, ["z-open", "z-second", "z-latest"])
            self.assertEqual(runtime.inbox_order["z-open"], 0)
            self.assertIsNone(runtime.requested_history)
            observed.clear()
            await runtime.sync_inbox(None)
            self.assertEqual(observed, ["z-open", "z-latest"])

    async def test_native_audio_and_unsupported_attachment_are_distinct_messages(self):
        from playwright.async_api import async_playwright
        from web_history import capture_media
        async with async_playwright() as api:
            browser=await api.chromium.launch(channel=os.getenv("TIKTOK_TEST_BROWSER","chrome"))
            try:
                page=await browser.new_page()
                await page.set_content("""<button data-e2e="dm-new-conversation-item" aria-selected="true" data-conv-id="media">Test</button>
                  <section role="log" data-e2e="dm-new-message-list">
                  <div data-e2e="dm-new-chat-item"><a href="/@peer">Peer</a><i id="more-action-icon-msg-11"></i>
                    <audio controls></audio></div>
                  <div data-e2e="dm-new-chat-item"><a href="/@peer">Peer</a><i id="more-action-icon-msg-12"></i>
                    This message type is not supported here.</div></section>
                  <script>document.querySelector('audio').src=URL.createObjectURL(new Blob(['OggS-test'],{type:'audio/ogg'}));</script>""")
                await sync_open_thread(page,self.journal,*self.scope,"owner","media","peer",latest_first=True)
                await capture_media(page,self.journal,*self.scope,"media")
                rows=self.journal.history(*self.scope,"media")
                self.assertEqual([(r["media_kind"],r["media_ready"]) for r in rows],[("audio",1),("unsupported",0)])
                self.assertEqual(self.journal.media(*self.scope,"media","11"),("audio/ogg",b"OggS-test"))
            finally:
                await browser.close()

    async def test_decoded_video_and_neutral_placeholder_survive_reread(self):
        from playwright.async_api import async_playwright
        from web_history import capture_media
        # A single 16x16 VP8 frame. The rendered video has an untyped local blob.
        encoded="GkXfo59ChoEBQveBAULygQRC84EIQoKEd2VibUKHgQJChYECGFOAZwH/////////EU2bdKtNu4tTq4QVSalmU6yBoU27i1OrhBZUrmtTrIHLTbuMU6uEElTDZ1OsggEY7AEAAAAAAABoAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAVSalmpSrXsYMPQkBNgIxMYXZmNjMuMS4xMDFXQYxMYXZmNjMuMS4xMDEWVK5ryK4BAAAAAAAAP9eBAXPFiJfnksqx3jnCnIEAIrWcg3VuZIiBAIaFVl9WUDiDgQEj44OEAmJaAOCQsIEQuoEQmoECVbCEVbmBARJUw2fWc3OfY8CAZ8iZRaOHRU5DT0RFUkSHjExhdmY2My4xLjEwMXNzsWPAi2PFiJfnksqx3jnCZ8igRaOHRU5DT0RFUkSHk0xhdmM2My4xLjEwMSBsaWJ2cHgfQ7Z1wueBAKO9gQAAgPACAJ0BKhAAEAAARwiFhYiFhIgCAgJ1qgP4A/oCDU0YAP79bvP/45k3MMT/jm3/8WE8DijI//FRAA=="
        async with async_playwright() as api:
            browser=await api.chromium.launch(channel=os.getenv("TIKTOK_TEST_BROWSER","chrome"))
            try:
                page=await browser.new_page()
                await page.set_content("""<button data-e2e="dm-new-conversation-item" aria-selected="true" data-conv-id="media">Test</button>
                    <section role="log" data-e2e="dm-new-message-list">
                    <div data-e2e="dm-new-chat-item"><a href="/@peer">Peer</a><i id="more-action-icon-msg-21"></i><video muted preload="auto"></video></div>
                    <div data-e2e="dm-new-chat-item"><a href="/@peer">Peer</a><i id="more-action-icon-msg-22"></i>
                    <div data-e2e="voice-placeholder">This message type is not supported here.</div></div></section>""")
                await page.evaluate("""b=>{const el=document.querySelector('video');el.src=URL.createObjectURL(
                    new Blob([Uint8Array.from(atob(b),c=>c.charCodeAt(0))]));}""",encoded)
                await page.wait_for_function("document.querySelector('video').videoWidth===16")
                for _ in range(2):
                    await sync_open_thread(page,self.journal,*self.scope,"owner","media","peer",latest_first=True)
                    await capture_media(page,self.journal,*self.scope,"media")
                rows=Journal(self.journal.path).history(*self.scope,"media")
                self.assertEqual([(r["media_kind"],r["media_ready"]) for r in rows],[("video",1),("unsupported",0)])
                import base64
                self.assertEqual(self.journal.media(*self.scope,"media","21"),("video/webm",base64.b64decode(encoded)))
            finally:
                await browser.close()

    async def test_decoded_photo_from_untyped_native_blob(self):
        from playwright.async_api import async_playwright
        from web_history import capture_media
        async with async_playwright() as api:
            browser=await api.chromium.launch(channel=os.getenv("TIKTOK_TEST_BROWSER","chrome"))
            try:
                page=await browser.new_page()
                await page.set_content("""<button data-e2e="dm-new-conversation-item" aria-selected="true" data-conv-id="media">Test</button>
                    <section role="log" data-e2e="dm-new-message-list">
                    <div data-e2e="dm-new-chat-item"><a href="/@peer">Peer</a><i id="more-action-icon-msg-11"></i>
                    <div data-e2e="dm-new-image-card"><img></div></div></section>""")
                await page.evaluate("""async()=>{
                    const canvas=document.createElement('canvas');canvas.width=8;canvas.height=8;
                    canvas.getContext('2d').fillRect(0,0,8,8);
                    const encoded=await new Promise(resolve=>canvas.toBlob(resolve,'image/webp'));
                    const img=document.querySelector('img');
                    img.src=URL.createObjectURL(new Blob([await encoded.arrayBuffer()]));
                    await img.decode();
                }""")
                await sync_open_thread(page,self.journal,*self.scope,"owner","media","peer",latest_first=True)
                await capture_media(page,self.journal,*self.scope,"media")
                mime,data=self.journal.media(*self.scope,"media","11")
                self.assertEqual((mime,data[:4],data[8:12]),("image/webp",b"RIFF",b"WEBP"))
            finally:
                await browser.close()

    async def test_virtualized_lists_and_history(self):
        from playwright.async_api import async_playwright

        async with async_playwright() as api:
            browser = await api.chromium.launch(channel=os.getenv("TIKTOK_TEST_BROWSER", "chrome"))
            try:
                page = await browser.new_page()
                await page.context.set_offline(True)
                await page.set_content("""<style>
                  section {height:80px;overflow:auto} article {position:relative;height:400px}
                  article>div {position:absolute;height:20px}
                  </style><section><article id="dialogs"></article></section>
                  <div data-e2e="dm-new-message-list" role="log"><section><article id="history"></article></section></div>
                  <script>
                  for (const id of ['dialogs','history']) {
                    const list=document.getElementById(id), box=list.parentNode;
                    function paint() {
                      let html='';
                      for(let i=Math.floor(box.scrollTop/20); i<Math.min(20,Math.floor(box.scrollTop/20)+5); i++){
                        html += id==='dialogs'
                         ? '<div style="top:'+20*i+'px" data-e2e="dm-new-conversation-item" data-conv-id="d'+i+'" aria-selected="'+(i===19)+'"><span data-e2e="dm-new-conversation-nickname">Same title</span></div>'
                         : '<div style="top:'+20*i+'px" data-e2e="dm-new-chat-item"><a href="/@peer">Peer</a><span data-e2e="dm-new-message-text">same</span><i id="more-action-icon-msg-'+(i+1)+'"></i></div>';
                      }
                      list.innerHTML=html;
                    }
                    box.addEventListener('scroll', paint); paint();
                  }
                  </script>""")
                recent = await sync_thread_list(page, self.journal, *self.scope, recent_only=True, max_windows=2)
                self.assertLess(recent, 20)
                self.assertGreater(recent, 0)
                self.assertEqual(await sync_thread_list(page, self.journal, *self.scope), 20)
                self.assertEqual(len(self.journal.threads(*self.scope)), 20)
                await sync_open_thread(page,self.journal,*self.scope,"owner","d19","peer",latest_first=True)
                initial=self.journal.history(*self.scope,"d19")
                self.assertEqual(initial[-1]['message'],'20')
                self.assertLess(len(initial),20)
                await sync_open_thread(page, self.journal, *self.scope, "owner", "d19", "peer", backfill=True)
                history = self.journal.history(*self.scope, "d19")
                self.assertEqual([r["message"] for r in history], [str(i) for i in range(1,21)])
                await sync_open_thread(page, self.journal, *self.scope, "owner", "d19", "peer")
                self.assertEqual(history, self.journal.history(*self.scope, "d19"))
            finally:
                await browser.close()
    async def test_provisional_send_echo_waits_for_observable_id(self):
        from types import SimpleNamespace
        self.seed()
        request=self.enqueue()
        job=self.journal.claim({},time.time())
        self.journal.submitted(job)
        observations=[]
        async def read(*args,**kwargs):
            observations.append(args)
            if len(observations)==1:
                raise LookupError('Virtual list repaint')
            if len(observations)==2:
                normalize([{'body':job['body'],'sender':'/@owner'}],'owner')
                self.fail('A provisional bubble must not advance history')
            self.journal.page(*self.scope,'thread',[row(12),row(13,job['body'],'owner')],previous='12')
        browser=SimpleNamespace(journal=self.journal,scope=self.scope,owner='owner')
        editor=SimpleNamespace(evaluate=AsyncMock(return_value=''))
        with patch('railway_runtime.sync_open_thread',side_effect=read):
            receipt=await RailwayBrowser.wait_for_send_echo(browser,None,editor,job,'12','peer')
        self.journal.complete_send(job,receipt)
        self.assertEqual(self.journal.command(*self.scope,request),{'status':'accepted','receipt':'13'})
        self.assertEqual(len(observations),3)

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
