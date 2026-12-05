#!/usr/bin/env python3
"""Export one approved legacy TikTok tenant/account on its own host.

Use an owner-only encrypted output directory on the approved host. This does
not access the network, select a tenant by TikTok handle, or perform cutover.
Never use the whole-file backup tool on a shared Gateway database.
"""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
from uuid import UUID

spec = importlib.util.spec_from_file_location(
    "tiktok_archive_snapshot", Path(__file__).with_name("tiktok-archive-snapshot.py")
)
snapshot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(snapshot)

DATA = frozenset(table for group in snapshot.COMPONENTS.values() for table in group)
CONTROL = frozenset({"qr_pauses", "phone_scan_cursor", "transport_start"})

# Checked-in schema from the reviewed Gateway version. Never execute DDL from the source.
# In particular, its triggers, views, virtual tables, indexes, and sqlite_sequence
# contents are not copied. The new sequence high waters derive from copied rows only.
SCHEMA = """CREATE TABLE account_generations (
  tenant TEXT NOT NULL,account TEXT NOT NULL,generation TEXT NOT NULL,PRIMARY KEY(tenant,account)
);

CREATE TABLE accounts (
  tenant TEXT NOT NULL, account TEXT NOT NULL, enabled INTEGER NOT NULL,
  interval_s INTEGER NOT NULL, due REAL NOT NULL,
  PRIMARY KEY (tenant, account)
);

CREATE TABLE checkpoints (
  tenant TEXT NOT NULL, account TEXT NOT NULL, thread TEXT NOT NULL, message TEXT NOT NULL,
  PRIMARY KEY (tenant, account, thread),
  FOREIGN KEY (tenant, account, thread, message) REFERENCES messages (tenant,account,thread,message)
);

CREATE TABLE comment_outbox(tenant TEXT,account TEXT,generation TEXT,
        request TEXT,operator TEXT NOT NULL, video TEXT NOT NULL,comment TEXT NOT NULL,body TEXT NOT NULL,
        status TEXT NOT NULL,receipt TEXT,created REAL NOT NULL,PRIMARY KEY(tenant,account,request));

CREATE TABLE comment_reads(tenant TEXT,account TEXT,generation TEXT,
        actor TEXT,through_seq INTEGER NOT NULL,PRIMARY KEY(tenant,account,generation,actor));

CREATE TABLE comment_watermarks(tenant TEXT,account TEXT,generation TEXT,
        started REAL NOT NULL, PRIMARY KEY(tenant,account,generation));

CREATE TABLE contact_phone_evidence (
  tenant TEXT NOT NULL, account TEXT NOT NULL, thread TEXT NOT NULL, message TEXT NOT NULL, phone TEXT NOT NULL,
  PRIMARY KEY(tenant,account,thread,message,phone),
  FOREIGN KEY(tenant,account,thread,message) REFERENCES messages(tenant,account,thread,message)
);

CREATE TABLE dialog_incoming (
  tenant TEXT NOT NULL, account TEXT NOT NULL, thread TEXT NOT NULL, position INTEGER NOT NULL,
  PRIMARY KEY (tenant,account,thread,position),
  FOREIGN KEY (tenant,account,thread) REFERENCES threads(tenant,account,thread)
);

CREATE TABLE dialog_reads (
  tenant TEXT NOT NULL, account TEXT NOT NULL, thread TEXT NOT NULL, operator TEXT NOT NULL, position INTEGER NOT NULL,
  PRIMARY KEY (tenant,account,thread,operator),
  FOREIGN KEY (tenant,account,thread) REFERENCES threads(tenant,account,thread)
);

CREATE TABLE dialog_work (
  tenant TEXT NOT NULL, account TEXT NOT NULL, thread TEXT NOT NULL,
  state TEXT NOT NULL, operator TEXT NOT NULL, revision INTEGER NOT NULL,
  PRIMARY KEY(tenant,account,thread), FOREIGN KEY(tenant,account,thread) REFERENCES threads
);

CREATE TABLE dialog_work_events (
  tenant TEXT NOT NULL, account TEXT NOT NULL, thread TEXT NOT NULL, revision INTEGER NOT NULL,
  state TEXT NOT NULL, operator TEXT NOT NULL, occurred INTEGER NOT NULL,
  PRIMARY KEY(tenant,account,thread,revision), FOREIGN KEY(tenant,account,thread) REFERENCES threads
);

CREATE TABLE dm_peer_identity(tenant TEXT,account TEXT,generation TEXT,thread TEXT,
        peer TEXT NOT NULL,uid TEXT NOT NULL,PRIMARY KEY(tenant,account,generation,thread));

CREATE TABLE inbox_activity (
  tenant TEXT NOT NULL, account TEXT NOT NULL, thread TEXT NOT NULL,
  signature TEXT NOT NULL, pending_since REAL, retry_at REAL NOT NULL DEFAULT 0, head_rank INTEGER, changed INTEGER NOT NULL DEFAULT 0, failures INTEGER NOT NULL DEFAULT 0, list_at REAL,
  PRIMARY KEY(tenant,account,thread), FOREIGN KEY(tenant,account,thread) REFERENCES threads
);

CREATE TABLE manual_dialog_phones (
  tenant TEXT NOT NULL, account TEXT NOT NULL, thread TEXT NOT NULL, phone TEXT NOT NULL, operator TEXT NOT NULL,
  PRIMARY KEY(tenant,account,thread), FOREIGN KEY(tenant,account,thread) REFERENCES threads(tenant,account,thread)
);

CREATE TABLE message_media (
  tenant TEXT NOT NULL, account TEXT NOT NULL, thread TEXT NOT NULL, message TEXT NOT NULL,
  kind TEXT NOT NULL, mime TEXT, content BLOB, share_url TEXT, content_sha256 TEXT,
  PRIMARY KEY(tenant,account,thread,message),
  FOREIGN KEY(tenant,account,thread,message) REFERENCES messages(tenant,account,thread,message)
);

CREATE TABLE message_quotes (
  tenant TEXT NOT NULL,account TEXT NOT NULL,thread TEXT NOT NULL,message TEXT NOT NULL,body TEXT NOT NULL,quoted_id TEXT,
  PRIMARY KEY(tenant,account,thread,message),FOREIGN KEY(tenant,account,thread,message) REFERENCES messages(tenant,account,thread,message)
);

CREATE TABLE messages (
  sequence INTEGER PRIMARY KEY AUTOINCREMENT,
  tenant TEXT NOT NULL, account TEXT NOT NULL, thread TEXT NOT NULL, message TEXT NOT NULL,
  sender TEXT NOT NULL, outgoing INTEGER NOT NULL, body TEXT NOT NULL, position INTEGER, sent_at REAL, recorded_at REAL,
  UNIQUE (tenant, account, thread, message),
  FOREIGN KEY (tenant, account) REFERENCES accounts
);

CREATE TABLE outbox (
  tenant TEXT NOT NULL, account TEXT NOT NULL, request TEXT NOT NULL,
  thread TEXT NOT NULL, body TEXT NOT NULL, status TEXT NOT NULL, created REAL NOT NULL,
  receipt TEXT, dispatch_position INTEGER, work_revision INTEGER, operator TEXT, submission_observation TEXT, failure_stage TEXT, submitted_at REAL, claimed_at REAL, candidate TEXT, dispatch_started REAL, file_digest TEXT, agent_id TEXT, generation TEXT, incoming_id TEXT, policy_revision TEXT,
  PRIMARY KEY (tenant, account, request),
  FOREIGN KEY (tenant, account) REFERENCES accounts
);

CREATE TABLE outgoing_files(tenant TEXT,account TEXT,request TEXT,mime TEXT,
                content BLOB NOT NULL,PRIMARY KEY(tenant,account,request));

CREATE TABLE peer_avatars (
  tenant TEXT NOT NULL,account TEXT NOT NULL,thread TEXT NOT NULL,peer TEXT NOT NULL,
  checked_at INTEGER NOT NULL,image BLOB,PRIMARY KEY(tenant,account,thread),
  FOREIGN KEY(tenant,account,thread) REFERENCES thread_peers
);

CREATE TABLE reply_claims(tenant TEXT,account TEXT,generation TEXT,
                thread TEXT,incoming_id TEXT,request TEXT NOT NULL,PRIMARY KEY(tenant,account,generation,thread,incoming_id));

CREATE TABLE thread_peers (
  tenant TEXT NOT NULL, account TEXT NOT NULL, thread TEXT NOT NULL, peer TEXT NOT NULL,
  PRIMARY KEY (tenant,account,thread),
  FOREIGN KEY (tenant,account,thread) REFERENCES threads(tenant,account,thread)
);

CREATE TABLE threads (
  tenant TEXT NOT NULL, account TEXT NOT NULL, thread TEXT NOT NULL, title TEXT NOT NULL,
  PRIMARY KEY (tenant,account,thread), FOREIGN KEY (tenant,account) REFERENCES accounts
);

CREATE TABLE transport_events(seq INTEGER PRIMARY KEY AUTOINCREMENT,
                tenant TEXT NOT NULL,account TEXT NOT NULL,generation TEXT NOT NULL,thread TEXT NOT NULL,
                kind TEXT NOT NULL, reference TEXT NOT NULL, state TEXT,receipt TEXT);

CREATE TABLE verified_phones (
  tenant TEXT NOT NULL, account TEXT NOT NULL, thread TEXT NOT NULL, peer TEXT NOT NULL, phone TEXT NOT NULL,
  PRIMARY KEY(tenant,account,thread), FOREIGN KEY(tenant,account,thread) REFERENCES thread_peers(tenant,account,thread)
);

CREATE TABLE video_comments(
        seq INTEGER PRIMARY KEY, tenant TEXT NOT NULL,account TEXT NOT NULL,generation TEXT NOT NULL,
        video TEXT NOT NULL,comment TEXT NOT NULL,owner TEXT NOT NULL,author TEXT NOT NULL,author_id TEXT NOT NULL,
        title TEXT NOT NULL,body TEXT NOT NULL,posted INTEGER NOT NULL,fresh INTEGER NOT NULL,
        UNIQUE(tenant,account,generation,video,comment));
"""


