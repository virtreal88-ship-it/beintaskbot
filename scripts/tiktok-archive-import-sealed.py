#!/usr/bin/env python3
"""Restore an exact verified sealed snapshot entirely within the Railway Worker."""
import argparse
import hashlib
import importlib.util
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile


def _load(name):
    path = Path(__file__).resolve().with_name(name)
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def restore(conn, *, tenant, account, db_sha, manifest_sha, ordinal, predecessor):
    """Read only one verified scoped backup; no provider/CRM side effects."""
    if not all(isinstance(digest, str) and re.fullmatch(r"[a-f0-9]{64}", digest)
               for digest in (db_sha, manifest_sha)):
        raise ValueError("Expected both exact approved digests")
    loader = _load("tiktok-archive-import.py")
    scoped = _load("tiktok-archive-scoped-snapshot.py")
    scoped.approved_scope(tenant, account)
    if type(ordinal) is not int or ordinal < 1 or predecessor != ordinal - 1:
        raise ValueError("Require an exact consecutive predecessor")
    with conn.cursor() as cur:
        cur.execute("""
            SELECT archive, manifest
            FROM zernio_archive_private.tiktok_backup
            WHERE tenant_id=%s::uuid AND account_id=%s::uuid
              AND archive_sha256=%s AND manifest_sha256=%s
              AND retain_until > CURRENT_TIMESTAMP
              AND octet_length(archive) BETWEEN 1 AND 8388608
              AND octet_length(manifest) BETWEEN 1 AND 256000
        """, (tenant, account, db_sha, manifest_sha))
        row = cur.fetchone()
    conn.rollback()  # end read before starting the checkpointed import
    if row is None:
        raise ValueError("No retained sealed backup for the exact approved scope")
    archive, manifest = map(bytes, row)
    for content, digest in zip((archive, manifest), (db_sha, manifest_sha)):
        if hashlib.sha256(content).hexdigest() != digest:
            raise ValueError("Sealed backup digest did not match")
    with tempfile.TemporaryDirectory(prefix="btb-tiktok-restore-") as directory:
        target = Path(directory)
        for name, content in ((loader.snapshot.DB_NAME, archive), (loader.snapshot.MANIFEST, manifest)):
            with os.fdopen(os.open(target / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as handle:
                handle.write(content)
        scoped.verify(target, tenant, account)
        return loader.import_snapshot(conn, target, tenant, account, ordinal, predecessor)


def main():
    os.umask(0o077)
    sys.dont_write_bytecode = True
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("tenant", "account", "db-sha", "manifest-sha"):
        parser.add_argument("--" + name, required=True)
    for name in ("ordinal", "predecessor"):
        parser.add_argument("--" + name, required=True, type=int)
    args = parser.parse_args()
    import psycopg
    from psycopg.conninfo import conninfo_to_dict
    try:
        if os.environ.get("TIKTOK_ARCHIVE_RAW_RESTORE_APPROVED") != "1":
            raise ValueError("Raw backup restore is disabled by default")
        cfg = conninfo_to_dict(os.environ["DATABASE_URL"])
        if (cfg.get("host") != "postgres.railway.internal" or cfg.get("port", "5432") != "5432"
                or not all(cfg.get(key) for key in ("dbname", "user", "password"))):
            raise ValueError("Expected the private production PostgreSQL route")
        with psycopg.connect(host="postgres.railway.internal", port=5432, dbname=cfg["dbname"],
                             user=cfg["user"], password=cfg["password"], connect_timeout=5,
                             application_name="tiktok_archive_restore",
                             options="-c log_parameter_max_length=0 -c log_parameter_max_length_on_error=0 -c lock_timeout=2000 -c statement_timeout=20000") as conn:
            result = restore(conn, **vars(args))
    except (OSError, ValueError, KeyError, sqlite3.Error, psycopg.Error) as exc:
        print(f"Sealed archive import did not complete ({type(exc).__name__}).", file=sys.stderr)
        return 1
    print(f"Sealed archive import: {result}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
