#!/usr/bin/env python3
"""Offline SQLite snapshot and integrity inventory; output is private CRM data.

Use a local protected encrypted volume. This does not connect to a service,
extract browser credentials, import into CRM, or authorize a cutover.
"""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import sys
import time

DB_NAME = "legacy-tiktok.sqlite"
MANIFEST = "manifest.json"
COMPONENTS = {
    "source_identity": ("accounts", "account_generations", "threads", "thread_peers", "checkpoints"),
    "messages": ("messages", "message_quotes", "message_media", "peer_avatars"),
    "work_and_unread": ("inbox_activity", "dialog_work", "dialog_work_events", "dialog_incoming", "dialog_reads"),
    "phones": ("manual_dialog_phones", "verified_phones", "contact_phone_evidence"),
    "comments": ("video_comments", "comment_reads", "comment_outbox", "dm_peer_identity", "comment_watermarks"),
    "outgoing": ("outbox", "outgoing_files", "reply_claims", "transport_events"),
}
BLOBS = {"message_media":"content", "peer_avatars":"image", "outgoing_files":"content"}


def sqlite_uri(path, immutable=False):
    return path.resolve().as_uri() + "?mode=ro" + ("&immutable=1" if immutable else "")


def regular(path):
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError("Expected a regular file, not a link or device")


def digest_file(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def inspect(path):
    with closing(sqlite3.connect(sqlite_uri(path, immutable=True), uri=True)) as db:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("SQLite integrity check failed")
        tables = {name: db.execute('SELECT count(*) FROM "'+name.replace('"','""')+'"').fetchone()[0]
                  for (name,) in db.execute("SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite\\_%' ESCAPE '\\' ORDER BY name")}
        missing = sorted(set(table for group in COMPONENTS.values() for table in group)-tables.keys())
        if missing:
            raise ValueError("Required Gateway tables missing: " + ", ".join(missing))
        binary = {}
        for table,col in BLOBS.items():
            rows,total,bad = db.execute(f"""SELECT count({col}),coalesce(sum(length({col})),0),
                coalesce(sum(CASE WHEN {col} IS NOT NULL AND (typeof({col})!='blob' OR length({col})=0)
                                  THEN 1 ELSE 0 END),0) FROM {table}""").fetchone()
            if bad:
                raise ValueError("Invalid stored binary payload in " + table)
            binary[table] = {"rows":rows, "bytes":total}
        schema = db.execute("SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name").fetchall()
        return {"tables":tables, "binary":binary,
                "schema_sha256":hashlib.sha256(json.dumps(schema,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()}


def durable_file(path):
    with path.open("rb") as file:
        os.fsync(file.fileno())


def durable_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def capture(source, output, retention_until, timeout=300):
    regular(source)
    expires = datetime.fromisoformat(retention_until.replace("Z","+00:00"))
    if expires.utcoffset() is None or expires <= datetime.now(timezone.utc):
        raise ValueError("Supply a future retention deadline with a time zone")
    output.mkdir(mode=0o700)  # refuse replacement; missing manifest means incomplete
    destination = output / DB_NAME
    fd = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    started = datetime.now(timezone.utc).isoformat()
    deadline = time.monotonic()+timeout
    def progress(status, remaining, total):
        if time.monotonic() > deadline:
            raise TimeoutError("SQLite consistent snapshot did not finish before the deadline")

    # sqlite3_backup reads a consistent committed database image including WAL;
    # don't use immutable=1 for source or copy the main file with cp.
    with closing(sqlite3.connect(sqlite_uri(source), uri=True, timeout=2)) as src:
        src.execute("PRAGMA query_only=ON")
        with closing(sqlite3.connect(destination)) as dst:
            src.backup(dst, pages=256, progress=progress, sleep=0.05)
            if dst.execute("PRAGMA journal_mode=DELETE").fetchone() != ("delete",):
                raise ValueError("Snapshot could not be finalized without sidecars")
    durable_file(destination)
    manifest = {
        "format":1, "started_at":started,"completed_at":datetime.now(timezone.utc).isoformat(),
        "retain_until":expires.isoformat(),"file":DB_NAME,"size_bytes":destination.stat().st_size,
        "sha256":digest_file(destination),"inventory":inspect(destination),
    }
    tmp = output / ".manifest.pending"
    fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd,"w",encoding="utf-8") as file:
        json.dump(manifest,file,indent=2,sort_keys=True)
        file.write("\n")
        file.flush()
        os.fsync(file.fileno())
    os.replace(tmp, output / MANIFEST)
    durable_dir(output)
    durable_dir(output.parent)
    return manifest


def verify(output):
    manifest_path = output / MANIFEST
    destination = output / DB_NAME
    regular(manifest_path)
    regular(destination)
    if (not stat.S_ISDIR(output.lstat().st_mode) or any(path.stat().st_mode & 0o077 for path in (output,manifest_path,destination))):
        raise ValueError("Archive must not be accessible to other users")
    if manifest_path.stat().st_size > 256_000:
        raise ValueError("Manifest too large")
    with manifest_path.open(encoding="utf-8") as file:
        saved = json.load(file)
    if any((output / (DB_NAME+tail)).exists() for tail in ("-wal","-shm","-journal")):
        raise ValueError("Unexpected SQLite sidecar on final snapshot")
    if (not isinstance(saved,dict) or saved.get("format") != 1 or saved.get("file") != DB_NAME
        or saved.get("size_bytes") != destination.stat().st_size or saved.get("sha256") != digest_file(destination)
        or saved.get("inventory") != inspect(destination)):
        raise ValueError("Snapshot checksum or inventory does not match")
    return saved


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="action",required=True)
    make = modes.add_parser("capture")
    make.add_argument("--source",type=Path,required=True)
    make.add_argument("--output",type=Path,required=True)
    make.add_argument("--retain-until",required=True)
    check = modes.add_parser("verify")
    check.add_argument("--output",type=Path,required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == "capture":
            capture(args.source,args.output,args.retain_until)
        verify(args.output)
    except (OSError,ValueError,sqlite3.Error) as exc:
        print(f"Snapshot operation failed ({type(exc).__name__}). Secure the incomplete output before retrying.",file=sys.stderr)
        return 1
    print("Verified legacy SQLite snapshot and embedded media inventory.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
