"""Durable per-account TikTok history and outbound commands for a single gateway volume."""
import hashlib
import math
import re
from datetime import datetime
import sqlite3
import shutil
from pathlib import Path
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass
from uuid import UUID


class Conflict(ValueError):
    pass


class TransportUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class SendReceipt:
    """A transport acknowledgement correlated with this specific invocation."""
    tenant: str
    account: str
    thread: str
    request: str
    message: str


def identifier(value):
    if not isinstance(value, str) or not value or len(value) > 200 or any(ord(c) < 33 for c in value):
        raise ValueError("Invalid identifier")
    return value


def text_body(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 6000:
        raise ValueError("Invalid message")
    return value


def shared_phone_candidates(body):
    """Read explicitly shared numbers without inferring a provider identity."""
    numbers = {
        "+" + re.sub(r"[^0-9]", "", match)
        for match in re.findall(r"(?<![\w+])\+[1-9](?:[ ().-]?[0-9]){7,14}(?![0-9 -]*[0-9])", body)
    }
    # The TikTok workspace uses Azerbaijani numbering. A standalone number can
    # use the local trunk prefix. Leave digits embedded in prose or IDs alone.
    if re.fullmatch(r"[0-9\s().-]+", body.strip()):
        digits = re.sub(r"[^0-9]", "", body)
        if re.fullmatch(r"0[1-9][0-9]{8}", digits):
            numbers.add("+994" + digits[1:])
        elif re.fullmatch(r"994[1-9][0-9]{8}", digits):
            numbers.add("+" + digits)
    return numbers


def message_time(key, stamp=None):
    """Unix seconds from the message element, or the epoch bits of a native TikTok ID."""
    if stamp:
        try:
            date = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
            if date.tzinfo is not None and 1451606400 <= date.timestamp() <= time.time() + 86400:
                return date.timestamp()
        except (TypeError, ValueError, OverflowError):
            pass
    if re.fullmatch(r"[1-9][0-9]{18}", key):
        seconds = int(key) >> 32
        if 1451606400 <= seconds <= time.time() + 86400:
            return seconds
    return None


SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
  tenant TEXT NOT NULL, account TEXT NOT NULL, enabled INTEGER NOT NULL,
  interval_s INTEGER NOT NULL, due REAL NOT NULL,
  PRIMARY KEY (tenant, account)
);
CREATE TABLE IF NOT EXISTS qr_pauses (
  tenant TEXT NOT NULL, account TEXT NOT NULL, reason TEXT NOT NULL, retry_at REAL NOT NULL,
  PRIMARY KEY (tenant, account), FOREIGN KEY (tenant, account) REFERENCES accounts
);
CREATE TABLE IF NOT EXISTS messages (
  sequence INTEGER PRIMARY KEY AUTOINCREMENT,
  tenant TEXT NOT NULL, account TEXT NOT NULL, thread TEXT NOT NULL, message TEXT NOT NULL,
  sender TEXT NOT NULL, outgoing INTEGER NOT NULL, body TEXT NOT NULL,
  UNIQUE (tenant, account, thread, message),
  FOREIGN KEY (tenant, account) REFERENCES accounts
);
CREATE TABLE IF NOT EXISTS checkpoints (
  tenant TEXT NOT NULL, account TEXT NOT NULL, thread TEXT NOT NULL, message TEXT NOT NULL,
  PRIMARY KEY (tenant, account, thread),
  FOREIGN KEY (tenant, account, thread, message) REFERENCES messages (tenant,account,thread,message)
);
CREATE TABLE IF NOT EXISTS outbox (
  tenant TEXT NOT NULL, account TEXT NOT NULL, request TEXT NOT NULL,
  thread TEXT NOT NULL, body TEXT NOT NULL, status TEXT NOT NULL, created REAL NOT NULL,
  receipt TEXT,
  PRIMARY KEY (tenant, account, request),
  FOREIGN KEY (tenant, account) REFERENCES accounts
);
CREATE INDEX IF NOT EXISTS history_page ON messages(tenant, account, thread, sequence);
CREATE INDEX IF NOT EXISTS ready_send ON outbox(status, created);
CREATE INDEX IF NOT EXISTS due_sync ON accounts(enabled, due);
CREATE TABLE IF NOT EXISTS threads (
  tenant TEXT NOT NULL, account TEXT NOT NULL, thread TEXT NOT NULL, title TEXT NOT NULL,
  PRIMARY KEY (tenant,account,thread), FOREIGN KEY (tenant,account) REFERENCES accounts
);
CREATE TABLE IF NOT EXISTS thread_peers (
  tenant TEXT NOT NULL, account TEXT NOT NULL, thread TEXT NOT NULL, peer TEXT NOT NULL,
  PRIMARY KEY (tenant,account,thread),
  FOREIGN KEY (tenant,account,thread) REFERENCES threads(tenant,account,thread)
);
CREATE TABLE IF NOT EXISTS inbox_activity (
  tenant TEXT NOT NULL, account TEXT NOT NULL, thread TEXT NOT NULL,
  signature TEXT NOT NULL, pending_since REAL, retry_at REAL NOT NULL DEFAULT 0, head_rank INTEGER,
  PRIMARY KEY(tenant,account,thread), FOREIGN KEY(tenant,account,thread) REFERENCES threads
);
CREATE INDEX IF NOT EXISTS inbox_activity_pending ON inbox_activity(tenant,account,pending_since)
  WHERE pending_since IS NOT NULL;
