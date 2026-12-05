"""Synthetic storage-to-import round trip on the isolated PostgreSQL fixture."""
from datetime import datetime, timedelta, timezone
import hashlib
import importlib.util

import pytest

from test_tiktok_archive_import import ACCOUNT, ROOT, TENANT, postgres, source


def load(script):
    path = ROOT / "scripts" / script
    spec = importlib.util.spec_from_file_location(script, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_sealed_backup_restores_exact_company_and_real_bytes(postgres, source, tmp_path):
    scoped = load("tiktok-archive-scoped-snapshot.py")
    bridge = load("tiktok-archive-import-sealed.py")
    target = tmp_path / "scope"
    expires = datetime.now(timezone.utc) + timedelta(days=1)
    scoped.capture(source.path, target, TENANT, ACCOUNT, expires.isoformat())
    archive = (target / "legacy-tiktok.sqlite").read_bytes()
    manifest = (target / "manifest.json").read_bytes()
    db_sha, manifest_sha = (hashlib.sha256(x).hexdigest() for x in (archive, manifest))
    postgres.execute("""CREATE SCHEMA zernio_archive_private;
        CREATE TABLE zernio_archive_private.tiktok_backup (
        tenant_id uuid, account_id uuid, archive_sha256 text, manifest_sha256 text,
        retain_until timestamptz, archive bytea, manifest bytea)""")
    postgres.execute("""INSERT INTO zernio_archive_private.tiktok_backup
        VALUES (%s::uuid,%s::uuid,%s,%s,%s,%s,%s)""",
        (TENANT, ACCOUNT, db_sha, manifest_sha, expires, archive, manifest))
    postgres.commit()
    fetch = postgres.fetchone

    def fetch_bytea():
        current = fetch()
        if current is None:
            return None
        return tuple(bytes.fromhex(v["__bytes"]) if isinstance(v, dict) else v for v in current)

    postgres.fetchone = fetch_bytea
    args = dict(tenant=TENANT, account=ACCOUNT, db_sha=db_sha, manifest_sha=manifest_sha,
                ordinal=1, predecessor=0)
    with pytest.raises(ValueError, match="exact approved scope"):
        bridge.restore(postgres, **dict(args, tenant=ACCOUNT))
    with pytest.raises(ValueError, match="exact approved scope"):
        bridge.restore(postgres, **dict(args, manifest_sha="f"*64))
    postgres.execute("UPDATE zernio_archive_private.tiktok_backup SET manifest=%s", (b"bad",))
    postgres.commit()
    with pytest.raises(ValueError, match="digest"):
        bridge.restore(postgres, **args)
    postgres.execute("UPDATE zernio_archive_private.tiktok_backup SET manifest=%s", (manifest,))
    postgres.commit()
    postgres.execute("UPDATE zernio_archive_private.tiktok_backup SET retain_until=now()-interval '1 second'")
    postgres.commit()
    with pytest.raises(ValueError, match="exact approved scope"):
        bridge.restore(postgres, **args)
    postgres.execute("UPDATE zernio_archive_private.tiktok_backup SET retain_until=%s", (expires,))
    postgres.commit()
    source.path.unlink()
    assert bridge.restore(postgres, **args) == "complete"
    assert bridge.restore(postgres, **args) == "already complete"
    postgres.execute("SELECT thread_id,message_id,payload FROM tiktok_legacy_archive.current_media WHERE message_id='9'")
    assert postgres.fetchone() == ("thread", "9", b"OggS synthetic")
    postgres.rollback()