def approved_scope(tenant, account):
    scope = tuple(str(UUID(value)) for value in (tenant, account))
    if scope != (tenant, account):
        raise ValueError("Use canonical, verified tenant and account UUIDs")
    return scope


def catalog(db):
    return {row[1]: row[2] for row in db.execute("PRAGMA main.table_list") if row[0] == "main"}


def columns(db, table):
    return {row[1]: (row[2], row[5], row[6])
            for row in db.execute(f'PRAGMA main.table_xinfo("{table}")')}


def check_scoped(db, scope):
    if catalog(db).keys() != DATA | {"sqlite_schema", "sqlite_sequence"}:
        raise ValueError("Unexpected objects in scoped archive")
    for table in sorted(DATA):
        if db.execute(
            f'SELECT 1 FROM "{table}" WHERE tenant IS NOT ? COLLATE BINARY '
            'OR account IS NOT ? COLLATE BINARY LIMIT 1', scope
        ).fetchone():
            raise ValueError("Snapshot contains out-of-scope rows")
    if db.execute("SELECT count(*) FROM accounts").fetchone() != (1,):
        raise ValueError("Snapshot must contain exactly one approved account")


def capture(source, output, tenant, account, retention_until, timeout=300):
    scope = approved_scope(tenant, account)
    snapshot.regular(source)
    expires = datetime.fromisoformat(retention_until.replace("Z", "+00:00"))
    if expires.utcoffset() is None or expires <= datetime.now(timezone.utc):
        raise ValueError("Supply a future retention deadline with time zone")
    started = datetime.now(timezone.utc).isoformat()
    deadline = time.monotonic() + timeout

    def expired():
        return time.monotonic() >= deadline

    with closing(sqlite3.connect(snapshot.sqlite_uri(source), uri=True, timeout=2)) as src:
        src.execute("PRAGMA trusted_schema=OFF")
        src.execute("PRAGMA query_only=ON")
        src.set_progress_handler(expired, 5000)
        # A single ordinary read transaction sees committed WAL through SQLite,
        # but never backs up/attaches or copies source bytes into the output.
        src.execute("BEGIN")
        entries = catalog(src)
        internal = {"sqlite_schema", "sqlite_sequence"}
        if (not DATA <= entries.keys() or entries.keys() - DATA - CONTROL - internal
                or any(entries.get(t) != "table" for t in DATA)):
            raise ValueError("Unexpected or missing Gateway table; review scoped export policy")
        if src.execute("SELECT count(*) FROM accounts WHERE tenant COLLATE BINARY=? "
                       "AND account COLLATE BINARY=?", scope).fetchone() != (1,):
            raise ValueError("Expected exactly one matching legacy account")
        output.mkdir(mode=0o700)
        destination = output / snapshot.DB_NAME
        os.close(os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        with closing(sqlite3.connect(destination)) as dst:
            dst.executescript(SCHEMA)
            dst.execute("BEGIN")
            for table in sorted(DATA):
                actual, expected = columns(src, table), columns(dst, table)
                if actual != expected:
                    raise ValueError("Unsupported Gateway columns in " + table)
                names = ",".join(f'"{name}"' for name in expected)
                bind = ",".join("?" for _ in expected)
                rows = src.execute(f'SELECT {names} FROM "{table}" '
                                   'WHERE tenant COLLATE BINARY=? AND account COLLATE BINARY=?', scope)
                group = 1 if table in snapshot.BLOBS else 50
                while data := rows.fetchmany(group):
                    if expired():
                        raise TimeoutError("Scoped SQLite export deadline exceeded")
                    dst.executemany(f'INSERT INTO "{table}" ({names}) VALUES ({bind})', data)
            check_scoped(dst, scope)
            if dst.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("Scoped data has a broken foreign key")
            dst.commit()
    snapshot.durable_file(destination)
    manifest = {
        "format": 1, "started_at": started, "completed_at": datetime.now(timezone.utc).isoformat(),
        "retain_until": expires.isoformat(), "file": snapshot.DB_NAME,
        "sha256": snapshot.digest_file(destination), "size_bytes": destination.stat().st_size,
        "inventory": snapshot.inspect(destination), "scope": {"tenant": tenant, "account": account},
        "excluded_control_tables": sorted(CONTROL),
    }
    tmp = output / ".manifest.pending"
    fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2, sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, output / snapshot.MANIFEST)
    snapshot.durable_dir(output)
    snapshot.durable_dir(output.parent)
    return manifest


def verify(output, tenant, account):
    scope = approved_scope(tenant, account)
    manifest = snapshot.verify(output)
    if manifest.get("scope") != {"tenant": tenant, "account": account}:
        raise ValueError("Snapshot is not labelled for the approved scope")
    with closing(sqlite3.connect(snapshot.sqlite_uri(output / snapshot.DB_NAME, immutable=True), uri=True)) as db:
        check_scoped(db, scope)
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for action in ("capture", "verify"):
        command = actions.add_parser(action)
        command.add_argument("--output", type=Path, required=True)
        command.add_argument("--tenant", required=True)
        command.add_argument("--account", required=True)
        if action == "capture":
            command.add_argument("--source", type=Path, required=True)
            command.add_argument("--retain-until", required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == "capture":
            capture(args.source, args.output, args.tenant, args.account, args.retain_until)
        verify(args.output, args.tenant, args.account)
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(f"Scoped SQLite snapshot failed ({type(exc).__name__}): {exc}", file=sys.stderr)
        return 1
    print("Verified scoped legacy SQLite snapshot.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
