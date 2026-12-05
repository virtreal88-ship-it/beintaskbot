from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from io import StringIO
import socket
from types import SimpleNamespace
from uuid import uuid4

import pytest
import test_tiktok_archive_encryption as fixture
from test_tiktok_archive_transfer import load, TENANT, OTHER, ACCOUNT

tool = load("tiktok-archive-ciphertext-transfer")


@pytest.fixture(scope="module")
def sample():
    f = fixture.Encryption()
    f.setUp()
    try:
        yield f
    finally:
        f.doCleanups()


def config(sample):
    return SimpleNamespace(backup_id=str(uuid4()), tenant=TENANT, account=ACCOUNT,
        wire_sha=sample.wire["ciphertext_sha256"], recipient_sha=sample.cert_sha,
        expires=datetime.now(timezone.utc) + timedelta(days=1), file=sample.sealed,
        size=sample.sealed.stat().st_size, host="127.0.0.1", port=0, seconds=3)


def tls(tmp_path):
    a, b = (tmp_path / x for x in ("server", "client"))
    with redirect_stdout(StringIO()):
        tool.transport.init_cert(a)
        tool.transport.init_cert(b)
    return (tool.transport.tls_context("receive",a/"cert.pem",a/"key.pem",b/"cert.pem"),
            tool.transport.tls_context("send",b/"cert.pem",b/"key.pem",a/"cert.pem"))


def exchange(c, server, contexts, callback):
    with socket.socket() as listener, ThreadPoolExecutor(1) as pool:
        listener.bind((c.host, 0))
        listener.listen(1)
        c.port = listener.getsockname()[1]
        rx, tx = contexts
        wait = pool.submit(tool.receive, listener, server, rx, callback)
        sender = receiver = None
        try:
            tool.send(c, tx, testing=True)
        except (OSError, ValueError) as error:
            sender = error
        try:
            wait.result(timeout=5)
        except (OSError, ValueError, RuntimeError) as error:
            receiver = error
        return sender, receiver


def test_only_ciphertext_crosses_tls_then_independent_restore(sample, tmp_path):
    c = config(sample)
    seen = []
    assert exchange(c, c, tls(tmp_path), lambda meta, payload: seen.append((meta.backup_id,payload))) == (None,None)
    assert seen == [(c.backup_id, sample.sealed.read_bytes())]
    assert b"SQLite format 3" not in seen[0][1]
    out = tmp_path / "recovery"
    received = tmp_path / "received.cms"
    received.write_bytes(seen[0][1])
    received.chmod(0o600)
    fixture.enc.recover(received, out, sample.cert, sample.cert_sha, sample.key, c.wire_sha, *sample.common)
    assert fixture.sha((out / fixture.enc.transfer.DB_NAME).read_bytes()) == sample.common[2]


def test_scope_mismatch_and_commit_failure_are_not_acknowledged(sample, tmp_path):
    c = config(sample)
    contexts = tls(tmp_path)
    other = SimpleNamespace(**vars(c))
    other.tenant = OTHER
    seen = []
    error, rejected = exchange(c, other, contexts, lambda *_: seen.append(True))
    assert error and isinstance(rejected, ValueError) and not seen

    def failed(*_):
        raise RuntimeError("Synthetic commit rollback")

    error, rejected = exchange(c, c, contexts, failed)
    assert error and isinstance(rejected, RuntimeError)


def test_plaintext_and_unpinned_ciphertext_are_rejected(sample):
    c = config(sample)
    data = sample.sealed.read_bytes()
    with pytest.raises(ValueError, match="receipt"):
        tool.check_blob(c, data[:-1] + bytes([data[-1] ^ 1]))
    db = (sample.archive / "legacy-tiktok.sqlite").read_bytes()
    c.size, c.wire_sha = len(db), fixture.sha(db)
    with pytest.raises(ValueError, match="envelope"):
        tool.check_blob(c, db)
