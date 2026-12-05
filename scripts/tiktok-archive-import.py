#!/usr/bin/env python3
"""Import verified SQLite archive snapshots into an isolated PostgreSQL schema.

Never calls CRM hooks or mutates CRM rows. The read-only contract is the three
views in tiktok_legacy_archive: current_records, current_messages, current_media.
No permissions are granted by this utility. Configure an archive-role reader
through the deployment's existing access policy before using these views.
"""
import argparse
from contextlib import closing
from datetime import datetime
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import sys
from uuid import UUID

p = Path(__file__).with_name("tiktok-archive-snapshot.py")
spec = importlib.util.spec_from_file_location("tiktok_archive_snapshot", p)
snapshot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(snapshot)

# Use existing provider IDs, not the SQLite sequence, for message identity.
TABLES = {
    t for group in snapshot.COMPONENTS.values() for t in group
} | {"phone_scan_cursor", "transport_start", "training_heads", "training_seen", "training_acceptances"}
MESSAGE_KEY = ("tenant", "account", "thread", "message")

DDL = """
CREATE SCHEMA IF NOT EXISTS tiktok_legacy_archive;
CREATE TABLE IF NOT EXISTS tiktok_legacy_archive.snapshots(
 tenant uuid NOT NULL, account uuid NOT NULL, ordinal bigint NOT NULL CHECK(ordinal>0),
 snapshot_sha text NOT NULL, captured_at timestamptz NOT NULL,
 message_head bigint NOT NULL, event_head bigint NOT NULL,
 complete boolean NOT NULL DEFAULT false,
 PRIMARY KEY(tenant,account,ordinal)
);
CREATE TABLE IF NOT EXISTS tiktok_legacy_archive.heads(
 tenant uuid NOT NULL, account uuid NOT NULL, ordinal bigint NOT NULL,
 PRIMARY KEY(tenant,account),
 FOREIGN KEY(tenant,account,ordinal) REFERENCES tiktok_legacy_archive.snapshots
);
CREATE TABLE IF NOT EXISTS tiktok_legacy_archive.progress(
 tenant uuid NOT NULL, account uuid NOT NULL, ordinal bigint NOT NULL,
 table_name text NOT NULL, copied bigint NOT NULL CHECK(copied>=0),
 PRIMARY KEY(tenant,account,ordinal,table_name),
 FOREIGN KEY(tenant,account,ordinal) REFERENCES tiktok_legacy_archive.snapshots
);
CREATE TABLE IF NOT EXISTS tiktok_legacy_archive.records(
 tenant uuid NOT NULL, account uuid NOT NULL, ordinal bigint NOT NULL, table_name text NOT NULL,
 legacy_key text NOT NULL, fields jsonb NOT NULL, payload bytea, payload_sha text,
 PRIMARY KEY(tenant,account,ordinal,table_name,legacy_key),
 CHECK ((payload IS NULL)=(payload_sha IS NULL)),
 FOREIGN KEY(tenant,account,ordinal) REFERENCES tiktok_legacy_archive.snapshots
);
CREATE INDEX IF NOT EXISTS archive_message_timeline ON tiktok_legacy_archive.records
 (tenant,account,ordinal,(fields->>'thread'),((fields->>'position')::double precision),(fields->>'message'))
 WHERE table_name='messages';
CREATE INDEX IF NOT EXISTS archive_message_media ON tiktok_legacy_archive.records
 (tenant,account,ordinal,table_name,(fields->>'thread'),(fields->>'message'))
 WHERE table_name IN ('message_media','peer_avatars');
CREATE OR REPLACE VIEW tiktok_legacy_archive.current_records AS
 SELECT r.tenant,r.account,r.ordinal,r.table_name,r.legacy_key,r.fields
 FROM tiktok_legacy_archive.records r JOIN tiktok_legacy_archive.heads h USING(tenant,account,ordinal);
CREATE OR REPLACE VIEW tiktok_legacy_archive.current_messages AS
 SELECT tenant,account,ordinal,fields->>'thread' AS thread_id,fields->>'message' AS message_id,
        (fields->>'position')::double precision AS position,fields
 FROM tiktok_legacy_archive.current_records WHERE table_name='messages';
CREATE OR REPLACE VIEW tiktok_legacy_archive.current_media AS
 SELECT r.tenant,r.account,r.ordinal,r.table_name,
        r.fields->>'thread' AS thread_id,r.fields->>'message' AS message_id,
        r.fields->>'request' AS request_id,r.fields->>'mime' AS mime,
        r.fields->>'kind' AS kind,r.payload,r.payload_sha
 FROM tiktok_legacy_archive.records r JOIN tiktok_legacy_archive.heads h USING(tenant,account,ordinal)
 WHERE r.table_name IN ('message_media','peer_avatars') AND r.payload IS NOT NULL;
"""


