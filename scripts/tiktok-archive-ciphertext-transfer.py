#!/usr/bin/env python3
"""One-shot receipt for an independently sealed archive; cannot receive raw SQLite."""
import argparse
from datetime import datetime, timedelta, timezone
import hmac
import json
import importlib.util
import os
from pathlib import Path
import socket
import stat
import struct
import sys
import time
from uuid import UUID

spec = importlib.util.spec_from_file_location("archive_transfer", Path(__file__).with_name("tiktok-archive-transfer.py"))
transport = importlib.util.module_from_spec(spec)
spec.loader.exec_module(transport)
MAGIC = b"BTBCMS01"
FRAME = struct.Struct("!8sI32s")
MAX_CIPHERTEXT = 8677392
# DER OID for id-ct-authEnvelopedData (the first field of ContentInfo).
AUTH_ENVELOPED = bytes.fromhex("060b2a864886f70d0109100117")


def verify_config(c):
    values = (c.backup_id, c.tenant, c.account)
    if any(str(UUID(v)) != v for v in values):
        raise ValueError("Require canonical exact scope")
    if not all(transport.DIGEST.fullmatch(v) for v in (c.wire_sha, c.recipient_sha)):
        raise ValueError("Require independent digest pins")
    if not 0 < c.size <= MAX_CIPHERTEXT:
        raise ValueError("Blob is out of bounds")
    now = datetime.now(timezone.utc)
    if c.expires.utcoffset() is None or not now < c.expires <= now + timedelta(days=14, minutes=5):
        raise ValueError("Retention is out of bounds")


def scope_fingerprint(c):
    receipt = [c.backup_id, c.tenant, c.account, c.recipient_sha, c.wire_sha,
               c.size, c.expires.astimezone(timezone.utc).isoformat()]
    return bytes.fromhex(transport.hash_bytes(json.dumps(receipt, separators=(",", ":")).encode()))


def check_blob(config, blob):
    if len(blob) != config.size or not hmac.compare_digest(transport.hash_bytes(blob), config.wire_sha):
        raise ValueError("Wire receipt mismatch")
    if len(blob) < 18 or blob[0] != 0x30:
        raise ValueError("Require an authenticated CMS envelope")
    tag = blob[1]
    n = (tag & 127) if tag & 128 else 0
    if tag == 128 or n > 4 or (n and blob[2] == 0):
        raise ValueError("Invalid CMS length")
    start = 2 + n
    length = int.from_bytes(blob[2:start], "big") if n else tag
    if start + length != len(blob) or blob[start:start+len(AUTH_ENVELOPED)] != AUTH_ENVELOPED:
        raise ValueError("Require an authenticated CMS envelope")


def receive(listener, config, tls, commit):
    verify_config(config)
    deadline = time.monotonic() + config.seconds
    transport.timeout(listener, deadline)
    raw, _ = listener.accept()
    listener.close()
    ctx, peer = tls
    with raw:
        transport.timeout(raw, deadline)
        with ctx.wrap_socket(raw, server_side=True) as conn:
            transport.check_peer(conn, peer)
            marker, size, scope = FRAME.unpack(transport.get_exact(conn, FRAME.size, deadline))
            if marker != MAGIC or size != config.size or not hmac.compare_digest(scope, scope_fingerprint(config)):
                raise ValueError("Require explicit approved ciphertext length")
            blob = transport.get_exact(conn, size, deadline)
            check_blob(config, blob)
            transport.timeout(conn, deadline)
            commit(config, blob)
            transport.timeout(conn, deadline)
            conn.sendall(transport.ACK)


def send(config, tls, *, testing=False):
    verify_config(config)
    host = transport.private_addr(config.host, testing=testing)
    meta = config.file.lstat()
    if not stat.S_ISREG(meta.st_mode) or stat.S_IMODE(meta.st_mode) != 0o600 or meta.st_uid != os.geteuid() or meta.st_size != config.size:
        raise ValueError("Require owner-only sealed file")
    with config.file.open("rb") as handle:
        blob = handle.read(config.size + 1)
    check_blob(config, blob)
    deadline = time.monotonic() + config.seconds
    with socket.create_connection((str(host), config.port), timeout=config.seconds) as raw:
        transport.timeout(raw, deadline)
        ctx, peer = tls
        with ctx.wrap_socket(raw) as conn:
            transport.check_peer(conn, peer)
            for part in (FRAME.pack(MAGIC, len(blob), scope_fingerprint(config)), blob):
                transport.timeout(conn, deadline)
                conn.sendall(part)
            if transport.get_exact(conn, len(transport.ACK), deadline) != transport.ACK:
                raise ValueError("No committed receipt")


