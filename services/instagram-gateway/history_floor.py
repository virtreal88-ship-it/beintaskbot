"""Scoped Instagram Direct fresh start. Does not change the provider account."""
import argparse
import json
import sqlite3
import time
from contextlib import closing


def provision(db):
    db.execute("""CREATE TABLE IF NOT EXISTS direct_history_floor (
        tenant TEXT NOT NULL, source TEXT NOT NULL, account TEXT NOT NULL,
        cutoff INTEGER NOT NULL CHECK(cutoff > 0), PRIMARY KEY(tenant,source,account))""")


def cutoff(db):
    row = db.execute("""SELECT f.cutoff FROM direct_history_floor f JOIN account a
        ON (a.tenant,a.source,a.pk)=(f.tenant,f.source,f.account) WHERE a.singleton=1""").fetchone()
    return row[0] if row else 0


def reset(db, identity, boundary, *, apply=False):
    if type(boundary) is not int or not 0 < boundary <= time.time_ns() // 1000:
        raise ValueError("invalid_boundary")
    db.execute("BEGIN IMMEDIATE" if apply else "BEGIN")
    try:
        account = db.execute("SELECT tenant,source,pk,state FROM account WHERE singleton=1").fetchone()
        if not account or tuple(account) != (*identity, "connected") or not all(identity):
            raise ValueError("account_mismatch")
        existing = cutoff(db)
        if existing and existing != boundary:
            raise ValueError("boundary_already_set")
        counts = dict(db.execute("""SELECT 'messages',count(*) FROM messages WHERE ts<?
            UNION ALL SELECT 'dialogs',count(*) FROM threads t WHERE NOT EXISTS
            (SELECT 1 FROM messages m WHERE m.thread=t.id AND m.ts>=?)""", (boundary,boundary)))
        if not apply:
            return counts
        db.execute("INSERT OR IGNORE INTO direct_history_floor VALUES(?,?,?,?)", (*identity,boundary))
        for table in ("direct_attachments","direct_reply_to","retained_voice"):
            db.execute(f"""DELETE FROM {table} WHERE (thread,message) IN
                       (SELECT thread,id FROM messages WHERE ts<?)""", (boundary,))
        db.execute("""DELETE FROM direct_message_events WHERE (peer,mid) IN
            (SELECT t.peer,m.id FROM messages m JOIN threads t ON t.id=m.thread WHERE m.ts<?)
            AND (peer,mid) NOT IN (SELECT t.peer,m.id FROM messages m JOIN threads t ON t.id=m.thread
                                  WHERE t.peer IS NOT NULL AND m.ts>=?)""", (boundary,boundary))
        db.execute("DELETE FROM direct_pending_messages WHERE stamp*1000<?",(boundary,))
        db.execute("DELETE FROM reads WHERE ts<?",(boundary,))
        db.execute("DELETE FROM messages WHERE ts<?",(boundary,))
        for table in ("direct_history_pages","gaps"):
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():
                continue
            db.execute(f"DELETE FROM {table} WHERE NOT EXISTS (SELECT 1 FROM messages m WHERE m.thread={table}.thread)")
        db.execute("DELETE FROM threads WHERE NOT EXISTS (SELECT 1 FROM messages m WHERE m.thread=threads.id)")
        # Preserve send receipts, arrival row IDs, participants, account and comments.
        db.commit()
        return counts
    finally:
        if db.in_transaction:
            db.rollback()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("db","tenant","source","account"):
        parser.add_argument("--"+name, required=True)
    parser.add_argument("--before-us", type=int, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    with closing(sqlite3.connect(args.db, timeout=3)) as db:
        db.execute("PRAGMA secure_delete=ON")
        print(json.dumps(reset(db,(args.tenant,args.source,args.account),args.before_us,apply=args.apply)))


if __name__ == "__main__":
    main()