def identifier(value):
    return str(UUID(value))


def fields_json(row):
    return json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",",":"), allow_nan=False)


def layout(db, table):
    fields = db.execute(f'PRAGMA table_info("{table}")').fetchall()
    pk = tuple(c[1] for c in sorted((c for c in fields if c[5]),key=lambda c:c[5]))
    names = {c[1] for c in fields}
    if not {"tenant","account"} <= names or not pk:
        raise ValueError("Not a scoped archive table")
    return MESSAGE_KEY if table == "messages" else pk


def batches(db, table, tenant, account, batch_size=50):
    pk = layout(db, table)
    order = ",".join('"'+k.replace('"','""')+'"' for k in pk)
    cur = db.execute(f'SELECT * FROM "{table}" WHERE tenant=? AND account=? ORDER BY {order}',(tenant,account))
    while rows := cur.fetchmany(batch_size):
        batch = []
        for source in rows:
            data = dict(source)
            identity = [data[k] for k in pk]
            if any(v is None or isinstance(v,bytes) for v in identity):
                raise ValueError("Legacy identity was not preserved")
            payload = data.pop(snapshot.BLOBS.get(table,""),None)
            if any(isinstance(v,bytes) for v in data.values()):
                raise ValueError("Unsupported binary field in archive table")
            checksum = hashlib.sha256(payload).hexdigest() if payload is not None else None
            observed = data.get("content_sha256")
            if checksum is not None and observed is not None and checksum != observed:
                raise ValueError("Stored media does not match original digest")
            batch.append((fields_json(identity), fields_json(data), payload, checksum))
        yield batch


def imported_row(cur, scope, table, row):
    key,fields,payload,sha=row
    cur.execute("""INSERT INTO tiktok_legacy_archive.records
        (tenant,account,ordinal,table_name,legacy_key,fields,payload,payload_sha)
        VALUES (%s::uuid,%s::uuid,%s,%s,%s,%s::jsonb,%s,%s)
        ON CONFLICT(tenant,account,ordinal,table_name,legacy_key) DO NOTHING""",(*scope,table,key,fields,payload,sha))
    if cur.rowcount!=1:
        cur.execute("""SELECT 1 FROM tiktok_legacy_archive.records
          WHERE (tenant,account,ordinal,table_name,legacy_key)=(%s::uuid,%s::uuid,%s,%s,%s)
            AND fields=%s::jsonb AND payload IS NOT DISTINCT FROM %s::bytea
            AND payload_sha IS NOT DISTINCT FROM %s""",(*scope,table,key,fields,payload,sha))
        if not cur.fetchone():
            raise ValueError("An archived legacy key has non-identical content")


def import_snapshot(conn, archive, tenant, account, ordinal, predecessor):
    tenant,account=identifier(tenant),identifier(account)
    if type(ordinal) is not int or ordinal<1 or predecessor!=ordinal-1:
        raise ValueError("Require an exact consecutive predecessor")
    saved=snapshot.verify(archive)
    captured=datetime.fromisoformat(saved["completed_at"])
    if captured.utcoffset() is None:
        raise ValueError("Snapshot capture time must include a time zone")
    scope=(tenant,account,ordinal)
    with closing(sqlite3.connect(snapshot.sqlite_uri(archive/snapshot.DB_NAME,immutable=True),uri=True)) as db:
        db.row_factory=sqlite3.Row
        if not db.execute("SELECT 1 FROM accounts WHERE tenant=? AND account=?",(tenant,account)).fetchone():
            raise ValueError("Snapshot does not contain the specified account")
        heads=tuple(db.execute(f"SELECT coalesce(max({col}),0) FROM {table} WHERE tenant=? AND account=?",
                               (tenant,account)).fetchone()[0] for table,col in (("messages","sequence"),("transport_events","seq")))
        tables=sorted(set(saved["inventory"]["tables"]) & TABLES)
        with conn.cursor() as cur:
            cur.execute(DDL)
            conn.commit()
            # Keep one importer per company/account, across checkpoint commits.
            cur.execute("SELECT pg_advisory_lock(hashtextextended(%s,0))",(f"tiktok-archive:{tenant}:{account}",))
            try:
                return load_locked(conn,cur,db,saved,scope,heads,captured,tables,predecessor,archive/snapshot.DB_NAME)
            finally:
                conn.rollback()
                cur.execute("SELECT pg_advisory_unlock(hashtextextended(%s,0))",(f"tiktok-archive:{tenant}:{account}",))
                conn.commit()


