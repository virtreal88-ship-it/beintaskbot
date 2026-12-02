"""Durable per-account TikTok history and outbound commands for a single gateway volume."""
import hashlib
import sqlite3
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
            if "position" not in {r["name"] for r in db.execute("PRAGMA table_info(messages)")}:
                db.execute("ALTER TABLE messages ADD COLUMN position INTEGER")
                db.execute("UPDATE messages SET position=sequence")
            if "changed" not in {r["name"] for r in db.execute("PRAGMA table_info(inbox_activity)")}:
                db.execute("ALTER TABLE inbox_activity ADD COLUMN changed INTEGER NOT NULL DEFAULT 0")
                db.execute("""INSERT OR IGNORE INTO threads(tenant,account,thread,title)
                              SELECT DISTINCT tenant,account,thread,'' FROM messages""")
            if "dispatch_position" not in {r["name"] for r in db.execute("PRAGMA table_info(outbox)")}:
                db.execute("ALTER TABLE outbox ADD COLUMN dispatch_position INTEGER")
            if "work_revision" not in {r["name"] for r in db.execute("PRAGMA table_info(outbox)")}:
                db.execute("ALTER TABLE outbox ADD COLUMN work_revision INTEGER")
                # Old acknowledgements had no request correlation or dispatch boundary.
                db.execute("UPDATE outbox SET status='unknown',receipt=NULL WHERE status='accepted'")
            if "operator" not in {r["name"] for r in db.execute("PRAGMA table_info(outbox)")}:
                db.execute("ALTER TABLE outbox ADD COLUMN operator TEXT")
            if "candidate" not in {r["name"] for r in db.execute("PRAGMA table_info(outbox)")}:
                db.execute("ALTER TABLE outbox ADD COLUMN candidate TEXT")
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
                if len(item)==3:
                    signature=hashlib.sha256(item[2].encode()).hexdigest()
                    observation=db.execute("""INSERT INTO inbox_activity(tenant,account,thread,signature,pending_since,changed)
                          VALUES(?,?,?,?,?,?) ON CONFLICT(tenant,account,thread) DO UPDATE SET
                          signature=excluded.signature, pending_since=coalesce(inbox_activity.pending_since,?),
                          retry_at=0,changed=1 WHERE inbox_activity.signature<>excluded.signature""",
                          (tenant,account,thread,signature,now if enqueue_new else None,int(track_new),now))
                    changed+=observation.rowcount
                    if front:
                        db.execute("""UPDATE inbox_activity SET head_rank=?, pending_since=CASE
                              WHEN head_rank IS NULL OR head_rank>? THEN coalesce(pending_since,?) ELSE pending_since END
                              WHERE tenant=? AND account=? AND thread=?""",(rank,rank,now,tenant,account,thread))
            return changed

    def pending_threads(self, tenant, account, limit=8):
        with closing(self.connection()) as db:
            return [row["thread"] for row in db.execute("""SELECT thread FROM inbox_activity
                    WHERE tenant=? AND account=? AND pending_since IS NOT NULL AND retry_at<=?
                    ORDER BY head_rank IS NULL,pending_since,rowid LIMIT ?""",(tenant,account,time.time(),limit))]

    def has_inbox_observations(self, tenant, account):
        with closing(self.connection()) as db:
            return bool(db.execute("SELECT 1 FROM inbox_activity WHERE tenant=? AND account=? LIMIT 1",
                                   (tenant,account)).fetchone())

    def resolve_activity(self, tenant, account, thread, success):
        with self.transaction() as db:
            if success:
                db.execute("UPDATE inbox_activity SET pending_since=NULL,retry_at=0 WHERE tenant=? AND account=? AND thread=?",
                           (tenant,account,thread))
            else:
                db.execute("""UPDATE inbox_activity SET pending_since=coalesce(pending_since,?),retry_at=?
                    WHERE tenant=? AND account=? AND thread=?""",(time.time(),time.time()+180,tenant,account,thread))

    def threads(self, tenant, account, after="", limit=100, *, reply_peer=None, operator=None):
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("Invalid pagination")
        if after != "":
            identifier(after)
        with closing(self.connection()) as db:
            self.active(db, tenant, account)
            rows = db.execute("""SELECT t.thread,t.title,p.peer,substr(m.body,1,160) AS preview,
                               w.state,w.operator,w.revision,n.unread,n.last_incoming,
                               (SELECT message FROM messages WHERE tenant=t.tenant AND account=t.account
                                AND thread=t.thread AND position=n.last_incoming) AS last_incoming_id
                        FROM threads t LEFT JOIN thread_peers p USING(tenant,account,thread)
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
                     **({"preview":row["preview"]} if row["preview"] else {}),
                     **({"state":row["state"] or "waiting","operator":row["operator"],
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
            last_position = None
            first_position = None
            incoming = []
            for index, row in enumerate(rows):
                key = (tenant, account, thread, identifier(row["id"]))
                facts = (identifier(row["sender"]), row["outgoing"], text_body(row["text"]))
                if type(facts[1]) is not bool:
                    raise ValueError("Missing direction")
                existing = db.execute("""SELECT sender,outgoing,body,position FROM messages
                                      WHERE tenant=? AND account=? AND thread=? AND message=?""", key).fetchone()
                if existing is not None:
                    if tuple(existing)[:3] != facts or index >= first_new:
                        raise Conflict("Existing message has different facts")
                    if last_position is not None and existing["position"] <= last_position:
                        raise Conflict("Overlapping history changed order or has a gap")
                    last_position = existing["position"]
                    if first_position is None:
                        first_position = last_position
                    continue
                if index < first_new:
                    if index >= oldest_index:
                        raise Conflict("Unverified insertion inside saved history")
                    position = oldest["position"] - oldest_index + index
                else:
                    position = 1 if last_position is None else last_position + 1
                db.execute("""INSERT INTO messages(tenant,account,thread,message,sender,outgoing,body,position)
                           VALUES(?,?,?,?,?,?,?,?)""", (*key, *facts, position))
                last_position = position
                if not facts[1] and ((previous is not None and index >= first_new)
                                     or (initial_activity and index == len(rows) - 1)):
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

    def history(self, tenant, account, thread, after=None, limit=100, *, before=None):
        if (type(limit) is not int or not 1 <= limit <= 500 or
                any(type(n) is not int or not -(2**63) <= n < 2**63 for n in (after,before) if n is not None)
                or (before is not None and after is not None)):
            raise ValueError("Invalid pagination")
        predicate, params, order = "", (), "ASC"
        if before is not None:
            predicate, params, order = " AND position<?", (before,), "DESC"
        elif after is not None:
            predicate, params = " AND position>?", (after,)
        with closing(self.connection()) as db:
            self.active(db, tenant, account)
            rows = [dict(r) for r in db.execute("""SELECT position AS sequence,message,sender,outgoing,body,
                    EXISTS (SELECT 1 FROM dialog_incoming i WHERE (i.tenant,i.account,i.thread,i.position)=
                      (m.tenant,m.account,m.thread,m.position)) AS new_incoming
                    FROM messages m WHERE tenant=? AND account=? AND thread=?""" + predicate +
                    " ORDER BY position " + order + " LIMIT ?", (tenant, account, identifier(thread), *params, limit))]
            return rows if before is None else rows[::-1]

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

    def transition(self, tenant, account, thread, actor, action, revision):
        scope = tenant, account, identifier(thread)
        if type(revision) is not int or revision < 0 or action not in ("accept","start","close","dismiss"):
            raise ValueError("Invalid workflow action")
        with self.transaction() as db:
            self.active(db, tenant, account)
            if not db.execute("SELECT 1 FROM threads WHERE tenant=? AND account=? AND thread=?",scope).fetchone():
                raise LookupError("Unknown conversation")
            row = db.execute("SELECT state,operator,revision FROM dialog_work WHERE tenant=? AND account=? AND thread=?",scope).fetchone()
            state, owner, version = tuple(row) if row else ("waiting",None,0)
            if version != revision:
                raise Conflict("The conversation changed")
            if action == "close":
                if state != "accepted" or owner != actor:
                    raise Conflict("Only the assigned operator can close")
                next_state = "closed"
            elif action == "dismiss":
                if state != "waiting":
                    raise Conflict("The conversation is already handled")
                next_state = "dismissed"
            else:
                if (action == "start" and state not in ("closed", "dismissed")) or state == "accepted":
                    raise Conflict("The conversation state changed")
                next_state = "accepted"
            self.work_change(db, scope, next_state, actor, revision + 1)
            return {"state":next_state,"operator":actor,"revision":revision+1}

    def work_state(self, tenant, account, thread):
        with closing(self.connection()) as db:
            row = db.execute("SELECT state,operator,revision FROM dialog_work WHERE tenant=? AND account=? AND thread=?",
                             (tenant,account,identifier(thread))).fetchone()
            return dict(row) if row else {"state":"waiting","operator":None,"revision":0}

    def queue(self, tenant, account, request, thread, body, *, allow_new=True, operator=None):
        key = (tenant, account, str(UUID(request)))
        identifier(thread)
        text_body(body)
        with self.transaction() as db:
            self.active(db, tenant, account)
            previous = db.execute("SELECT thread,body,status,operator FROM outbox WHERE tenant=? AND account=? AND request=?", key).fetchone()
            if previous:
                if (previous["thread"],previous["body"],previous["operator"]) != (thread,body,operator):
                    raise Conflict("Command key already belongs to another message")
                return previous["status"]
            work = db.execute("""SELECT revision FROM dialog_work WHERE tenant=? AND account=?
                    AND thread=? AND state='accepted' AND operator=?""",(tenant,account,thread,operator)).fetchone() if operator else None
            if operator and not work:
                raise Conflict("Accept this conversation before replying")
            if not allow_new:
                raise TransportUnavailable("Sending is unavailable")
            if db.execute("""SELECT 1 FROM outbox WHERE tenant=? AND account=? AND thread=? AND body=?
                             AND status='unknown' LIMIT 1""", (tenant, account, thread, body)).fetchone():
                raise Conflict("An indistinguishable send still has an unknown outcome")
            if not db.execute("SELECT 1 FROM messages WHERE tenant=? AND account=? AND thread=? LIMIT 1",
                              (tenant,account,thread)).fetchone():
                raise LookupError("Unknown conversation")
            db.execute("""INSERT INTO outbox(tenant,account,request,thread,body,status,created,operator,work_revision)
                       VALUES(?,?,?,?,?,'queued',?,?,?)""", (*key, thread, body, time.time(),operator,work["revision"] if work else None))
            return "queued"

    def command(self, tenant, account, request, *, operator=None):
        with closing(self.connection()) as db:
            row = db.execute("SELECT status,receipt,operator FROM outbox WHERE tenant=? AND account=? AND request=?",
                             (tenant, account, str(UUID(request)))).fetchone()
            if not row or (operator is not None and row["operator"] != operator):
                raise LookupError("Unknown command")
            return {"status":row["status"],"receipt":row["receipt"]}

    def has_queued_send(self, tenant, account):
        with closing(self.connection()) as db:
            return bool(db.execute("""SELECT 1 FROM outbox o WHERE o.tenant=? AND o.account=? AND o.status='queued'
                AND NOT EXISTS (SELECT 1 FROM outbox u WHERE (u.tenant,u.account,u.thread,u.body)=
                  (o.tenant,o.account,o.thread,o.body) AND u.status='unknown') LIMIT 1""", (tenant, account)).fetchone())

    def claim(self, exclude, now, *, scope=None):
        """Called by the process holding the gateway lock. No two slots share an account."""
        with self.transaction() as db:
            for row in db.execute("""SELECT o.* FROM outbox o JOIN accounts a USING(tenant,account)
                                   WHERE o.status='queued' AND a.enabled=1 AND NOT EXISTS (
                                     SELECT 1 FROM outbox u WHERE u.tenant=o.tenant AND u.account=o.account
                                     AND u.thread=o.thread AND u.body=o.body AND u.status='unknown')
                                   ORDER BY o.created,o.rowid"""):
                row_scope = (row["tenant"], row["account"])
                if row_scope in exclude or scope is not None and row_scope != scope:
                    continue
                db.execute("""UPDATE outbox SET status='sending', dispatch_position=(
                                  SELECT max(position) FROM messages WHERE tenant=? AND account=? AND thread=?)
                              WHERE tenant=? AND account=? AND request=?""",
                           (*row_scope, row["thread"], *row_scope, row["request"]))
                return {"kind":"send", **dict(row)}
            for row in db.execute("SELECT * FROM accounts WHERE enabled=1 AND due<=? ORDER BY due,rowid", (now,)):
                row_scope = (row["tenant"], row["account"])
                if row_scope in exclude or scope is not None and row_scope != scope:
                    continue
                db.execute("UPDATE accounts SET due=? WHERE tenant=? AND account=?",
                           (now+row["interval_s"], row["tenant"], row["account"]))
                return {"kind":"sync", **dict(row)}
        return None

    def cancel_before_dispatch(self,job):
        with self.transaction() as db:
            db.execute("""UPDATE outbox SET status='cancelled' WHERE tenant=? AND account=? AND request=?
                          AND status='sending'""",(job["tenant"],job["account"],job["request"]))

    def submitted(self, job):
        """One completed web submission; recipient delivery is unknown."""
        with self.transaction() as db:
            db.execute("""UPDATE outbox SET status='submitted' WHERE tenant=? AND account=? AND request=?
                          AND thread=? AND status='sending'""",
                       (job["tenant"],job["account"],job["request"],job["thread"]))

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
            db.execute("UPDATE accounts SET due=0 WHERE enabled=1" + predicate, scope or ())
