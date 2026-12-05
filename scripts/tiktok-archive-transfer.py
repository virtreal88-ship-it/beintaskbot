#!/usr/bin/env python3
"""One-shot scoped archive transfer; separate reviewed SQL provisioning is required."""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import importlib.util
import ipaddress
import os
from pathlib import Path
import socket
import ssl
import stat
import struct
import subprocess
import sys
import tempfile
import time
import re

MAX_DB = 8 * 1024 * 1024
MAX_MANIFEST = 256_000
HEADER = struct.Struct("!8sII")
MAGIC = b"BTBTKA01"
ACK = b"OK"
DB_HOST = "postgres.railway.internal"
DB_NAME = "legacy-tiktok.sqlite"
MANIFEST = "manifest.json"
DIGEST = re.compile(r"[a-f0-9]{64}\Z")
PRIVATE = tuple(map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")))


def hash_bytes(data):
    return hashlib.sha256(data).hexdigest()


def private_addr(host, *, testing=False):
    addr = ipaddress.ip_address(host)
    if not any(addr in net for net in PRIVATE) and not (testing and addr.is_loopback):
        raise ValueError("Not a literal private unicast address")
    return addr


def worker_bind(host):
    addr = private_addr(host)
    if addr not in {
        ipaddress.ip_address(row[4][0]) for row in socket.getaddrinfo(
            os.environ["RAILWAY_PRIVATE_DOMAIN"], None, type=socket.SOCK_STREAM
        )
    }:
        raise ValueError("Not this Worker private address")
    return addr


def tls_context(role, local_cert, local_key, peer_cert):
    st = local_key.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid() or stat.S_IMODE(st.st_mode) != 0o600:
        raise ValueError("Insecure ephemeral private key")
    cert = peer_cert.read_text(encoding="ascii")
    if len(cert) > 16_384 or cert.count("-----BEGIN CERTIFICATE-----") != 1:
        raise ValueError("Expected exactly one peer trust anchor")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER if role == "receive" else ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.maximum_version = ssl.TLSVersion.TLSv1_3
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.load_cert_chain(local_cert, local_key)
    ctx.load_verify_locations(cadata=cert)
    if role == "receive":
        ctx.num_tickets = 0
    return ctx, hash_bytes(ssl.PEM_cert_to_DER_cert(cert))


def init_cert(output):
    output.mkdir(mode=0o700)  # exclusive; never overwrite key material
    cert, key = output / "cert.pem", output / "key.pem"
    subprocess.run([
        "openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
        "-noenc", "-days", "1", "-subj", "/CN=Beintaskbot temporary archive transfer",
        "-addext", "extendedKeyUsage=serverAuth,clientAuth",
        "-out", str(cert), "-keyout", str(key),
    ], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
       check=True, timeout=8)
    key.chmod(0o600)
    # The certificate is public; only its bytes can be shared with the other Railway host.
    print(cert.read_text(encoding="ascii"), end="")


def timeout(sock, deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("Transfer deadline")
    sock.settimeout(remaining)


def get_exact(sock, n, deadline):
    data = bytearray()
    while len(data) < n:
        timeout(sock, deadline)
        part = sock.recv(min(n - len(data), 65_536))
        if not part:
            raise ValueError("Truncated frame")
        data.extend(part)
    return bytes(data)


def check_peer(sock, expected):
    if hash_bytes(sock.getpeercert(binary_form=True)) != expected:
        raise ValueError("Peer identity mismatch")


def validate_files(archive, tenant, account, expected_db, expected_manifest):
    if not (DIGEST.fullmatch(expected_db) and DIGEST.fullmatch(expected_manifest)):
        raise ValueError("Expected trusted SHA256 digests")
    if archive.resolve() != archive or stat.S_IMODE(archive.lstat().st_mode) != 0o700:
        raise ValueError("Expected a private and non-symlink archive directory")
    paths = archive / DB_NAME, archive / MANIFEST
    payload = []
    for path, limit, digest in zip(paths, (MAX_DB, MAX_MANIFEST), (expected_db, expected_manifest)):
        meta = path.lstat()
        if not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.geteuid() or stat.S_IMODE(meta.st_mode) != 0o600:
            raise ValueError("Expected private archive files")
        with path.open("rb") as handle:
            content = handle.read(limit + 1)
        if not content or len(content) > limit or hash_bytes(content) != digest:
            raise ValueError("Unexpected archive size or digest")
        payload.append(content)
    scoped_path = Path(__file__).resolve().with_name("tiktok-archive-scoped-snapshot.py")
    spec = importlib.util.spec_from_file_location("scoped_archive", scoped_path)
    scoped = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(scoped)
    # Verify the exact checked bytes in a private scratch directory, not a mutable input path.
    with tempfile.TemporaryDirectory(prefix="btb-tiktok-verify-") as temp:
        for name, content in zip((DB_NAME, MANIFEST), payload):
            with open(os.open(Path(temp) / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as handle:
                handle.write(content)
        result = scoped.verify(Path(temp), tenant, account)
    expires = datetime.fromisoformat(result["retain_until"])
    if not datetime.now(timezone.utc) < expires <= datetime.now(timezone.utc) + timedelta(days=14, minutes=5):
        raise ValueError("Outside approved retention")
    return (*payload, expires)


def postgres_store(data, manifest, expires, tenant, account, db_digest, manifest_digest):
    import psycopg
    from psycopg.conninfo import conninfo_to_dict
    cfg = conninfo_to_dict(os.environ["TIKTOK_ARCHIVE_OPERATOR_DATABASE_URL"])
    # Pass only normal credential fields; no DSN extras can direct traffic elsewhere.
    if cfg.get("host") != DB_HOST or cfg.get("port", "5432") != "5432" or not all(cfg.get(k) for k in ("dbname","user","password")):
        raise ValueError("Configured PostgreSQL does not match the private service")
    app_cfg = conninfo_to_dict(os.environ["DATABASE_URL"])
    if app_cfg.get("host") != DB_HOST or not app_cfg.get("user") or cfg["user"] == app_cfg["user"]:
        raise ValueError("Raw archive must not use the shared application credential")
    # Pin DNS resolution to a private address; inherited PGHOSTADDR cannot override it.
    address = private_addr(socket.getaddrinfo(DB_HOST, 5432, type=socket.SOCK_STREAM)[0][4][0])
    conn = psycopg.connect(host=DB_HOST, hostaddr=str(address), port=5432, dbname=cfg["dbname"], user=cfg["user"],
                          password=cfg["password"], connect_timeout=5, sslmode="require", application_name="tiktok_archive_operator",
                          options="-c statement_timeout=6000 -c lock_timeout=2000 -c idle_in_transaction_session_timeout=8000")
    with conn, conn.cursor() as cur:
        cur.execute("SELECT rolsuper OR rolcreaterole OR rolcreatedb OR rolbypassrls FROM pg_catalog.pg_roles WHERE rolname=current_user")
        if cur.fetchone() != (False,):
            raise ValueError("Raw archive operator must not be privileged")
        cur.execute("SELECT rolsuper OR rolcreaterole FROM pg_catalog.pg_roles WHERE rolname=%s", (app_cfg["user"],))
        if cur.fetchone() != (False,):
            raise ValueError("Raw archive is not isolated from the application role")
        cur.execute("SET LOCAL synchronous_commit=on")
        cur.execute("CREATE TEMP TABLE scoped_tiktok_transfer_input (manifest bytea, archive bytea) ON COMMIT DROP")
        # COPY from stdin does not put archive bytes in SQL statements/bound query logs.
        with cur.copy("COPY pg_temp.scoped_tiktok_transfer_input (manifest, archive) FROM STDIN (FORMAT BINARY)") as upload:
            upload.set_types(["bytea", "bytea"])
            upload.write_row((manifest, data))
        cur.execute("""
            INSERT INTO zernio_archive_private.tiktok_backup
                (tenant_id, account_id, archive_sha256, manifest_sha256, retain_until, manifest, archive)
            SELECT %s::uuid,%s::uuid,%s,%s,%s,manifest,archive FROM pg_temp.scoped_tiktok_transfer_input
            WHERE encode(sha256(archive),'hex')=%s AND encode(sha256(manifest),'hex')=%s
            ON CONFLICT (tenant_id,account_id,archive_sha256,manifest_sha256) DO NOTHING
        """, (tenant, account, db_digest, manifest_digest, expires, db_digest, manifest_digest))
        cur.execute("""
            SELECT count(*) FROM zernio_archive_private.tiktok_backup
            WHERE tenant_id=%s::uuid AND account_id=%s::uuid AND archive_sha256=%s AND manifest_sha256=%s
            AND retain_until=%s AND octet_length(archive)=%s AND octet_length(manifest)=%s
            AND encode(sha256(archive),'hex')=%s AND encode(sha256(manifest),'hex')=%s
        """, (tenant,account,db_digest,manifest_digest,expires,len(data),len(manifest),db_digest,manifest_digest))
        if cur.fetchone() != (1,):
            raise ValueError("PostgreSQL sealed digest mismatch")
    # The connection context commits and closes before the receiver acknowledges.


def receive_once(listener, config, tls, store):
    deadline = time.monotonic() + config.seconds
    timeout(listener, deadline)
    raw, _ = listener.accept()
    listener.close()  # refuse a second socket, even on invalid handshake
    with raw:
        timeout(raw, deadline)
        ctx, peer = tls
        with ctx.wrap_socket(raw, server_side=True) as conn:
            check_peer(conn, peer)
            magic, file_bytes, manifest_bytes = HEADER.unpack(get_exact(conn, HEADER.size, deadline))
            if magic != MAGIC or not 0 < file_bytes <= MAX_DB or not 0 < manifest_bytes <= MAX_MANIFEST:
                raise ValueError("Invalid archive frame")
            with tempfile.TemporaryDirectory(prefix="btb-tiktok-intake-") as temp:
                path = Path(temp)
                for name, count in ((DB_NAME, file_bytes), (MANIFEST, manifest_bytes)):
                    chunk = get_exact(conn, count, deadline)
                    with open(os.open(path / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as handle:
                        handle.write(chunk)
                data, manifest, expires = validate_files(path, config.tenant, config.account,
                                                         config.db_sha256, config.manifest_sha256)
            timeout(conn, deadline)
            store(data, manifest, expires, config.tenant, config.account, config.db_sha256, config.manifest_sha256)
            timeout(conn, deadline)
            conn.sendall(ACK)


def send_once(config, tls, *, testing=False):
    host = private_addr(config.host, testing=testing)
    body, manifest, _ = validate_files(config.archive, config.tenant, config.account,
                                        config.db_sha256, config.manifest_sha256)
    deadline = time.monotonic() + config.seconds
    with socket.create_connection((str(host), config.port), timeout=config.seconds) as raw:
        timeout(raw, deadline)
        ctx, peer = tls
        with ctx.wrap_socket(raw) as conn:
            check_peer(conn, peer)
            for part in (HEADER.pack(MAGIC, len(body), len(manifest)), body, manifest):
                timeout(conn, deadline)
                conn.sendall(part)
            if get_exact(conn, len(ACK), deadline) != ACK:
                raise ValueError("Missing committed receipt")


def main():
    os.umask(0o077)
    sys.dont_write_bytecode = True
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="action", required=True)
    modes.add_parser("cert").add_argument("--output", type=Path, required=True)
    for role in ("receive", "send"):
        mode = modes.add_parser(role)
        for name in ("host", "tenant", "account", "db-sha256", "manifest-sha256"):
            mode.add_argument("--" + name, required=True)
        for name in ("cert", "key", "peer-cert"):
            mode.add_argument("--" + name, required=True, type=Path)
        mode.add_argument("--port", type=int, required=True)
        mode.add_argument("--seconds", type=int, default=45)
        if role == "send":
            mode.add_argument("--archive", type=Path, required=True)
    cfg = parser.parse_args()
    try:
        if cfg.action == "cert":
            init_cert(cfg.output)
            return 0
        if not 1 <= cfg.seconds <= 120 or not 49152 <= cfg.port <= 65535:
            raise ValueError("Out of bounds")
        tls = tls_context(cfg.action, cfg.cert, cfg.key, cfg.peer_cert)
        if cfg.action == "receive":
            addr = worker_bind(cfg.host)
            with socket.socket(socket.AF_INET if addr.version == 4 else socket.AF_INET6) as listener:
                listener.bind((str(addr), cfg.port))
                listener.listen(1)
                print("Private one-shot receiver ready.", flush=True)
                receive_once(listener, cfg, tls, postgres_store)
        else:
            send_once(cfg, tls)
        print("Scoped archive commit confirmed.")
        return 0
    except Exception:
        # Never include SQL, paths, socket exception details, or any payloads.
        print("Scoped transfer not confirmed. Check sealed receipt before retrying.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