def load_locked(conn,cur,db,saved,scope,heads,captured,tables,predecessor,source_file):
    tenant,account,ordinal=scope
    cur.execute("""SELECT h.ordinal,s.captured_at,s.message_head,s.event_head
        FROM tiktok_legacy_archive.heads h JOIN tiktok_legacy_archive.snapshots s USING(tenant,account,ordinal)
        WHERE h.tenant=%s::uuid AND h.account=%s::uuid""",(tenant,account))
    published=cur.fetchone()
    cur.execute("""SELECT snapshot_sha,complete FROM tiktok_legacy_archive.snapshots
        WHERE (tenant,account,ordinal)=(%s::uuid,%s::uuid,%s)""",scope)
    run=cur.fetchone()
    if run and run[0]!=saved["sha256"]:
        raise ValueError("Snapshot ordinal already belongs to another archive")
    if run and run[1]:
        return "already complete"
    if (published[0] if published else 0)!=predecessor or (published and
        (captured<=published[1] or any(new<old for new,old in zip(heads,published[2:])))):
        raise ValueError("Snapshot is older than the visible predecessor")
    if not run:
        cur.execute("""INSERT INTO tiktok_legacy_archive.snapshots
          (tenant,account,ordinal,snapshot_sha,captured_at,message_head,event_head)
          VALUES(%s::uuid,%s::uuid,%s,%s,%s,%s,%s)""",(*scope,saved["sha256"],captured,*heads))
        conn.commit()
    for table in tables:
        cur.execute("""SELECT copied FROM tiktok_legacy_archive.progress
            WHERE (tenant,account,ordinal,table_name)=(%s::uuid,%s::uuid,%s,%s)""",(*scope,table))
        previous=cur.fetchone()
        skip=previous[0] if previous else 0
        seen=0
        for chunk in batches(db,table,tenant,account,batch_size=1 if table in snapshot.BLOBS else 50):
            for offset,row in enumerate(chunk,seen+1):
                if offset>skip:
                    imported_row(cur,scope,table,row)
            seen+=len(chunk)
            if seen>skip:
                cur.execute("""INSERT INTO tiktok_legacy_archive.progress(tenant,account,ordinal,table_name,copied)
                    VALUES(%s::uuid,%s::uuid,%s,%s,%s)
                    ON CONFLICT(tenant,account,ordinal,table_name) DO UPDATE SET copied=EXCLUDED.copied""",(*scope,table,seen))
                conn.commit()
        cur.execute("""SELECT count(*) FROM tiktok_legacy_archive.records
           WHERE (tenant,account,ordinal,table_name)=(%s::uuid,%s::uuid,%s,%s)""",(*scope,table))
        if seen!=cur.fetchone()[0]:
            raise ValueError("Destination table cardinality does not match source")
    if snapshot.digest_file(source_file)!=saved["sha256"]:
        raise ValueError("Input snapshot changed while the import was running")
    cur.execute("""UPDATE tiktok_legacy_archive.snapshots SET complete=true
        WHERE (tenant,account,ordinal)=(%s::uuid,%s::uuid,%s)""",scope)
    cur.execute("""INSERT INTO tiktok_legacy_archive.heads(tenant,account,ordinal) VALUES(%s::uuid,%s::uuid,%s)
        ON CONFLICT(tenant,account) DO UPDATE SET ordinal=EXCLUDED.ordinal""",scope)
    conn.commit()
    return "complete"


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive",type=Path,required=True)
    parser.add_argument("--tenant",required=True)
    parser.add_argument("--account",required=True)
    parser.add_argument("--ordinal",type=int,required=True)
    parser.add_argument("--predecessor",type=int,required=True)
    args=parser.parse_args()
    import psycopg
    try:
        # Production CLI requires a fresh isolated export of the exact pair;
        # a SQLite backup of the shared legacy volume is not an input.
        scoped_path=Path(__file__).with_name("tiktok-archive-scoped-snapshot.py")
        scoped_spec=importlib.util.spec_from_file_location("tiktok_archive_scoped_snapshot",scoped_path)
        scoped=importlib.util.module_from_spec(scoped_spec)
        scoped_spec.loader.exec_module(scoped)
        scoped.verify(args.archive,args.tenant,args.account)
        with psycopg.connect(os.environ["TIKTOK_ARCHIVE_DATABASE_URL"]) as conn:
            result=import_snapshot(conn,args.archive,args.tenant,args.account,args.ordinal,args.predecessor)
    except (OSError,ValueError,KeyError,sqlite3.Error,psycopg.Error) as exc:
        print(f"Archive import did not complete ({type(exc).__name__}); the prior published archive remains readable.",file=sys.stderr)
        return 1
    print(f"Archive import: {result}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
