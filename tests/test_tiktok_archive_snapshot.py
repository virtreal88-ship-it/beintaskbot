import importlib.util
from pathlib import Path
import sqlite3

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("snapshot", ROOT / "scripts/tiktok-archive-snapshot.py")
snapshot = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(snapshot)

@pytest.fixture
def gateway(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "services/tiktok-gateway"))
    from journal import Journal
    path = tmp_path / "synthetic.sqlite"
    Journal(path)
    return path


def test_includes_committed_wal_and_media_without_service(gateway,tmp_path):
    with sqlite3.connect(gateway) as writer:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("CREATE TABLE synthetic_fixture(id INTEGER PRIMARY KEY, body BLOB)")
        writer.execute("INSERT INTO synthetic_fixture VALUES(1,?)",(b"audio fixture",))
        writer.execute("""INSERT INTO message_media(tenant,account,thread,message,kind,mime,content)
          VALUES('t','a','c','m','audio','audio/ogg',?)""",(b"stored audio",))
        writer.commit()
        assert Path(str(gateway)+"-wal").stat().st_size>0
        writer.execute("INSERT INTO synthetic_fixture VALUES(2,?)",(b"not committed",))
        out=tmp_path / "snapshot"
        captured=snapshot.capture(gateway,out,"2100-01-01T00:00:00+00:00")
        assert captured==snapshot.verify(out)
        assert captured["inventory"]["tables"]["synthetic_fixture"]==1
        assert set(captured["inventory"]["binary"]) == {"message_media","peer_avatars","outgoing_files"}
        assert captured["inventory"]["binary"]["message_media"] == {"rows":1, "bytes":len(b"stored audio")}
        assert out.stat().st_mode & 0o077 == 0
        assert (out/snapshot.DB_NAME).stat().st_mode & 0o077 == 0
        with sqlite3.connect(snapshot.sqlite_uri(out/snapshot.DB_NAME,immutable=True),uri=True) as copy:
            assert copy.execute("SELECT body FROM synthetic_fixture").fetchall()==[(b"audio fixture",)]
        with pytest.raises(FileExistsError):
            snapshot.capture(gateway,out,"2100-01-01T00:00:00+00:00")


def test_wrong_schema_and_corruption_fail(gateway,tmp_path):
    bad=tmp_path / "bad.sqlite"
    with sqlite3.connect(bad) as db:
        db.execute("CREATE TABLE irrelevant(id TEXT)")
    with pytest.raises(ValueError,match="tables missing"):
        snapshot.capture(bad,tmp_path / "bad", "2100-01-01T00:00:00+00:00")
    out=tmp_path / "good"
    snapshot.capture(gateway,out,"2100-01-01T00:00:00+00:00")
    with (out/snapshot.DB_NAME).open("ab") as changed:
        changed.write(b"tampered")
    with pytest.raises(ValueError,match="checksum"):
        snapshot.verify(out)