CREATE TABLE IF NOT EXISTS dialog_work (
  tenant TEXT NOT NULL, account TEXT NOT NULL, thread TEXT NOT NULL,
  state TEXT NOT NULL, operator TEXT NOT NULL, revision INTEGER NOT NULL,
  PRIMARY KEY(tenant,account,thread), FOREIGN KEY(tenant,account,thread) REFERENCES threads
);
CREATE TABLE IF NOT EXISTS dialog_work_events (
  tenant TEXT NOT NULL, account TEXT NOT NULL, thread TEXT NOT NULL, revision INTEGER NOT NULL,
  state TEXT NOT NULL, operator TEXT NOT NULL, occurred INTEGER NOT NULL,
  PRIMARY KEY(tenant,account,thread,revision), FOREIGN KEY(tenant,account,thread) REFERENCES threads
);
CREATE TABLE IF NOT EXISTS dialog_incoming (
  tenant TEXT NOT NULL, account TEXT NOT NULL, thread TEXT NOT NULL, position INTEGER NOT NULL,
  PRIMARY KEY (tenant,account,thread,position),
  FOREIGN KEY (tenant,account,thread) REFERENCES threads(tenant,account,thread)
);
CREATE TABLE IF NOT EXISTS peer_avatars (
  tenant TEXT NOT NULL,account TEXT NOT NULL,thread TEXT NOT NULL,peer TEXT NOT NULL,
  checked_at INTEGER NOT NULL,image BLOB,PRIMARY KEY(tenant,account,thread),
  FOREIGN KEY(tenant,account,thread) REFERENCES thread_peers
);
CREATE INDEX IF NOT EXISTS phone_scan_page ON messages(tenant,account,sequence);
CREATE TABLE IF NOT EXISTS message_quotes (
  tenant TEXT NOT NULL,account TEXT NOT NULL,thread TEXT NOT NULL,message TEXT NOT NULL,body TEXT NOT NULL,quoted_id TEXT,
  PRIMARY KEY(tenant,account,thread,message),FOREIGN KEY(tenant,account,thread,message) REFERENCES messages(tenant,account,thread,message)
);
CREATE TABLE IF NOT EXISTS message_media (
  tenant TEXT NOT NULL, account TEXT NOT NULL, thread TEXT NOT NULL, message TEXT NOT NULL,
  kind TEXT NOT NULL, mime TEXT, content BLOB, share_url TEXT,
  PRIMARY KEY(tenant,account,thread,message),
  FOREIGN KEY(tenant,account,thread,message) REFERENCES messages(tenant,account,thread,message)
);
CREATE TABLE IF NOT EXISTS account_generations (
  tenant TEXT NOT NULL,account TEXT NOT NULL,generation TEXT NOT NULL,PRIMARY KEY(tenant,account)
);
CREATE TABLE IF NOT EXISTS manual_dialog_phones (
  tenant TEXT NOT NULL, account TEXT NOT NULL, thread TEXT NOT NULL, phone TEXT NOT NULL, operator TEXT NOT NULL,
  PRIMARY KEY(tenant,account,thread), FOREIGN KEY(tenant,account,thread) REFERENCES threads(tenant,account,thread)
);
CREATE TABLE IF NOT EXISTS verified_phones (
  tenant TEXT NOT NULL, account TEXT NOT NULL, thread TEXT NOT NULL, peer TEXT NOT NULL, phone TEXT NOT NULL,
  PRIMARY KEY(tenant,account,thread), FOREIGN KEY(tenant,account,thread) REFERENCES thread_peers(tenant,account,thread)
);
CREATE TABLE IF NOT EXISTS contact_phone_evidence (
  tenant TEXT NOT NULL, account TEXT NOT NULL, thread TEXT NOT NULL, message TEXT NOT NULL, phone TEXT NOT NULL,
  PRIMARY KEY(tenant,account,thread,message,phone),
  FOREIGN KEY(tenant,account,thread,message) REFERENCES messages(tenant,account,thread,message)
);
CREATE TABLE IF NOT EXISTS phone_scan_cursor (
  tenant TEXT NOT NULL, account TEXT NOT NULL, sequence INTEGER NOT NULL, PRIMARY KEY(tenant,account)
);
CREATE TABLE IF NOT EXISTS dialog_reads (
  tenant TEXT NOT NULL, account TEXT NOT NULL, thread TEXT NOT NULL, operator TEXT NOT NULL, position INTEGER NOT NULL,
  PRIMARY KEY (tenant,account,thread,operator),
  FOREIGN KEY (tenant,account,thread) REFERENCES threads(tenant,account,thread)
);
"""


class Journal:
    def __init__(self, path):
        self.path = path
        with closing(self.connection()) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)
        with self.transaction() as db:
            from comments import install
            install(db)
            db.execute("INSERT OR IGNORE INTO account_generations SELECT tenant,account,lower(hex(randomblob(16))) FROM accounts")
            if "position" not in {r["name"] for r in db.execute("PRAGMA table_info(messages)")}:
                db.execute("ALTER TABLE messages ADD COLUMN position INTEGER")
                db.execute("UPDATE messages SET position=sequence")
            if "sent_at" not in {r["name"] for r in db.execute("PRAGMA table_info(messages)")}:
                db.execute("ALTER TABLE messages ADD COLUMN sent_at REAL")
                db.execute("ALTER TABLE messages ADD COLUMN recorded_at REAL")
                db.create_function("tiktok_time", 1, message_time)
                db.execute("UPDATE messages SET sent_at=tiktok_time(message)")
            if "changed" not in {r["name"] for r in db.execute("PRAGMA table_info(inbox_activity)")}:
                db.execute("ALTER TABLE inbox_activity ADD COLUMN changed INTEGER NOT NULL DEFAULT 0")
                db.execute("""INSERT OR IGNORE INTO threads(tenant,account,thread,title)
                              SELECT DISTINCT tenant,account,thread,'' FROM messages""")
            if "failures" not in {r["name"] for r in db.execute("PRAGMA table_info(inbox_activity)")}:
                db.execute("ALTER TABLE inbox_activity ADD COLUMN failures INTEGER NOT NULL DEFAULT 0")
            if "list_at" not in {r["name"] for r in db.execute("PRAGMA table_info(inbox_activity)")}:
                db.execute("ALTER TABLE inbox_activity ADD COLUMN list_at REAL")
            if "head_verified_at" not in {r["name"] for r in db.execute("PRAGMA table_info(inbox_activity)")}:
                db.execute("ALTER TABLE inbox_activity ADD COLUMN head_verified_at REAL")
            if "dispatch_position" not in {r["name"] for r in db.execute("PRAGMA table_info(outbox)")}:
                db.execute("ALTER TABLE outbox ADD COLUMN dispatch_position INTEGER")
            if "work_revision" not in {r["name"] for r in db.execute("PRAGMA table_info(outbox)")}:
                db.execute("ALTER TABLE outbox ADD COLUMN work_revision INTEGER")
                # Old acknowledgements had no request correlation or dispatch boundary.
                db.execute("UPDATE outbox SET status='unknown',receipt=NULL WHERE status='accepted'")
            if "operator" not in {r["name"] for r in db.execute("PRAGMA table_info(outbox)")}:
                db.execute("ALTER TABLE outbox ADD COLUMN operator TEXT")
            db.execute("CREATE INDEX IF NOT EXISTS outbox_confirmed_receipt ON outbox(tenant,account,thread,receipt) WHERE status='accepted'")
            db.execute("CREATE INDEX IF NOT EXISTS outbox_dialog_operator ON outbox(tenant,account,thread,operator,created DESC) WHERE status!='accepted'")
            if "submission_observation" not in {r["name"] for r in db.execute("PRAGMA table_info(outbox)")}:
                db.execute("ALTER TABLE outbox ADD COLUMN submission_observation TEXT")
            if "failure_stage" not in {r["name"] for r in db.execute("PRAGMA table_info(outbox)")}:
                db.execute("ALTER TABLE outbox ADD COLUMN failure_stage TEXT")
            if "submitted_at" not in {r["name"] for r in db.execute("PRAGMA table_info(outbox)")}:
                db.execute("ALTER TABLE outbox ADD COLUMN submitted_at REAL")
                db.execute("ALTER TABLE outbox ADD COLUMN claimed_at REAL")
            if "candidate" not in {r["name"] for r in db.execute("PRAGMA table_info(outbox)")}:
                db.execute("ALTER TABLE outbox ADD COLUMN candidate TEXT")
            if "dispatch_started" not in {r["name"] for r in db.execute("PRAGMA table_info(outbox)")}:
                db.execute("ALTER TABLE outbox ADD COLUMN dispatch_started REAL")
            if "content_sha256" not in {r["name"] for r in db.execute("PRAGMA table_info(message_media)")}:
                db.execute("ALTER TABLE message_media ADD COLUMN content_sha256 TEXT")
            if "file_digest" not in {r["name"] for r in db.execute("PRAGMA table_info(outbox)")}:
                db.execute("ALTER TABLE outbox ADD COLUMN file_digest TEXT")
            db.execute("""CREATE TABLE IF NOT EXISTS outgoing_files(tenant TEXT,account TEXT,request TEXT,mime TEXT,
                content BLOB NOT NULL,PRIMARY KEY(tenant,account,request))""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS release_outgoing_file AFTER UPDATE OF status ON outbox
                WHEN NEW.status IN ('unknown','submitted','cancelled','accepted') AND NEW.file_digest IS NOT NULL BEGIN
                DELETE FROM outgoing_files WHERE tenant=NEW.tenant AND account=NEW.account AND request=NEW.request; END""")
            if "agent_id" not in {r["name"] for r in db.execute("PRAGMA table_info(outbox)")}:
                for field in ("agent_id","generation","incoming_id","policy_revision"):
                    db.execute("ALTER TABLE outbox ADD COLUMN "+field+" TEXT")
            db.execute("""CREATE TABLE IF NOT EXISTS reply_claims(tenant TEXT,account TEXT,generation TEXT,
                thread TEXT,incoming_id TEXT,request TEXT NOT NULL,PRIMARY KEY(tenant,account,generation,thread,incoming_id))""")
            db.execute("""CREATE TABLE IF NOT EXISTS transport_start(tenant TEXT,account TEXT,generation TEXT,
                seq INTEGER NOT NULL,PRIMARY KEY(tenant,account,generation))""")
            db.execute("""CREATE TABLE IF NOT EXISTS transport_events(seq INTEGER PRIMARY KEY AUTOINCREMENT,
                tenant TEXT NOT NULL,account TEXT NOT NULL,generation TEXT NOT NULL,thread TEXT NOT NULL,
                kind TEXT NOT NULL, reference TEXT NOT NULL, state TEXT,receipt TEXT)""")
            db.execute("""CREATE INDEX IF NOT EXISTS transport_event_page ON transport_events(tenant,account,generation,seq)""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS transport_incoming AFTER INSERT ON dialog_incoming BEGIN
                INSERT INTO transport_events(tenant,account,generation,thread,kind,reference)
                SELECT m.tenant,m.account,g.generation,m.thread,'incoming',m.message FROM messages m
                JOIN account_generations g USING(tenant,account) WHERE m.tenant=NEW.tenant AND m.account=NEW.account
                AND m.thread=NEW.thread AND m.position=NEW.position; END""")
            db.execute("""CREATE INDEX IF NOT EXISTS transport_incoming_key ON transport_events(tenant,account,generation,
                thread,reference) WHERE kind='incoming'""")
            for name,event in (("queued","INSERT"),("status","UPDATE OF status")):
                condition="NEW.generation IS NOT NULL" + (" AND NEW.status<>OLD.status" if name=="status" else "")
                db.execute(f"""CREATE TRIGGER IF NOT EXISTS transport_{name} AFTER {event} ON outbox WHEN {condition} BEGIN
                    INSERT INTO transport_events(tenant,account,generation,thread,kind,reference,state,receipt)
                    VALUES(NEW.tenant,NEW.account,NEW.generation,NEW.thread,'command',NEW.request,NEW.status,NEW.receipt); END""")
            db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS thread_position
                          ON messages(tenant,account,thread,position)""")
            db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS confirmed_receipt
                          ON outbox(tenant,account,thread,receipt) WHERE receipt IS NOT NULL""")
            db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS pending_receipt
                          ON outbox(tenant,account,thread,candidate) WHERE candidate IS NOT NULL""")

    def observe_threads(self, tenant, account, items, *, enqueue_new=False, front=False, track_new=False):
        if not 1 <= len(items) <= 1000:
            raise ValueError("Invalid conversation window")
        with self.transaction() as db:
            self.active(db, tenant, account)
            now=time.time()
            changed=0
            if front:
                placeholders=",".join("?" for _ in items)
                db.execute(f"""UPDATE inbox_activity SET head_rank=NULL WHERE tenant=? AND account=?
                        AND head_rank IS NOT NULL AND thread NOT IN ({placeholders})""",
                        (tenant,account,*(item[0] for item in items)))
            for rank,item in enumerate(items):
                thread,title=item[:2]
                if not isinstance(title, str) or len(title) > 500:
                    raise ValueError("Invalid conversation name")
                db.execute("""INSERT INTO threads VALUES(?,?,?,?) ON CONFLICT(tenant,account,thread)
                              DO UPDATE SET title=excluded.title WHERE excluded.title!=''""",
                           (tenant, account, identifier(thread), title))
                if len(item)>=3:
                    signature=hashlib.sha256(item[2].encode()).hexdigest()
                    observation=db.execute("""INSERT INTO inbox_activity(tenant,account,thread,signature,pending_since,changed)
                          VALUES(?,?,?,?,?,?) ON CONFLICT(tenant,account,thread) DO UPDATE SET
                          signature=excluded.signature, pending_since=coalesce(inbox_activity.pending_since,?),
                          retry_at=0,failures=0,changed=1 WHERE inbox_activity.signature<>excluded.signature""",
                          (tenant,account,thread,signature,now if enqueue_new else None,int(track_new),now))
                    changed+=observation.rowcount
                    if len(item)>3 and (reported:=message_time("",item[3])):
                        db.execute("UPDATE inbox_activity SET list_at=? WHERE tenant=? AND account=? AND thread=? AND list_at IS NOT ?",
                                   (reported,tenant,account,thread,reported))
                    if front:
                        db.execute("""UPDATE inbox_activity SET head_rank=?, pending_since=CASE
                              WHEN head_rank IS NULL OR head_rank>? THEN coalesce(pending_since,?) ELSE pending_since END
                              WHERE tenant=? AND account=? AND thread=?""",(rank,rank,now,tenant,account,thread))
            return changed

    def pending_threads(self, tenant, account, limit=8):
        with closing(self.connection()) as db:
            return [row["thread"] for row in db.execute("""SELECT thread FROM inbox_activity
                    WHERE tenant=? AND account=? AND pending_since IS NOT NULL AND retry_at<=?
                    ORDER BY head_rank IS NULL,changed DESC,head_rank,pending_since,rowid LIMIT ?""",(tenant,account,time.time(),limit))]

    def set_manual_phone(self, tenant, account, thread, operator, phone, previous):
        if not isinstance(phone,str) or (phone and not re.fullmatch(r"\+[1-9][0-9]{6,14}",phone)):
            raise ValueError("Invalid international phone")
        scope = tenant, account, identifier(thread)
        with self.transaction() as db:
            self.active(db,tenant,account)
            if not db.execute("SELECT 1 FROM dialog_work WHERE tenant=? AND account=? AND thread=? AND state='accepted' AND operator=?", (*scope,operator)).fetchone():
                raise PermissionError("Conversation assignment required")
            row=db.execute("SELECT phone FROM manual_dialog_phones WHERE tenant=? AND account=? AND thread=?",scope).fetchone()
            if previous != (row["phone"] if row else ""):
                raise Conflict("Phone changed")
            db.execute("DELETE FROM manual_dialog_phones WHERE tenant=? AND account=? AND thread=?",scope)
            if phone:
                db.execute("INSERT INTO manual_dialog_phones VALUES(?,?,?,?,?)",(*scope,phone,operator))
        return {"manual_phone":phone}

    def update_verified_phone(self, tenant, account, thread, peer, phone):
        if phone is not None and not re.fullmatch(r"\+[1-9]\d{6,14}",phone,re.ASCII):
            raise ValueError("Invalid confirmed phone")
        with self.transaction() as db:
            self.active(db,tenant,account)
            row=db.execute("SELECT peer FROM thread_peers WHERE tenant=? AND account=? AND thread=?",(tenant,account,thread)).fetchone()
            if not row or row["peer"]!=peer:
                raise Conflict("Contact card peer mismatch")
            db.execute("DELETE FROM verified_phones WHERE tenant=? AND account=? AND thread=?",(tenant,account,thread))
            if phone:
                db.execute("INSERT INTO verified_phones VALUES(?,?,?,?,?)",(tenant,account,thread,peer,phone))

    def thread_proof(self, tenant, account, thread):
        with closing(self.connection()) as db:
            db.execute("BEGIN")
            self.active(db,tenant,account)
            row=db.execute("""SELECT p.peer,v.phone FROM threads t LEFT JOIN thread_peers p USING(tenant,account,thread)
                LEFT JOIN verified_phones v USING(tenant,account,thread,peer)
                WHERE t.tenant=? AND t.account=? AND t.thread=?""",(tenant,account,identifier(thread))).fetchone()
            if not row:
                raise LookupError("Unknown conversation")
            gen=db.execute("SELECT generation FROM account_generations WHERE tenant=? AND account=?",(tenant,account)).fetchone()
            proof={"thread":thread,"generation":gen["generation"]}
            if row["peer"]:
                proof["peer"]=row["peer"]
            if row["phone"]:
                proof.update(confirmed_phone=row["phone"],phone_origin="tiktok_contact_card")
            return proof

    def scan_phones(self, tenant, account, limit=150):
        # Examine a bounded page outside the browser slot. Only direct inbound text supplies evidence.
        with self.transaction() as db:
            rows = db.execute("""SELECT sequence,thread,message,body,outgoing FROM messages
                WHERE tenant=? AND account=? AND sequence>coalesce(
                  (SELECT sequence FROM phone_scan_cursor WHERE tenant=? AND account=?),0)
                ORDER BY sequence LIMIT ?""",(tenant,account,tenant,account,limit)).fetchall()
            for row in rows:
                if row["outgoing"]:
                    continue
                for number in shared_phone_candidates(row["body"]):
                    db.execute("INSERT OR IGNORE INTO contact_phone_evidence VALUES(?,?,?,?,?)",
                               (tenant,account,row["thread"],row["message"],number))
            if rows:
                db.execute("INSERT OR REPLACE INTO phone_scan_cursor VALUES(?,?,?)",(tenant,account,rows[-1]["sequence"]))

    def dialogue_phone(self, tenant, account, thread):
        """Recover old shared numbers even when the background scan has advanced."""
        scope = tenant, account, identifier(thread)
        with closing(self.connection()) as db:
            self.active(db, tenant, account)
            route = db.execute("""SELECT m.phone AS manual, v.phone AS verified
                FROM threads t LEFT JOIN thread_peers p USING (tenant,account,thread)
                LEFT JOIN manual_dialog_phones m USING (tenant,account,thread)
                LEFT JOIN verified_phones v ON (v.tenant,v.account,v.thread,v.peer)=(t.tenant,t.account,t.thread,p.peer)
                WHERE (t.tenant,t.account,t.thread)=(?,?,?)""", scope).fetchone()
            if route is None:
                raise LookupError("Unknown conversation")
            for key, origin in (("manual", "staff"), ("verified", "tiktok_contact_card")):
                if route[key]:
                    return {"available": True, "phone": route[key], "phone_origin": origin}
            numbers = {r["phone"] for r in db.execute("""SELECT DISTINCT phone FROM contact_phone_evidence
                WHERE tenant=? AND account=? AND thread=? LIMIT 2""", scope)}
            for row in db.execute("""SELECT body FROM messages WHERE tenant=? AND account=? AND thread=? AND outgoing=0
                ORDER BY sequence DESC LIMIT 50""", scope):
                numbers.update(shared_phone_candidates(row["body"]))
                if len(numbers) > 1:
                    return {"available": False, "reason": "multiple_shared_numbers"}
            if len(numbers) == 1:
                return {"available": True, "phone": next(iter(numbers)), "phone_origin": "customer_message"}
            return {"available": False}

    def avatar(self, tenant, account, thread):
        with closing(self.connection()) as db:
            self.active(db,tenant,account)
            row=db.execute("SELECT image FROM peer_avatars WHERE tenant=? AND account=? AND thread=? AND image IS NOT NULL",
                           (tenant,account,identifier(thread))).fetchone()
            if not row:raise LookupError("No avatar")
            return row["image"]

    def avatar_due(self, tenant, account, thread):
        with closing(self.connection()) as db:
            return not db.execute("SELECT 1 FROM peer_avatars WHERE tenant=? AND account=? AND thread=? AND checked_at>?",
                                  (tenant,account,thread,time.time()-86400)).fetchone()

    def save_avatar(self, tenant, account, thread, peer, image):
        if image and (len(image)>128*1024 or not image.startswith(b"\x89PNG\r\n\x1a\n")):
            raise ValueError("Unexpected avatar")
        with self.transaction() as db:
            self.active(db,tenant,account)
            db.execute("""INSERT INTO peer_avatars SELECT tenant,account,thread,peer,?,? FROM thread_peers
                          WHERE tenant=? AND account=? AND thread=? AND peer=?
                          ON CONFLICT(tenant,account,thread) DO UPDATE SET checked_at=excluded.checked_at,image=excluded.image""",
                       (int(time.time()),image,tenant,account,thread,peer))

    def media(self, tenant, account, thread, message):
        with closing(self.connection()) as db:
            self.active(db,tenant,account)
            data=db.execute("""SELECT mime,content FROM message_media WHERE tenant=? AND account=? AND thread=?
                AND message=? AND content IS NOT NULL""",(tenant,account,identifier(thread),identifier(message))).fetchone()
            if not data:
                raise LookupError("Attachment unavailable")
            return data["mime"], data["content"]

    def media_capacity(self):
        # Leave space for WAL, text history, outbox and the encrypted profile even with a large inbox.
        return shutil.disk_usage(Path(self.path).parent).free > 192*1024*1024

    def save_media(self, tenant, account, thread, message, mime, content):
        if not 0<len(content)<=12*1024*1024:
            raise ValueError("Invalid media size")
        if not self.media_capacity():return
        kind=mime.split("/")[0]
        if mime not in {"audio/mpeg","audio/mp4","audio/ogg","audio/webm","audio/wav","video/mp4","video/webm","image/jpeg","image/png","image/webp","image/gif"}:
            raise ValueError("Unsupported content type")
        with self.transaction() as db:
            self.active(db,tenant,account)
            used=db.execute("SELECT coalesce(sum(length(content)),0) FROM message_media WHERE tenant=? AND account=?",
                            (tenant,account)).fetchone()[0]
            if used+len(content)>256*1024*1024:
                return
            db.execute("""UPDATE message_media SET mime=?,content=?,content_sha256=?
                          WHERE tenant=? AND account=? AND thread=? AND message=? AND kind=? AND content IS NULL""",
                       (mime,content,hashlib.sha256(content).hexdigest(),tenant,account,thread,message,kind))

    def missing_media(self, tenant, account, thread):
        if not self.media_capacity():return set()
        with closing(self.connection()) as db:
            return {r[0] for r in db.execute("""SELECT message FROM message_media
                WHERE tenant=? AND account=? AND thread=? AND content IS NULL AND kind IN ('audio','video','image')
                ORDER BY rowid DESC LIMIT 24""",(tenant,account,thread))}

    def has_inbox_observations(self, tenant, account):
        with closing(self.connection()) as db:
            return bool(db.execute("SELECT 1 FROM inbox_activity WHERE tenant=? AND account=? LIMIT 1",
                                   (tenant,account)).fetchone())

    def deferred_threads(self, tenant, account):
        """An unchanged failed preview must not monopolize the next foreground scan."""
        with closing(self.connection()) as db:
            return {row["thread"] for row in db.execute("""
                SELECT thread FROM inbox_activity WHERE tenant=? AND account=? AND retry_at>?
            """,(tenant,account,time.time()))}

    def resolve_activity(self, tenant, account, thread, success):
        with self.transaction() as db:
            if success:
                db.execute("""UPDATE inbox_activity SET pending_since=NULL,retry_at=0,failures=0,
                    head_verified_at=? WHERE tenant=? AND account=? AND thread=?""",
                           (time.time(),tenant,account,thread))
            else:
                db.execute("""UPDATE inbox_activity SET pending_since=coalesce(pending_since,?),
                    retry_at=?+min(180,8*(1 << min(5,failures))),failures=min(failures+1,6)
                    WHERE tenant=? AND account=? AND thread=?""",(time.time(),time.time(),tenant,account,thread))

    def threads(self, tenant, account, after="", limit=100, *, reply_peer=None, operator=None, snapshot=False):
        if type(limit) is not int or not 1 <= limit <= (500 if snapshot else 100):
            raise ValueError("Invalid pagination")
        if after != "":
            identifier(after)
        with closing(self.connection()) as db:
            self.active(db, tenant, account)
            rows = db.execute("""SELECT t.thread,t.title,p.peer,substr(m.body,1,160) AS preview,nullif(max(coalesce(m.sent_at,0),coalesce(a.list_at,0)),0) AS last_message_at,
                               (SELECT checked_at FROM peer_avatars a WHERE (a.tenant,a.account,a.thread)=(t.tenant,t.account,t.thread) AND a.image IS NOT NULL) AS avatar_version,
                               (SELECT phone FROM manual_dialog_phones m WHERE (m.tenant,m.account,m.thread)=(t.tenant,t.account,t.thread)) AS manual_phone,
                               (SELECT phone FROM verified_phones v WHERE (v.tenant,v.account,v.thread,v.peer)=(t.tenant,t.account,t.thread,p.peer)) AS confirmed_phone,
                               (SELECT CASE WHEN count(DISTINCT phone)=1 THEN min(phone) END FROM contact_phone_evidence e
                                WHERE (e.tenant,e.account,e.thread)=(t.tenant,t.account,t.thread)) AS shared_phone,
                               w.state,w.operator,w.revision,EXISTS (SELECT 1 FROM dialog_incoming i WHERE (i.tenant,i.account,i.thread)=(t.tenant,t.account,t.thread)) AS live_incoming,n.unread,n.last_incoming,
                               (SELECT message FROM messages WHERE tenant=t.tenant AND account=t.account
                                AND thread=t.thread AND position=n.last_incoming) AS last_incoming_id
                        FROM threads t LEFT JOIN inbox_activity a USING(tenant,account,thread) LEFT JOIN thread_peers p USING(tenant,account,thread)
                        LEFT JOIN dialog_work w USING(tenant,account,thread)
                        LEFT JOIN checkpoints c USING(tenant,account,thread)
                        LEFT JOIN messages m ON (m.tenant,m.account,m.thread,m.message)=
                                                (c.tenant,c.account,c.thread,c.message)
                        LEFT JOIN (
                          SELECT i.tenant,i.account,i.thread,count(*) AS unread,max(i.position) AS last_incoming
                          FROM dialog_incoming i LEFT JOIN dialog_reads r ON
                            (i.tenant,i.account,i.thread,r.operator)=(r.tenant,r.account,r.thread,?)
                          WHERE i.tenant=? AND i.account=? AND i.position>coalesce(r.position,0)
                          GROUP BY i.tenant,i.account,i.thread
                        ) n USING(tenant,account,thread)
                        WHERE t.tenant=? AND t.account=? AND t.thread>? ORDER BY t.thread LIMIT ?""",
                              (operator, tenant, account, tenant, account, after, limit))
            return [{"thread":row["thread"], "title":row["title"],
                     **({"verified_peer_handle":row["peer"]} if row["peer"] else {}),
                     **({"avatar_version":row["avatar_version"]} if row["avatar_version"] else {}),
                     **({"manual_phone":row["manual_phone"]} if row["manual_phone"] else {}),
                     **({"confirmed_phone":row["confirmed_phone"]} if row["confirmed_phone"] else {}),
                     **({"shared_phone":row["shared_phone"]} if row["shared_phone"] else {}),
                     **({"last_message_at":row["last_message_at"]} if row["last_message_at"] else {}),
                     **({"preview":row["preview"]} if row["preview"] else {}),
                     **({"state":row["state"] or ("waiting" if row["live_incoming"] else "idle"),"operator":row["operator"],
                        "unread":row["unread"] or 0,"last_incoming_id":row["last_incoming_id"],
                        "revision":row["revision"] or 0,"can_reply":bool(row["peer"] and
                        row["state"]=="accepted" and row["operator"]==operator)} if operator else
                        {"can_reply":row["peer"] == reply_peer} if reply_peer is not None else {})} for row in rows]

    def connection(self):
        db = sqlite3.connect(self.path, isolation_level=None, timeout=3)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db

    @contextmanager
    def transaction(self):
        with closing(self.connection()) as db:
            db.execute("BEGIN IMMEDIATE")
            with db:
                yield db

    def configure(self, tenant, account, interval_s):
        scope = (str(UUID(tenant)), str(UUID(account)))
        if type(interval_s) is not int or not 15 <= interval_s <= 86400:
            raise ValueError("Invalid sync interval")
        with self.transaction() as db:
            db.execute("""INSERT INTO accounts VALUES(?,?,1,?,0)
                       ON CONFLICT(tenant,account) DO UPDATE SET interval_s=excluded.interval_s""",
                       (*scope, interval_s))
            db.execute("INSERT OR IGNORE INTO account_generations VALUES(?,?,lower(hex(randomblob(16))))",scope)

    @staticmethod
    def active(db, tenant, account):
        if not db.execute("SELECT 1 FROM accounts WHERE tenant=? AND account=? AND enabled=1",
                          (tenant, account)).fetchone():
            raise LookupError("Account unavailable")

    def enable(self, tenant, account):
        with self.transaction() as db:
            db.execute("UPDATE accounts SET enabled=1,due=0 WHERE tenant=? AND account=?", (tenant,account))
            db.execute("DELETE FROM qr_pauses WHERE tenant=? AND account=?", (tenant, account))

    def pairing_pause(self, tenant, account):
        with closing(self.connection()) as db:
            row = db.execute("SELECT reason, retry_at FROM qr_pauses WHERE tenant=? AND account=?",
                             (tenant, account)).fetchone()
            return (row["reason"], row["retry_at"]) if row else (None, 0)

    def postpone_pairing(self, tenant, account, reason, retry_at):
        with self.transaction() as db:
            db.execute("""INSERT INTO qr_pauses VALUES(?,?,?,?) ON CONFLICT(tenant,account)
                          DO UPDATE SET reason=excluded.reason, retry_at=excluded.retry_at
                          WHERE excluded.retry_at >= qr_pauses.retry_at""", (tenant, account, reason, retry_at))

    def peer(self, tenant, account, thread):
        with closing(self.connection()) as db:
            row = db.execute("SELECT peer FROM thread_peers WHERE tenant=? AND account=? AND thread=?",
                             (tenant,account,thread)).fetchone()
            return row["peer"] if row else None

    def bind_peer(self, tenant, account, thread, peer):
        with self.transaction() as db:
            self.active(db, tenant, account)
            row = db.execute("SELECT peer FROM thread_peers WHERE tenant=? AND account=? AND thread=?",
                             (tenant,account,thread)).fetchone()
            if row and row["peer"] != peer:
                raise Conflict("Previously verified conversation identity changed")
            db.execute("INSERT OR IGNORE INTO thread_peers VALUES(?,?,?,?)", (tenant,account,thread,peer))

    def disconnect(self, tenant, account):
        with self.transaction() as db:
            self.active(db, tenant, account)
            db.execute("""UPDATE comment_outbox SET status=CASE status WHEN 'queued' THEN 'cancelled' ELSE 'unknown' END
                    WHERE tenant=? AND account=? AND status IN ('queued','sending','submitted')""",(tenant,account))
            db.execute("UPDATE account_generations SET generation=lower(hex(randomblob(16))) WHERE tenant=? AND account=?",(tenant,account))
            db.execute("DELETE FROM manual_dialog_phones WHERE tenant=? AND account=?",(tenant,account))
            db.execute("DELETE FROM verified_phones WHERE tenant=? AND account=?",(tenant,account))
            db.execute("UPDATE accounts SET enabled=0 WHERE tenant=? AND account=?", (tenant, account))
            db.execute("""UPDATE outbox SET status=CASE WHEN status='sending' THEN 'unknown' ELSE 'cancelled' END
                       WHERE tenant=? AND account=? AND status IN ('sending','queued')""", (tenant, account))

    def knows_thread(self, tenant, account, thread):
        with closing(self.connection()) as db:
            self.active(db, tenant, account)
            return db.execute("SELECT 1 FROM threads WHERE tenant=? AND account=? AND thread=?",
                              (tenant, account, identifier(thread))).fetchone() is not None

    def checkpoint(self, tenant, account, thread):
        with closing(self.connection()) as db:
            row = db.execute("SELECT message FROM checkpoints WHERE tenant=? AND account=? AND thread=?",
                             (tenant, account, identifier(thread))).fetchone()
            return row["message"] if row else None

    def page(self, tenant, account, thread, rows, *, previous, recent=False):
        """Append an ordered initial window or overlapping continuation and atomically advance its anchor."""
        identifier(thread)
        if not isinstance(rows, list) or not 1 <= len(rows) <= 20000:
            raise ValueError("Invalid page size")
        ids = [identifier(row["id"]) for row in rows]
        if len(set(ids)) != len(ids):
            raise ValueError("Duplicate ID within the same window")
        with self.transaction() as db:
            self.active(db, tenant, account)
            scope = (tenant, account, thread)
            current = db.execute("SELECT message FROM checkpoints WHERE tenant=? AND account=? AND thread=?",
                                 scope).fetchone()
            if (current["message"] if current else None) != previous:
                raise Conflict("The history cursor changed")
            if previous is not None and previous not in ids:
                raise Conflict("History gap: load older messages through the saved anchor")
            first_new = ids.index(previous) + 1 if previous is not None else 0
            initial_activity = recent and previous is None and db.execute(
                "SELECT 1 FROM inbox_activity WHERE tenant=? AND account=? AND thread=? AND changed=1", scope
            ).fetchone()
            oldest = db.execute("""SELECT message,position FROM messages WHERE tenant=? AND account=?
                                   AND thread=? ORDER BY position LIMIT 1""", scope).fetchone()
            oldest_index = ids.index(oldest["message"]) if oldest and oldest["message"] in ids else 0
            # A previous version skipped media between existing text messages. Insert it in
            # the gap without invalidating any saved read position or dispatch boundary.
            inside = {}
            if previous and any(r.get("kind") for r in rows[:first_new]):
                known = {}
                for start in range(0, first_new, 500):
                    window = ids[start:min(start + 500, first_new)]
                    marks = ",".join("?" for _ in window)
                    known.update(db.execute(f"""SELECT message,position FROM messages
                        WHERE tenant=? AND account=? AND thread=? AND message IN ({marks})""", (*scope, *window)))
                left=None
                for i in range(first_new):
                    if ids[i] not in known:
                        continue
                    if left is not None and i>left+1 and all(r.get("kind") for r in rows[left+1:i]):
                        step=(known[ids[i]]-known[ids[left]])/(i-left)
                        inside.update({ids[k]:known[ids[left]]+step*(k-left) for k in range(left+1,i)})
                    left=i
            last_position = None
            first_position = None
            incoming = []
            for index, row in enumerate(rows):
                key = (tenant, account, thread, identifier(row["id"]))
                facts = (identifier(row["sender"]), row["outgoing"], text_body(row["text"]))
                if type(facts[1]) is not bool:
                    raise ValueError("Missing direction")
                uid=row.get("sender_uid")
                if not facts[1] and isinstance(uid,str) and re.fullmatch(r"[0-9]{1,30}",uid):
                    db.execute("""INSERT INTO dm_peer_identity SELECT ?,?,generation,?,?,? FROM account_generations
                        WHERE tenant=? AND account=? ON CONFLICT(tenant,account,generation,thread) DO UPDATE
                        SET uid=CASE WHEN uid=excluded.uid AND peer=excluded.peer THEN uid ELSE '' END""",
                        (tenant,account,thread,facts[0],uid,tenant,account))
                existing = db.execute("""SELECT m.sender,m.outgoing,m.body,m.position,x.kind,x.content IS NOT NULL AS media_ready FROM messages m
                    LEFT JOIN message_media x USING(tenant,account,thread,message)
                    WHERE m.tenant=? AND m.account=? AND m.thread=? AND m.message=?""", key).fetchone()
                if existing is not None:
                    kind = row.get("kind")
                    playable = ("audio","video","image","share")
                    upgrade = existing["kind"] == "unsupported" and kind in playable
                    placeholder = existing["kind"] in playable and kind == "unsupported"
                    if (tuple(existing)[:2] != facts[:2] or index >= first_new
                            or (existing["body"] != facts[2] and not (upgrade or placeholder
                                or existing["kind"] == kind == "unsupported"))):
                        raise Conflict("Existing message has different facts")
                    if last_position is not None and existing["position"] <= last_position:
                        raise Conflict("Overlapping history changed order or has a gap")
                    # Older builds inferred audio from a placeholder's CSS marker.
                    # Keep a saved playable file, but correct an unverified label on reread.
                    unverified_audio = existing["kind"] == "audio" and not existing["media_ready"] and kind == "unsupported"
                    if upgrade or unverified_audio:
                        db.execute("UPDATE messages SET body=? WHERE tenant=? AND account=? AND thread=? AND message=?",
                                   (facts[2], *key))
                        db.execute("""UPDATE message_media SET kind=?,share_url=?
                            WHERE tenant=? AND account=? AND thread=? AND message=? AND kind=?""",
                                   (kind,row.get("share_url"),*key,existing["kind"]))
                    if row.get("quote"):
                        db.execute("INSERT OR IGNORE INTO message_quotes VALUES(?,?,?,?,?,?)",(*key,row["quote"][:6000],row.get("quoted_id")))
                    if row.get("kind"):
                        db.execute("INSERT OR IGNORE INTO message_media(tenant,account,thread,message,kind,share_url) VALUES(?,?,?,?,?,?)",
                                   (*key,row["kind"],row.get("share_url")))
                    if row.get("stamp"):
                        stamp = message_time(key[-1], row["stamp"])
                        if stamp:
                            db.execute("UPDATE messages SET sent_at=? WHERE tenant=? AND account=? AND thread=? AND message=? AND sent_at IS NOT ?", (stamp,*key,stamp))
                    last_position = existing["position"]
                    if first_position is None:
                        first_position = last_position
                    continue
                if key[-1] in inside:
                    position=inside[key[-1]]
                elif index < first_new:
                    if index >= oldest_index:
                        raise Conflict("Unverified insertion inside saved history")
                    position = oldest["position"] - oldest_index + index
                else:
                    position = 1 if last_position is None else last_position + 1
                db.execute("""INSERT INTO messages(tenant,account,thread,message,sender,outgoing,body,position,sent_at,recorded_at)
                           VALUES(?,?,?,?,?,?,?,?,?,?)""", (*key, *facts, position, message_time(key[-1], row.get("stamp")),time.time()))
                if row.get("quote"):
                    db.execute("INSERT INTO message_quotes VALUES(?,?,?,?,?,?)",(*key,row["quote"][:6000],row.get("quoted_id")))
                if row.get("kind") in ("audio","video","image","share","unsupported"):
                    db.execute("INSERT INTO message_media(tenant,account,thread,message,kind,share_url) VALUES(?,?,?,?,?,?)",
                               (*key,row["kind"],row.get("share_url")))
                last_position = position
                event_at=message_time(key[-1],row.get("stamp"))
                # A directory signature can also change when TikTok relabels a date.
                # An initial import must not reopen old chats for the whole team.
                recent_initial=initial_activity and index==len(rows)-1 and (event_at is None or event_at>=time.time()-1800)
                if not facts[1] and ((previous is not None and index >= first_new)
                                     or recent_initial):
                    incoming.append(position)
                if first_position is None:
                    first_position = position
            count = db.execute("""SELECT count(*) FROM messages WHERE tenant=? AND account=? AND thread=?
                               AND position BETWEEN ? AND ?""", (*scope, first_position, last_position)).fetchone()[0]
            if count != len(rows):
                raise Conflict("A saved message is missing from the overlapping window")
            db.execute("INSERT OR IGNORE INTO threads VALUES(?,?,?,'')", scope)
            db.executemany("INSERT INTO dialog_incoming VALUES(?,?,?,?)",
                           [(*scope, position) for position in incoming])
            db.execute("""INSERT INTO checkpoints VALUES(?,?,?,?) ON CONFLICT(tenant,account,thread)
                       DO UPDATE SET message=excluded.message""", (*scope, ids[-1]))
            if previous is not None and any(not r["outgoing"] for r in rows[first_new:]):
                work = db.execute("SELECT state,revision FROM dialog_work WHERE tenant=? AND account=? AND thread=?", scope).fetchone()
                if work and work["state"] in ("closed", "dismissed"):
                    self.work_change(db, scope, "waiting", "", work["revision"] + 1)
            self._reconcile(db, scope)

    def history(self, tenant, account, thread, after=None, limit=100, *, before=None, include_scope=False):
        if (type(limit) is not int or not 1 <= limit <= 500 or
                any(type(n) not in (int,float) or not -(2**63) <= n < 2**63 for n in (after,before) if n is not None)
                or (before is not None and after is not None)):
            raise ValueError("Invalid pagination")
        predicate, params, order = "", (), "ASC"
        if before is not None:
            predicate, params, order = " AND position<?", (before,), "DESC"
        elif after is not None:
            predicate, params = " AND position>?", (after,)
        with closing(self.connection()) as db:
            if include_scope:
                db.execute("BEGIN")
            self.active(db, tenant, account)
            rows = [dict(r) for r in db.execute("""SELECT position AS sequence,message,sender,outgoing,m.body,sent_at,
                    (SELECT o.operator FROM outbox o WHERE (o.tenant,o.account,o.thread,o.receipt)=
                      (m.tenant,m.account,m.thread,m.message) AND o.status='accepted') AS crm_operator,
                    q.body AS quote,q.quoted_id,a.kind AS media_kind,a.share_url,a.content IS NOT NULL AS media_ready,
                    EXISTS (SELECT 1 FROM dialog_incoming i WHERE (i.tenant,i.account,i.thread,i.position)=
                      (m.tenant,m.account,m.thread,m.position)) AS new_incoming
                    FROM messages m LEFT JOIN message_media a USING(tenant,account,thread,message) LEFT JOIN message_quotes q USING(tenant,account,thread,message) WHERE tenant=? AND account=? AND thread=?""" + predicate +
                    " ORDER BY position " + order + " LIMIT ?", (tenant, account, identifier(thread), *params, limit))]
            rows = rows if before is None else rows[::-1]
            if include_scope:
                gen = db.execute("SELECT generation FROM account_generations WHERE tenant=? AND account=?",
                                 (tenant,account)).fetchone()
                peer = db.execute("SELECT peer FROM thread_peers WHERE tenant=? AND account=? AND thread=?",
                                  (tenant,account,identifier(thread))).fetchone()
                return rows, {"thread":thread,"generation":gen["generation"],"peer":peer["peer"]} if gen and peer else None
            return rows

    def follow_up_proof(self, tenant, account, thread, actor):
        """Read only bounded metadata for the current assigned, verified inbound."""
        scope=(tenant,account,identifier(thread))
        with closing(self.connection()) as db:
            db.execute("BEGIN")
            self.active(db,tenant,account)
            row=db.execute("""SELECT p.peer,g.generation,w.operator,w.revision,c.message,
                m.body,m.outgoing,m.sender,m.sent_at,m.recorded_at,a.head_verified_at,
                EXISTS(SELECT 1 FROM message_media x WHERE
                  (x.tenant,x.account,x.thread,x.message)=(m.tenant,m.account,m.thread,m.message)) AS has_media
                FROM checkpoints c JOIN thread_peers p USING(tenant,account,thread)
                JOIN account_generations g USING(tenant,account)
                JOIN dialog_work w USING(tenant,account,thread)
                JOIN inbox_activity a USING(tenant,account,thread)
                JOIN messages m USING(tenant,account,thread,message)
                WHERE (c.tenant,c.account,c.thread)=(?,?,?) AND w.state='accepted' AND w.operator=?
                  AND a.pending_since IS NULL AND a.failures=0 AND NOT EXISTS(SELECT 1 FROM messages n
                    WHERE (n.tenant,n.account,n.thread)=(m.tenant,m.account,m.thread) AND n.position>m.position)
                  AND EXISTS(SELECT 1 FROM transport_events e WHERE (e.tenant,e.account,e.thread)=(c.tenant,c.account,c.thread)
                    AND e.kind='incoming' AND e.generation=g.generation AND e.reference=m.message)""",(*scope,actor)).fetchone()
            if not row or row['outgoing'] or row['sender']!=row['peer'] or row['has_media']:
                raise LookupError("Current incoming follow-up evidence unavailable")
            sent,seen,verified=(row[key] for key in ('sent_at','recorded_at','head_verified_at'))
            now=time.time()
            if (any(type(stamp) not in (int,float) or not math.isfinite(stamp) for stamp in (sent,seen,verified))
                    or not 0<sent<=seen<=verified<=now or now-verified>300):
                raise LookupError("Current incoming follow-up evidence unavailable")
            return {'thread':thread,'peer':row['peer'],'generation':row['generation'],
                    'operator':row['operator'],'revision':row['revision'],'incoming_id':row['message'],
                    'incoming_us':int(sent*1_000_000),'first_seen_us':int(seen*1_000_000),
                    'digest':hashlib.sha256(row['body'].encode()).hexdigest()}

    def mark_read(self, tenant, account, thread, actor, message):
        scope = tenant, account, identifier(thread)
        with self.transaction() as db:
            self.active(db, tenant, account)
            row = db.execute("""SELECT m.position FROM messages m JOIN dialog_incoming i
                USING(tenant,account,thread,position) WHERE m.tenant=? AND m.account=?
                AND m.thread=? AND m.message=?""", (*scope, identifier(message))).fetchone()
            if not row:
                raise LookupError("Unknown incoming message")
            db.execute("""INSERT INTO dialog_reads VALUES(?,?,?,?,?)
                ON CONFLICT(tenant,account,thread,operator) DO UPDATE SET
                position=max(dialog_reads.position,excluded.position)""", (*scope, actor, row["position"]))
            return {"through": row["position"]}

    def read_position(self, tenant, account, thread, actor):
        with closing(self.connection()) as db:
            row = db.execute("""SELECT position FROM dialog_reads
                WHERE tenant=? AND account=? AND thread=? AND operator=?""",
                (tenant, account, identifier(thread), actor)).fetchone()
            return row["position"] if row else 0

    def rendered_send_echo(self, job, previous):
        # The caller has clicked Send in this exact conversation and observed
        # the draft clear. Never correlate a pre-existing or ambiguous echo.
        with closing(self.connection()) as db:
            scope = job["tenant"], job["account"], job["thread"]
            matches = db.execute("""SELECT m.message FROM messages m JOIN messages p USING(tenant,account,thread)
                WHERE m.tenant=? AND m.account=? AND m.thread=? AND p.message=? AND m.position>p.position
                AND m.outgoing=1 AND m.body=? LIMIT 2""", (*scope, previous, job["body"])).fetchall()
            if len(matches) == 1:
                return SendReceipt(*scope, job["request"], matches[0]["message"])

    @staticmethod
    def work_change(db, scope, state, operator, revision):
        db.execute("""INSERT INTO dialog_work VALUES(?,?,?,?,?,?) ON CONFLICT(tenant,account,thread)
            DO UPDATE SET state=excluded.state,operator=excluded.operator,revision=excluded.revision""",
                   (*scope,state,operator,revision))
        db.execute("INSERT INTO dialog_work_events VALUES(?,?,?,?,?,?,?)",
                   (*scope,revision,state,operator,int(time.time())))

    def transition(self, tenant, account, thread, actor, action, revision, *, target=None):
        scope = tenant, account, identifier(thread)
        if type(revision) is not int or revision < 0 or action not in ("accept","start","close","dismiss","transfer"):
            raise ValueError("Invalid workflow action")
        with self.transaction() as db:
            self.active(db, tenant, account)
            if not db.execute("SELECT 1 FROM threads WHERE tenant=? AND account=? AND thread=?",scope).fetchone():
                raise LookupError("Unknown conversation")
            row = db.execute("SELECT state,operator,revision FROM dialog_work WHERE tenant=? AND account=? AND thread=?",scope).fetchone()
            state, owner, version = tuple(row) if row else ("waiting",None,0)
            if version != revision:
                raise Conflict("The conversation changed")
            if action == "transfer":
                if state!="accepted" or owner!=actor or not isinstance(target,str) or not re.fullmatch(r"[1-9][0-9]{0,18}",target) or target==actor:
                    raise Conflict("Invalid transfer")
                actor=target
                next_state="accepted"
            elif action == "close":
                if state != "accepted" or owner != actor:
                    raise Conflict("Only the assigned operator can close")
                next_state = "closed"
            elif action == "dismiss":
                if state != "waiting":
                    raise Conflict("The conversation is already handled")
                next_state = "dismissed"
            else:
                if (action == "start" and row and state not in ("closed", "dismissed")) or state == "accepted":
                    raise Conflict("The conversation state changed")
                next_state = "accepted"
            db.execute("""UPDATE outbox SET status='cancelled',failure_stage='assignment'
                WHERE tenant=? AND account=? AND thread=? AND agent_id IS NOT NULL
                AND status IN ('queued','sending') AND dispatch_started IS NULL""",scope)
            db.execute("""DELETE FROM reply_claims WHERE tenant=? AND account=? AND thread=? AND EXISTS (
                SELECT 1 FROM outbox o WHERE o.tenant=reply_claims.tenant AND o.account=reply_claims.account
                AND o.request=reply_claims.request AND o.status='cancelled')""",scope)
            self.work_change(db, scope, next_state, actor, revision + 1)
            return {"state":next_state,"operator":actor,"revision":revision+1}

    def work_state(self, tenant, account, thread):
        with closing(self.connection()) as db:
            row = db.execute("SELECT state,operator,revision FROM dialog_work WHERE tenant=? AND account=? AND thread=?",
                             (tenant,account,identifier(thread))).fetchone()
            if row:
                return dict(row)
            live = db.execute("SELECT 1 FROM dialog_incoming WHERE tenant=? AND account=? AND thread=? LIMIT 1",
                              (tenant,account,thread)).fetchone()
            return {"state":"waiting" if live else "idle","operator":None,"revision":0}

    def work_events(self, tenant, account, thread):
        scope = tenant, account, identifier(thread)
        with closing(self.connection()) as db:
            rows = db.execute("""SELECT revision,state,operator,occurred FROM dialog_work_events
                WHERE tenant=? AND account=? AND thread=? ORDER BY revision DESC LIMIT 61""", scope).fetchall()
        events = []
        previous = rows.pop() if len(rows) == 61 else None
        for row in reversed(rows):
            state = row['state']
            prior = previous['state'] if previous else None
            kind, actor = None, row['operator']
            target = None
            if state == 'accepted':
                if prior == 'accepted':
                    kind, actor, target = 'transfer', previous['operator'], actor
                else:
                    kind = 'reopen' if prior in ('closed', 'dismissed') else 'accept'
            elif state in ('closed', 'dismissed'):
                kind = 'close' if state == 'closed' else 'no_reply'
            elif state == 'waiting' and prior in ('closed', 'dismissed'):
                kind = 'reopen'
            if kind:
                events.append({'id':f'tiktok-work:{row["revision"]:020d}', 'kind':kind,
                    'at':row['occurred'], 'operator':actor, 'target':target})
            previous = row
        return events

    def queue(self, tenant, account, request, thread, body, *, allow_new=True, operator=None, ai=None, attachment=None):
        key = (tenant, account, str(UUID(request)))
        identifier(thread)
        digest=None
        if attachment is not None:
            from outgoing_media import decode,LABEL
            mime,digest,content=decode(attachment)
            if not operator or body!=LABEL[mime.split("/")[0]]:raise ValueError("Invalid media command")
        text_body(body)
        with self.transaction() as db:
            self.active(db, tenant, account)
            previous = db.execute("SELECT * FROM outbox WHERE tenant=? AND account=? AND request=?", key).fetchone()
            if previous:
                fingerprint = (previous["agent_id"], previous["generation"],previous["incoming_id"],previous["policy_revision"])
                if ((previous["thread"],previous["body"],previous["operator"]) != (thread,body,operator)
                        or (ai and fingerprint != (ai["agent_id"],ai["generation"],ai["incoming_message_id"],ai["policy_revision"]))
                        or previous["file_digest"]!=digest or (not ai and previous["agent_id"])):
                    raise Conflict("Command key already belongs to another message")
                return previous["status"]
            work = db.execute("""SELECT revision FROM dialog_work WHERE tenant=? AND account=?
                    AND thread=? AND state='accepted' AND operator=?""",(tenant,account,thread,operator)).fetchone() if operator else None
            if operator and not work:
                raise Conflict("Accept this conversation before replying")
            if not allow_new:
                raise TransportUnavailable("Sending is unavailable")
            if db.execute("""SELECT 1 FROM outbox WHERE tenant=? AND account=? AND thread=? AND body=?
                             AND file_digest IS ? AND status IN ('unknown','submitted') LIMIT 1""", (tenant, account, thread, body,digest)).fetchone():
                raise Conflict("An indistinguishable send still has an unknown outcome")
            if not db.execute("SELECT 1 FROM messages WHERE tenant=? AND account=? AND thread=? LIMIT 1",
                              (tenant,account,thread)).fetchone():
                raise LookupError("Unknown conversation")
            generation = db.execute("SELECT generation FROM account_generations WHERE tenant=? AND account=?",key[:2]).fetchone()[0]
            latest = db.execute("""SELECT message,outgoing FROM messages WHERE tenant=? AND account=? AND thread=?
                      ORDER BY position DESC LIMIT 1""",(tenant,account,thread)).fetchone()
            incoming = latest["message"] if not latest["outgoing"] else None
            if ai:
                work = db.execute("SELECT revision FROM dialog_work WHERE tenant=? AND account=? AND thread=?",
                                  (tenant,account,thread)).fetchone()
                if (operator or ai["generation"] != generation or not incoming or ai["incoming_message_id"] != incoming
                        or not self.ai_waiting(db,tenant,account,thread)
                        or not db.execute("""SELECT 1 FROM transport_events WHERE tenant=? AND account=? AND generation=?
                              AND thread=? AND kind='incoming' AND reference=?""",(tenant,account,generation,thread,incoming)).fetchone()):
                    raise Conflict("Source, conversation or incoming message changed")
            if incoming and (operator or ai):
                claim = db.execute("""SELECT o.agent_id,o.status FROM reply_claims c JOIN outbox o
                         USING(tenant,account,request) WHERE c.tenant=? AND c.account=? AND c.generation=?
                         AND c.thread=? AND c.incoming_id=?""",(tenant,account,generation,thread,incoming)).fetchone()
                if claim and (ai or claim["agent_id"]):
                    raise Conflict("An answer for this incoming message already exists")
                db.execute("INSERT OR IGNORE INTO reply_claims VALUES(?,?,?,?,?,?)",
                           (tenant,account,generation,thread,incoming,key[-1]))
            db.execute("""INSERT INTO outbox(tenant,account,request,thread,body,status,created,operator,work_revision,generation,incoming_id,agent_id,policy_revision)
                       VALUES(?,?,?,?,?,'queued',?,?,?,?,?,?,?)""", (*key, thread, body, time.time(),operator,work["revision"] if work else None,
                         generation,incoming,ai["agent_id"] if ai else None,ai["policy_revision"] if ai else None))
            if attachment is not None:
                if (not self.media_capacity() or db.execute("SELECT coalesce(sum(length(content)),0) FROM outgoing_files").fetchone()[0]+len(content)>64*1024*1024):
                    raise TransportUnavailable("Media queue is full")
                db.execute("INSERT INTO outgoing_files VALUES(?,?,?,?,?)",(*key,mime,content))
                db.execute("UPDATE outbox SET file_digest=? WHERE tenant=? AND account=? AND request=?",(digest,*key))
            return "queued"

    @staticmethod
    def ai_waiting(db, tenant, account, thread):
        row = db.execute("SELECT state FROM dialog_work WHERE tenant=? AND account=? AND thread=?",
                         (tenant,account,thread)).fetchone()
        return not row or row["state"] == "waiting"

    def can_dispatch_ai(self, job):
        scope = job["tenant"], job["account"], job["thread"]
        with self.transaction() as db:
            row = db.execute("""SELECT o.status FROM outbox o JOIN accounts a USING(tenant,account)
                JOIN account_generations g USING(tenant,account,generation) WHERE o.tenant=? AND o.account=?
                AND o.thread=? AND o.request=? AND a.enabled=1 AND o.agent_id IS NOT NULL
                AND coalesce(o.work_revision,0)=coalesce((SELECT w.revision FROM dialog_work w WHERE
                    w.tenant=o.tenant AND w.account=o.account AND w.thread=o.thread),0)
                AND o.incoming_id=(SELECT m.message FROM messages m WHERE m.tenant=o.tenant
                AND m.account=o.account AND m.thread=o.thread ORDER BY m.position DESC LIMIT 1)""",
                (*scope,job["request"])).fetchone()
            if not row or row["status"]!="sending" or not self.ai_waiting(db,*scope):
                return False
            return bool(db.execute("""UPDATE outbox SET dispatch_started=? WHERE tenant=? AND account=?
                    AND request=? AND dispatch_started IS NULL""",(time.time(),*scope[:2],job["request"])).rowcount)

    def unresolved_commands(self, tenant, account, thread, operator):
        with closing(self.connection()) as db:
            self.active(db, tenant, account)
            rows = db.execute("""SELECT request AS id, body AS text, status, failure_stage AS failureStage,
                        submission_observation AS observation, dispatch_position AS after,
                        CAST(created*1000 AS INTEGER) AS queuedAt
                    FROM outbox WHERE tenant=? AND account=? AND thread=? AND operator=?
                      AND status!='accepted' ORDER BY created DESC,request DESC LIMIT 50""",
                    (tenant, account, identifier(thread), operator)).fetchall()
            return [dict(row) for row in reversed(rows)]

    def command(self, tenant, account, request, *, operator=None):
        with closing(self.connection()) as db:
            row = db.execute("SELECT status,receipt,operator,failure_stage,submission_observation FROM outbox WHERE tenant=? AND account=? AND request=?",
                             (tenant, account, str(UUID(request)))).fetchone()
            if not row or (operator is not None and row["operator"] != operator):
                raise LookupError("Unknown command")
            return {"status":row["status"],"receipt":row["receipt"],
                    **({"observation":row["submission_observation"]} if row["submission_observation"] and row["status"] in {"submitted","unknown"} else {}),
                    **({"failure_stage":row["failure_stage"]} if row["failure_stage"] else {})}

    def has_queued_send(self, tenant, account):
        with closing(self.connection()) as db:
            return bool(db.execute("""SELECT 1 FROM outbox o WHERE o.tenant=? AND o.account=? AND o.status='queued'
                AND NOT EXISTS (SELECT 1 FROM outbox u WHERE (u.tenant,u.account,u.thread,u.body)=
                  (o.tenant,o.account,o.thread,o.body) AND u.file_digest IS o.file_digest AND u.status IN ('unknown','submitted')) LIMIT 1""", (tenant, account)).fetchone())

    def claim(self, exclude, now, *, scope=None):
        """Called by the process holding the gateway lock. No two slots share an account."""
        with self.transaction() as db:
            for row in db.execute("""SELECT o.* FROM outbox o JOIN accounts a USING(tenant,account)
                                   WHERE o.status='queued' AND a.enabled=1 AND NOT EXISTS (
                                     SELECT 1 FROM outbox u WHERE u.tenant=o.tenant AND u.account=o.account
                                     AND u.thread=o.thread AND u.body=o.body AND u.file_digest IS o.file_digest AND u.status IN ('unknown','submitted'))
                                   ORDER BY o.created,o.rowid"""):
                row_scope = (row["tenant"], row["account"])
                if row_scope in exclude or scope is not None and row_scope != scope:
                    continue
                db.execute("""UPDATE outbox SET status='sending', claimed_at=?, dispatch_position=(
                                  SELECT max(position) FROM messages WHERE tenant=? AND account=? AND thread=?)
                              WHERE tenant=? AND account=? AND request=?""",
                           (now,*row_scope, row["thread"], *row_scope, row["request"]))
                return {"kind":"send", **dict(row)}
            for row in db.execute("""SELECT c.* FROM comment_outbox c JOIN accounts a USING(tenant,account)
                    JOIN account_generations g USING(tenant,account,generation) WHERE c.status='queued' AND a.enabled=1
                    ORDER BY c.created,c.rowid"""):
                route=(row["tenant"],row["account"])
                if route in exclude or scope is not None and scope!=route:
                    continue
                db.execute("UPDATE comment_outbox SET status='sending' WHERE tenant=? AND account=? AND request=?",
                           (*route,row["request"]))
                return {"kind":"comment_reply",**dict(row)}
            for row in db.execute("SELECT * FROM accounts WHERE enabled=1 AND due<=? ORDER BY due,rowid", (now,)):
                row_scope = (row["tenant"], row["account"])
                if row_scope in exclude or scope is not None and row_scope != scope:
                    continue
                db.execute("UPDATE accounts SET due=? WHERE tenant=? AND account=?",
                           (now+row["interval_s"], row["tenant"], row["account"]))
                return {"kind":"sync", **dict(row)}
        return None

    def cancel_before_dispatch(self,job):
        stage=job.get("_stage")
        if stage not in {"session","owner","history","assignment","composer","access","target"}:
            stage=None
        with self.transaction() as db:
            db.execute("""UPDATE outbox SET status='cancelled',failure_stage=? WHERE tenant=? AND account=? AND request=?
                          AND status='sending'""",(stage,job["tenant"],job["account"],job["request"]))

            db.execute("""DELETE FROM reply_claims WHERE tenant=? AND account=? AND request=? AND EXISTS (
                      SELECT 1 FROM outbox o WHERE o.tenant=reply_claims.tenant AND o.account=reply_claims.account
                      AND o.request=reply_claims.request AND o.status='cancelled')""",
                      (job["tenant"],job["account"],job["request"]))

    def submitted(self, job):
        """One completed web submission; recipient delivery is unknown."""
        with self.transaction() as db:
            db.execute("""UPDATE outbox SET status='submitted',submitted_at=? WHERE tenant=? AND account=? AND request=?
                          AND thread=? AND status='sending'""",
                       (time.time(),job["tenant"],job["account"],job["request"],job["thread"]))

    def note_submission(self, job, observation):
        # Diagnostic only. Never change the outcome or make a submission retryable.
        if observation not in {"draft_retained", "bubble_without_receipt", "no_echo", "notice",
                               "privacy", "verification", "network", "send_failed", "page_unavailable"}:
            return
        with self.transaction() as db:
            db.execute("""UPDATE outbox SET submission_observation=? WHERE tenant=? AND account=?
                          AND request=? AND thread=? AND status='submitted'""",
                       (observation, job["tenant"], job["account"], job["request"], job["thread"]))

    def complete_send(self, job, receipt=None):
        with self.transaction() as db:
            key = (job["tenant"], job["account"], job["request"])
            target = db.execute("SELECT * FROM outbox WHERE tenant=? AND account=? AND request=?", key).fetchone()
            if target is None or target["status"] not in {"sending", "unknown", "submitted"}:
                return
            correlated = isinstance(receipt, SendReceipt) and (
                receipt.tenant, receipt.account, receipt.request, receipt.thread) == (*key, target["thread"])
            scope = (*key[:2], target["thread"])
            if correlated and isinstance(receipt.message, str) and 0 < len(receipt.message) <= 200:
                db.execute("""UPDATE outbox AS o SET candidate=?
                    WHERE tenant=? AND account=? AND request=? AND candidate IS NULL AND dispatch_position IS NOT NULL
                      AND EXISTS (SELECT 1 FROM accounts a WHERE a.tenant=o.tenant AND a.account=o.account AND a.enabled=1)
                      AND NOT EXISTS (SELECT 1 FROM outbox x WHERE x.tenant=o.tenant AND x.account=o.account
                          AND x.thread=o.thread AND (x.receipt=? OR x.candidate=?))
                      AND NOT EXISTS (SELECT 1 FROM messages m WHERE m.tenant=o.tenant AND m.account=o.account
                          AND m.thread=o.thread AND m.message=? AND
                          (m.outgoing!=1 OR m.body!=o.body OR m.position<=o.dispatch_position))""",
                    (receipt.message, *key, receipt.message, receipt.message, receipt.message))
            db.execute("UPDATE outbox SET status='unknown' WHERE tenant=? AND account=? AND request=? AND status='sending'", key)
            self._reconcile(db, scope)

    @staticmethod
    def _reconcile(db, scope):
        # A transport receipt and its rendered echo can arrive in either order, across restarts.
        db.execute("""UPDATE outbox AS o SET status='accepted',receipt=candidate,candidate=NULL
            WHERE tenant=? AND account=? AND thread=? AND status IN ('unknown','submitted') AND candidate IS NOT NULL
            AND EXISTS (SELECT 1 FROM accounts a WHERE a.tenant=o.tenant AND a.account=o.account AND a.enabled=1)
            AND EXISTS (SELECT 1 FROM messages m WHERE m.tenant=o.tenant AND m.account=o.account
                AND m.thread=o.thread AND m.message=o.candidate AND m.outgoing=1
                AND m.body=o.body AND m.position>o.dispatch_position)""", scope)

    def recover(self, scope=None):
        """Only on startup after acquiring the exclusive gateway process lock."""
        with self.transaction() as db:
            predicate = " AND tenant=? AND account=?" if scope is not None else ""
            db.execute("UPDATE outbox SET status='unknown' WHERE status='sending'" + predicate, scope or ())
            db.execute("UPDATE comment_outbox SET status='unknown' WHERE status IN ('sending','submitted')" + predicate, scope or ())
            db.execute("UPDATE accounts SET due=0 WHERE enabled=1" + predicate, scope or ())
