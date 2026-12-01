"""Owner-entered TikTok records. Nothing in this module opens a browser or enqueues a send."""
import hashlib
import json
import re
from contextlib import closing
from datetime import datetime, timezone
from uuid import UUID

from journal import Conflict, identifier, text_body


SCHEMA = """
CREATE TABLE IF NOT EXISTS manual_account (
  tenant TEXT NOT NULL, account TEXT NOT NULL, handle TEXT NOT NULL, actor TEXT NOT NULL,
  PRIMARY KEY (tenant, account), FOREIGN KEY (tenant,account) REFERENCES accounts
);
CREATE TABLE IF NOT EXISTS manual_entries (
  tenant TEXT NOT NULL, account TEXT NOT NULL, thread TEXT NOT NULL, id TEXT NOT NULL,
  kind TEXT NOT NULL, sender TEXT NOT NULL, body TEXT NOT NULL, at TEXT NOT NULL,
  actor TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1,
  PRIMARY KEY (tenant,account,thread,id), FOREIGN KEY (tenant,account,thread) REFERENCES threads
);
CREATE INDEX IF NOT EXISTS manual_thread_time ON manual_entries(tenant,account,thread,at,id);
"""


def handle(value):
    if not isinstance(value, str) or not re.fullmatch(r"@?[a-zA-Z0-9._]{1,24}", value.strip()):
        raise ValueError("Invalid TikTok handle")
    return value.strip().lstrip("@").lower()


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


class ManualInbox:
    def __init__(self, journal, scope, expected_handle):
        self.journal = journal
        self.scope = scope
        self.expected = handle(expected_handle) if expected_handle else None
        with closing(journal.connection()) as db:
            db.executescript(SCHEMA)

    def account(self, db):
        self.journal.active(db, *self.scope)
        row = db.execute("SELECT handle FROM manual_account WHERE tenant=? AND account=?", self.scope).fetchone()
        return row[0] if row else None

    def read(self, query):
        with closing(self.journal.connection()) as db:
            owner = self.account(db)
            if set(query) <= {"manual", "after"}:
                dialogs = self.journal.threads(*self.scope, query.get("after", ""), 100) if owner else []
                return {"handle": owner, "expected": self.expected, "dialogs": dialogs}
            if not owner or set(query) - {"manual","thread","before","provider_before"}:
                raise ValueError()
            thread = identifier(query["thread"])
            scope = (*self.scope, thread)
            self.require_thread(db, scope)
            sql = """SELECT id,kind,sender,body,at,version FROM manual_entries
                     WHERE tenant=? AND account=? AND thread=?"""
            params = scope
            if "before" in query:
                cursor = db.execute("SELECT at,rowid FROM manual_entries WHERE tenant=? AND account=? AND thread=? AND id=?",
                                    (*scope, identifier(query["before"]))).fetchone()
                if not cursor:
                    raise ValueError("Invalid cursor")
                sql += " AND (at,rowid)<(?,?)"
                params = (*params, *cursor)
            entries = [dict(row) for row in db.execute(sql + " ORDER BY at DESC,rowid DESC LIMIT 51", params)]
            before = int(query.get("provider_before", 2**63-1))
            cached = self.journal.history(*scope, before=before, limit=51)
            return {"entries": entries[:50][::-1], "more": len(entries)>50, "cached": cached[-50:],
                    "more_cached": len(cached)>50}

    @staticmethod
    def require_thread(db, scope):
        if not db.execute("SELECT 1 FROM threads WHERE tenant=? AND account=? AND thread=?", scope).fetchone():
            raise LookupError("Unknown conversation")

    def write(self, data, actor):
        if not isinstance(actor,str) or not re.fullmatch("[0-9]{1,20}", actor):
            raise ValueError("Owner identity required")
        action = data.get("action")
        with self.journal.transaction() as db:
            owner = self.account(db)
            if action == "link" and set(data) == {"action","handle"}:
                selected = handle(data["handle"])
                if any(value and value != selected for value in (owner,self.expected)):
                    raise Conflict("Different account")
                db.execute("INSERT OR IGNORE INTO manual_account VALUES(?,?,?,?)", (*self.scope,selected,actor))
                return {"handle": selected}
            if not owner:
                raise LookupError("Account has not been linked by its owner")
            if action in {"peer","import"}:
                if set(data) != ({"action","peer","rows"} if action=="import" else {"action","peer"}):
                    raise ValueError()
                peer = handle(data["peer"])
                if peer == owner:
                    raise ValueError()
                thread = "manual:@" + peer
                scope = (*self.scope,thread)
                db.execute("INSERT OR IGNORE INTO threads VALUES(?,?,?,?)", (*scope,"@"+peer))
                count = 0
                if action == "import":
                    rows = data["rows"]
                    if not isinstance(rows,list) or not 1 <= len(rows) <= 100:
                        raise ValueError()
                    for row in rows:
                        sender = handle(row["sender"])
                        body = text_body(row["body"])
                        occurrence = row["occurrence"]
                        if sender not in (peer,owner) or type(occurrence) is not int or not 1 <= occurrence <= 1000000:
                            raise ValueError()
                        date = datetime.strptime(row["date"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
                        at = date.isoformat(timespec="microseconds")
                        key = hashlib.sha256(json.dumps([at,sender,body,occurrence],ensure_ascii=False).encode()).hexdigest()
                        count += db.execute("""INSERT OR IGNORE INTO manual_entries
                            (tenant,account,thread,id,kind,sender,body,at,actor) VALUES(?,?,?,?,'imported',?,?,?,?)""",
                            (*scope,key,sender,body,at,actor)).rowcount
                return {"thread":thread,"added":count}
            scope = (*self.scope,identifier(data["thread"]))
            self.require_thread(db,scope)
            key = str(UUID(data["id"]))
            row = db.execute("""SELECT kind,body,version FROM manual_entries
                                WHERE tenant=? AND account=? AND thread=? AND id=?""", (*scope,key)).fetchone()
            version = data.get("version")
            if type(version) is not int or version < 0:
                raise ValueError()
            if action in {"draft","incoming"} and set(data)=={"action","id","version","thread","body"}:
                body = text_body(data["body"])
                if row is not None and row["kind"]==action and row["body"]==body:
                    return {"id":key,"version":row["version"]}
                if row is None and version == 0:
                    sender = owner if action=="draft" else ""
                    db.execute("""INSERT INTO manual_entries (tenant,account,thread,id,kind,sender,body,at,actor)
                                  VALUES(?,?,?,?,?,?,?,?,?)""",(*scope,key,action,sender,body,timestamp(),actor))
                elif action=="draft" and row and row["kind"]=="draft" and row["version"]==version:
                    db.execute("""UPDATE manual_entries SET body=?,version=version+1,actor=?
                                  WHERE tenant=? AND account=? AND thread=? AND id=?""",(body,actor,*scope,key))
                else:
                    raise Conflict("Entry changed")
                return {"id":key,"version":version+1}
            if action in {"sent","not_sent"} and set(data)=={"action","id","version","thread"}:
                if row and row["kind"]==action and row["version"]==version+1:
                    return {"id":key,"version":row["version"]}
                if not row or row["kind"]!="draft" or row["version"]!=version:
                    raise Conflict("Draft changed")
                db.execute("""UPDATE manual_entries SET kind=?,version=version+1,at=?,actor=?
                              WHERE tenant=? AND account=? AND thread=? AND id=?""",(action,timestamp(),actor,*scope,key))
                return {"id":key,"version":version+1}
            raise ValueError("Unknown action")
