from datetime import datetime, timezone, timedelta
from pathlib import Path
import hashlib
import os
import sqlite3
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from test_tiktok_archive_transfer import load, scope_tool, TENANT, OTHER, ACCOUNT

enc = load("tiktok-archive-encryption")
sha = lambda data: hashlib.sha256(data).hexdigest()


class Encryption(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.archive = self.root / "archive"
        self.sealed = self.root / "encrypted.cms"
        self.restored = self.root / "restored"
        self.cert, self.key, self.cert_sha = self.recipient("recip")
        self.other_cert, self.other_key, _ = self.recipient("other")
        with sqlite3.connect(self.root / "source.db") as db:
            db.executescript(scope_tool.SCHEMA)
            db.executemany("INSERT INTO accounts VALUES (?,?,1,1,1)", ((TENANT,ACCOUNT),(OTHER,ACCOUNT)))
            db.execute("INSERT INTO messages(tenant,account,thread,message,sender,outgoing,body) VALUES(?,?,?,?,?,0,?)",
                       (TENANT,ACCOUNT,"t","m","author","synthetic confidential payload"))
        scope_tool.capture(self.root / "source.db", self.archive, TENANT,ACCOUNT,
                           (datetime.now(timezone.utc)+timedelta(days=1)).isoformat())
        self.common = (TENANT,ACCOUNT,sha((self.archive / enc.transfer.DB_NAME).read_bytes()),
                       sha((self.archive / enc.transfer.MANIFEST).read_bytes()))
        self.wire = enc.seal(self.archive,self.sealed,self.cert,self.cert_sha,*self.common)

    def recipient(self, name):
        cert = self.root / (name + ".pem")
        key = self.root / (name + ".key")
        subprocess.run((enc.PROGRAM,"req","-x509","-newkey","rsa:3072","-noenc","-days","1",
                        "-subj","/CN=Synthetic backup recipient","-out",str(cert),"-keyout",str(key)),
                       check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        key.chmod(0o600)
        return cert,key,sha(enc.openssl(("x509","-outform","DER"),cert.read_bytes()))

    def recover(self, *, key=None, scope=None, wire_sha=None):
        enc.recover(self.sealed,self.restored,self.cert,self.cert_sha,key or self.key,
                    wire_sha or self.wire["ciphertext_sha256"],*(scope or self.common))

    def test_authenticated_roundtrip_and_replay(self):
        sealed = self.sealed.read_bytes()
        self.assertNotIn(b"synthetic confidential payload",sealed)
        self.assertNotIn(b"SQLite format 3",sealed)
        self.recover()
        self.assertEqual(sha((self.restored / enc.transfer.DB_NAME).read_bytes()), self.common[2])
        with self.assertRaises(FileExistsError):
            self.recover()
        with self.assertRaises(FileExistsError):
            enc.seal(self.archive,self.sealed,self.cert,self.cert_sha,*self.common)
        self.assertEqual(sealed,self.sealed.read_bytes())

    def test_wrong_restore_key_never_creates_plaintext_output(self):
        with self.assertRaises(subprocess.CalledProcessError):
            self.recover(key=self.other_key)
        self.assertFalse(self.restored.exists())

    def test_untrusted_certificate_rejected(self):
        with self.assertRaises(ValueError):
            enc.seal(self.archive,self.root/"wrong.cms",self.other_cert,self.cert_sha,*self.common)

    def test_bad_scope_rejected_without_output(self):
        with self.assertRaises(ValueError):
            self.recover(scope=(OTHER,*self.common[1:]))
        self.assertFalse(self.restored.exists())

    def test_truncated_ciphertext_rejected_even_with_recomputed_outer_digest(self):
        bad = self.sealed.read_bytes()[:-16]
        self.sealed.write_bytes(bad)
        with self.assertRaises(subprocess.CalledProcessError):
            self.recover(wire_sha=sha(bad))
        self.assertFalse(self.restored.exists())

    def test_modified_gcm_seal_rejected_even_with_recomputed_outer_digest(self):
        bad = bytearray(self.sealed.read_bytes())
        bad[-1] ^= 1
        self.sealed.write_bytes(bad)
        with self.assertRaises(subprocess.CalledProcessError):
            self.recover(wire_sha=sha(bad))
        self.assertFalse(self.restored.exists())

    def test_railway_runtime_declines_restore(self):
        with patch.dict(os.environ,RAILWAY_ENVIRONMENT_ID="synthetic"):
            with self.assertRaises(ValueError):
                self.recover()
        self.assertFalse(self.restored.exists())


if __name__ == "__main__":
    unittest.main()
