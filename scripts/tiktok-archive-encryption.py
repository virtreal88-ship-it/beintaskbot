#!/usr/bin/env python3
"""Offline authenticated encryption and recovery of a verified scoped TikTok backup."""
import argparse
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile

SPEC = spec_from_file_location("tiktok_archive_transfer", Path(__file__).with_name("tiktok-archive-transfer.py"))
transfer = module_from_spec(SPEC)
SPEC.loader.exec_module(transfer)
MAX_SEALED = transfer.HEADER.size + transfer.MAX_DB + transfer.MAX_MANIFEST + 32768
PROGRAM = "/usr/bin/openssl"


def openssl(args, data):
    # An inherited OpenSSL provider config must not hook private material.
    result = subprocess.run(
        (PROGRAM, *args), input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        timeout=30, check=True, env={"PATH": "/usr/bin:/bin", "LANG": "C"},
    )
    return result.stdout


def approved_certificate(certificate, expected):
    if not transfer.DIGEST.fullmatch(expected):
        raise ValueError("Invalid approved certificate fingerprint")
    info = certificate.lstat()
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= 16_384:
        raise ValueError("Expected bounded public certificate")
    data = certificate.read_bytes()
    if not data.lstrip().startswith(b"-----BEGIN CERTIFICATE-----") or data.count(b"-----BEGIN CERTIFICATE-----") != 1 or b"PRIVATE KEY" in data:
        raise ValueError("Expected only one public certificate")
    actual = transfer.hash_bytes(openssl(("x509", "-outform", "DER"), data))
    if actual != expected:
        raise ValueError("Unexpected public certificate fingerprint")
    # Use these exact validated bytes, not the caller's path again.
    return data


def write_private(path, payload):
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb") as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())


def durable_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def seal(archive, output, certificate, cert_sha, tenant, account, db_sha, manifest_sha):
    sql, manifest, _ = transfer.validate_files(archive, tenant, account, db_sha, manifest_sha)
    pub = approved_certificate(certificate, cert_sha)
    plain = transfer.HEADER.pack(transfer.MAGIC, len(sql), len(manifest)) + sql + manifest
    with tempfile.TemporaryDirectory(prefix="btb-archive-cert-") as tmp:
        temp_cert = Path(tmp) / "recipient.pem"
        write_private(temp_cert, pub)
        sealed = openssl(("cms","-encrypt","-binary","-aes-256-gcm","-outform","DER",
                          "-recip",str(temp_cert),"-keyopt","rsa_padding_mode:oaep",
                          "-keyopt","rsa_oaep_md:sha256","-keyopt","rsa_mgf1_md:sha256"), plain)
    if not 0 < len(sealed) <= MAX_SEALED:
        raise ValueError("Encrypted envelope exceeds its authorized bound")
    # Require a private, non-symlink directory prepared by the operator.
    verify_private_dir(output.parent)
    write_private(output, sealed)
    durable_directory(output.parent)
    return {"ciphertext_sha256": transfer.hash_bytes(sealed), "ciphertext_bytes": len(sealed)}


def verify_private_dir(directory):
    info = directory.lstat()
    if directory.resolve() != directory or not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise ValueError("Expected operator-owned private directory")


def recover(sealed_file, output, certificate, cert_sha, identity, wire_sha, tenant, account, db_sha, manifest_sha):
    # This command belongs to a separate authorized recovery host, never the shared app or Sandbox.
    if "RAILWAY_SERVICE_ID" in os.environ or "RAILWAY_ENVIRONMENT_ID" in os.environ:
        raise ValueError("Recovery refused inside Railway application environment")
    verify_private_dir(output.parent)
    info = identity.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o600:
        raise ValueError("Expected off-runtime private identity")
    pub = approved_certificate(certificate, cert_sha)
    if not stat.S_ISREG(sealed_file.lstat().st_mode):
        raise ValueError("Expected ciphertext file")
    with sealed_file.open("rb") as src:
        sealed = src.read(MAX_SEALED + 1)
    if not 0 < len(sealed) <= MAX_SEALED or transfer.hash_bytes(sealed) != wire_sha:
        raise ValueError("Ciphertext size or digest mismatch")
    with tempfile.TemporaryDirectory(prefix="btb-restore-cert-") as tmp:
        temp_cert = Path(tmp) / "recipient.pem"
        write_private(temp_cert,pub)
        # Do not store OpenSSL stdout anywhere until its exit status proves tag verification.
        decoded = openssl(("cms","-decrypt","-binary","-inform","DER","-recip",str(temp_cert),
                           "-inkey",str(identity)), sealed)
    h = transfer.HEADER
    if len(decoded) <= h.size:
        raise ValueError("Truncated frame")
    magic, db_size, manifest_size = h.unpack_from(decoded)
    if magic != transfer.MAGIC or not 0 < db_size <= transfer.MAX_DB or not 0 < manifest_size <= transfer.MAX_MANIFEST or len(decoded) != h.size + db_size + manifest_size:
        raise ValueError("Invalid encrypted frame")
    data, manifest = decoded[h.size : h.size + db_size], decoded[h.size + db_size :]
    if transfer.hash_bytes(data) != db_sha or transfer.hash_bytes(manifest) != manifest_sha:
        raise ValueError("Recovered source differs from independent expected digests")
    with tempfile.TemporaryDirectory(prefix="btb-restore-proof-",dir=output.parent) as tmp:
        stage = Path(tmp)
        write_private(stage / transfer.DB_NAME,data)
        write_private(stage / transfer.MANIFEST,manifest)
        transfer.validate_files(stage,tenant,account,db_sha,manifest_sha)
        # Replay cannot replace an existing directory; O_EXCL also protects final files.
        output.mkdir(mode=0o700)
        write_private(output / transfer.DB_NAME,data)
        write_private(output / transfer.MANIFEST,manifest)
    durable_directory(output)
    durable_directory(output.parent)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for action in ("seal", "recover"):
        p = actions.add_parser(action)
        for arg in ("source","output","recipient-cert"):
            p.add_argument("--"+arg,type=Path,required=True)
        for arg in ("tenant","account","cert-sha256","db-sha256","manifest-sha256"):
            p.add_argument("--"+arg,required=True)
        if action == "recover":
            p.add_argument("--identity",type=Path,required=True)
            p.add_argument("--ciphertext-sha256",required=True)
    args = parser.parse_args()
    try:
        common = (args.tenant,args.account,args.db_sha256,args.manifest_sha256)
        if args.action == "seal":
            print(json.dumps(seal(args.source,args.output,args.recipient_cert,args.cert_sha256,*common)))
        else:
            recover(args.source,args.output,args.recipient_cert,args.cert_sha256,args.identity,
                    args.ciphertext_sha256,*common)
            print("Scoped archive recovery verified.")
        return 0
    except Exception:
        print("Archive operation not verified.",file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
