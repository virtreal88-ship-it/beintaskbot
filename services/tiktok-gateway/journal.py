"""Durable per-account TikTok history and outbound commands for a single gateway volume."""
import sqlite3
import time
from contextlib import closing, contextmanager
from uuid import UUID


class Conflict(ValueError):
    pass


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
"""


class Journal:
    def __init__(self, path):
        self.path = path
        with closing(self.connection()) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)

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

    def disconnect(self, tenant, account):
        with self.transaction() as db:
            self.active(db, tenant, account)
            db.execute("UPDATE accounts SET enabled=0 WHERE tenant=? AND account=?", (tenant, account))
            db.execute("""UPDATE outbox SET status=CASE WHEN status='sending' THEN 'unknown' ELSE 'cancelled' END
                       WHERE tenant=? AND account=? AND status IN ('sending','queued')""", (tenant, account))

    def checkpoint(self, tenant, account, thread):
        with closing(self.connection()) as db:
            row = db.execute("SELECT message FROM checkpoints WHERE tenant=? AND account=? AND thread=?",
                             (tenant, account, identifier(thread))).fetchone()
            return row["message"] if row else None

    def page(self, tenant, account, thread, rows, *, previous):
        """Append an ordered initial window or overlapping continuation and atomically advance its anchor."""
        identifier(thread)
        if not isinstance(rows, list) or not 1 <= len(rows) <= 500:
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
            for index, row in enumerate(rows):
                key = (tenant, account, thread, identifier(row["id"]))
                facts = (identifier(row["sender"]), row["outgoing"], text_body(row["text"]))
                if type(facts[1]) is not bool:
                    raise ValueError("Missing direction")
                existing = db.execute("""SELECT sender,outgoing,body FROM messages
                                      WHERE tenant=? AND account=? AND thread=? AND message=?""", key).fetchone()
                if existing is not None:
                    if tuple(existing) != facts or index >= first_new:
                        raise Conflict("Existing message has different facts")
                    continue
                if index < first_new:
                    continue
                db.execute("""INSERT INTO messages(tenant,account,thread,message,sender,outgoing,body)
                           VALUES(?,?,?,?,?,?,?)""", (*key, *facts))
            db.execute("""INSERT INTO checkpoints VALUES(?,?,?,?) ON CONFLICT(tenant,account,thread)
                       DO UPDATE SET message=excluded.message""", (*scope, ids[-1]))

    def history(self, tenant, account, thread, after=0, limit=100):
        if type(limit) is not int or not 1 <= limit <= 500 or type(after) is not int or after < 0:
            raise ValueError("Invalid pagination")
        with closing(self.connection()) as db:
            return [dict(r) for r in db.execute("""SELECT sequence,message,sender,outgoing,body FROM messages
                       WHERE tenant=? AND account=? AND thread=? AND sequence>? ORDER BY sequence LIMIT ?""",
                       (tenant, account, identifier(thread), after, limit))]

    def queue(self, tenant, account, request, thread, body):
        key = (tenant, account, str(UUID(request)))
        identifier(thread)
        text_body(body)
        with self.transaction() as db:
            self.active(db, tenant, account)
            previous = db.execute("SELECT thread,body,status FROM outbox WHERE tenant=? AND account=? AND request=?", key).fetchone()
            if previous:
                if (previous["thread"],previous["body"]) != (thread,body):
                    raise Conflict("Command key already belongs to another message")
                return previous["status"]
            if not db.execute("SELECT 1 FROM messages WHERE tenant=? AND account=? AND thread=? LIMIT 1",
                              (tenant,account,thread)).fetchone():
                raise LookupError("Unknown conversation")
            db.execute("""INSERT INTO outbox(tenant,account,request,thread,body,status,created)
                       VALUES(?,?,?,?,?,'queued',?)""", (*key, thread, body, time.time()))
            return "queued"

    def command(self, tenant, account, request):
        with closing(self.connection()) as db:
            row = db.execute("SELECT status,receipt FROM outbox WHERE tenant=? AND account=? AND request=?",
                             (tenant, account, str(UUID(request)))).fetchone()
            if not row:
                raise LookupError("Unknown command")
            return dict(row)

    def claim(self, exclude, now):
        """Called by the process holding the gateway lock. No two slots share an account."""
        with self.transaction() as db:
            for row in db.execute("""SELECT o.* FROM outbox o JOIN accounts a USING(tenant,account)
                                   WHERE o.status='queued' AND a.enabled=1 ORDER BY o.created,o.rowid"""):
                if (row["tenant"],row["account"]) in exclude:
                    continue
                db.execute("UPDATE outbox SET status='sending' WHERE tenant=? AND account=? AND request=?",
                           (row["tenant"], row["account"], row["request"]))
                return {"kind":"send", **dict(row)}
            for row in db.execute("SELECT * FROM accounts WHERE enabled=1 AND due<=? ORDER BY due,rowid", (now,)):
                if (row["tenant"],row["account"]) in exclude:
                    continue
                db.execute("UPDATE accounts SET due=? WHERE tenant=? AND account=?",
                           (now+row["interval_s"], row["tenant"], row["account"]))
                return {"kind":"sync", **dict(row)}
        return None

    def complete_send(self, job, receipt=None):
        if receipt is not None:
            identifier(receipt)
        with self.transaction() as db:
            db.execute("""UPDATE outbox SET status=?,receipt=? WHERE tenant=? AND account=? AND request=?
                       AND status='sending'""", ("accepted" if receipt else "unknown",receipt,
                       job["tenant"],job["account"],job["request"]))

    def recover(self):
        """Only on startup after acquiring the exclusive gateway process lock."""
        with self.transaction() as db:
            db.execute("UPDATE outbox SET status='unknown' WHERE status='sending'")
            db.execute("UPDATE accounts SET due=0 WHERE enabled=1")