def store(config, blob):
    import psycopg
    from psycopg.conninfo import conninfo_to_dict
    cfg = conninfo_to_dict(os.environ["DATABASE_URL"])
    host = transport.DB_HOST
    if cfg.get("host") != host or cfg.get("port", "5432") != "5432" or not all(cfg.get(k) for k in ("dbname", "user", "password")):
        raise ValueError("Require verified private PostgreSQL")
    address = transport.private_addr(socket.getaddrinfo(host, 5432, type=socket.SOCK_STREAM)[0][4][0])
    conn = psycopg.connect(host=host, hostaddr=str(address), port=5432, dbname=cfg["dbname"],
                           user=cfg["user"], password=cfg["password"], sslmode="require", connect_timeout=5,
                           application_name="tiktok_archive_ciphertext",
                           options="-c statement_timeout=6000 -c lock_timeout=2000 -c idle_in_transaction_session_timeout=8000")
    args = (config.backup_id, config.tenant, config.account, config.recipient_sha, config.wire_sha, config.expires)
    with conn, conn.cursor() as cur:
        cur.execute("SET LOCAL synchronous_commit=on")
        cur.execute("CREATE TEMP TABLE sealed_transfer (value bytea) ON COMMIT DROP")
        with cur.copy("COPY pg_temp.sealed_transfer (value) FROM STDIN (FORMAT BINARY)") as upload:
            upload.set_types(["bytea"])
            upload.write_row((blob,))
        cur.execute("""
            INSERT INTO zernio_archive_private.tiktok_encrypted_backup
                (backup_id,tenant_id,account_id,recipient_cert_sha256,ciphertext_sha256,retain_until,ciphertext)
            SELECT %s::uuid,%s::uuid,%s::uuid,%s,%s,%s,value FROM pg_temp.sealed_transfer
            WHERE octet_length(value)=%s AND encode(sha256(value),'hex')=%s
            ON CONFLICT (backup_id) DO NOTHING
        """, (*args, config.size, config.wire_sha))
        cur.execute("""
            SELECT count(*) FROM zernio_archive_private.tiktok_encrypted_backup
            WHERE backup_id=%s::uuid AND tenant_id=%s::uuid AND account_id=%s::uuid
            AND recipient_cert_sha256=%s AND ciphertext_sha256=%s AND retain_until=%s
            AND octet_length(ciphertext)=%s AND encode(sha256(ciphertext),'hex')=%s
        """, (*args, config.size, config.wire_sha))
        if cur.fetchone() != (1,):
            raise ValueError("No verified exact backup receipt")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("receive", "send"))
    for name in ("backup-id", "tenant", "account", "recipient-sha", "wire-sha", "host"):
        parser.add_argument("--" + name, required=True)
    for name in ("cert", "key", "peer-cert"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--port", required=True, type=int)
    parser.add_argument("--size", required=True, type=int)
    parser.add_argument("--expires", required=True, type=datetime.fromisoformat)
    parser.add_argument("--seconds", type=int, default=45)
    parser.add_argument("--file", type=Path)
    cfg = parser.parse_args()
    try:
        verify_config(cfg)
        if not 1 <= cfg.seconds <= 120 or not 49152 <= cfg.port <= 65535:
            raise ValueError("Invalid transfer bounds")
        tls = transport.tls_context(cfg.command, cfg.cert, cfg.key, cfg.peer_cert)
        if cfg.command == "receive":
            if cfg.file is not None:
                raise ValueError("Receiver accepts only the expected ciphertext over mTLS")
            addr = transport.worker_bind(cfg.host)
            with socket.socket(socket.AF_INET if addr.version == 4 else socket.AF_INET6) as listener:
                listener.bind((str(addr), cfg.port))
                listener.listen(1)
                print("Private ciphertext receiver ready.", flush=True)
                receive(listener, cfg, tls, store)
        else:
            send(cfg, tls)
        print("Exact ciphertext receipt confirmed.")
        return 0
    except Exception:
        print("Ciphertext receipt not confirmed. Verify the exact receipt before retrying.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
