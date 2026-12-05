from contextlib import redirect_stdout
from datetime import datetime, timezone, timedelta
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import SimpleNamespace
import io
import socket
import ssl
import sqlite3
import tempfile
import threading
import unittest


def load(name):
    path = Path(__file__).resolve().parents[1] / "scripts" / (name + ".py")
    spec = spec_from_file_location(name, path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


tool = load("tiktok-archive-transfer")
scope_tool = load("tiktok-archive-scoped-snapshot")
TENANT = "a6d00000-0000-4000-8000-000000000001"
OTHER = "a6d00000-0000-4000-8000-000000000002"
ACCOUNT = "a6d00000-0000-4000-8000-000000000003"


class Transfer(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        root = Path(workspace.name)
        orig = root / "original.sqlite"
        self.archive = root / "archive"
        with sqlite3.connect(orig) as db:
            db.executescript(scope_tool.SCHEMA)
            db.executemany("INSERT INTO accounts VALUES (?,?,1,1,1)", ((TENANT,ACCOUNT),(OTHER,ACCOUNT)))
            for who, content in ((TENANT, "expected only"), (OTHER, "other-tenant secret")):
                db.execute("INSERT INTO messages(tenant,account,thread,message,sender,outgoing,body) VALUES (?,?,?,?,?,0,?)",
                           (who,ACCOUNT,"t","m","p",content))
        scope_tool.capture(orig, self.archive, TENANT, ACCOUNT,
                           (datetime.now(timezone.utc) + timedelta(days=1)).isoformat())
        self.db = (self.archive / tool.DB_NAME).read_bytes()
        self.manifest = (self.archive / tool.MANIFEST).read_bytes()
        self.cfg = SimpleNamespace(host="127.0.0.1", port=0, seconds=3, archive=self.archive,
                                   tenant=TENANT, account=ACCOUNT, db_sha256=tool.hash_bytes(self.db),
                                   manifest_sha256=tool.hash_bytes(self.manifest))
        for name in ("server", "client", "wrong"):
            out = root / name
            with redirect_stdout(io.StringIO()):
                tool.init_cert(out)
            setattr(self,name,out)
        self.server_tls = tool.tls_context("receive", self.server/"cert.pem",self.server/"key.pem",self.client/"cert.pem")
        self.client_tls = tool.tls_context("send", self.client/"cert.pem",self.client/"key.pem",self.server/"cert.pem")

    def run_exchange(self, send, store=None, receive_config=None):
        calls, errors = [], []
        listener = socket.socket()
        listener.bind(("127.0.0.1",0))
        listener.listen(1)
        self.cfg.port = listener.getsockname()[1]
        def receiver():
            try:
                tool.receive_once(listener, receive_config or self.cfg, self.server_tls, store or (lambda *args:calls.append(args)))
            except Exception as e:
                errors.append(type(e).__name__)
            finally:
                listener.close()
        thread = threading.Thread(target=receiver, daemon=True)
        thread.start()
        send_error = None
        try:
            send()
        except Exception as e:
            send_error = type(e).__name__
        thread.join(timeout=5)
        self.assertFalse(thread.is_alive())
        with self.assertRaises(OSError):
            socket.create_connection(("127.0.0.1",self.cfg.port),timeout=0.2)
        return calls, errors, send_error

    def send(self):
        tool.send_once(self.cfg,self.client_tls,testing=True)

    def test_mutual_tls_scoped_data_and_single_socket(self):
        calls, errors, send_error = self.run_exchange(self.send)
        self.assertEqual((errors,send_error),([],None))
        self.assertEqual(len(calls),1)
        self.assertEqual(calls[0][:2],(self.db,self.manifest))
        self.assertEqual(calls[0][3:5],(TENANT,ACCOUNT))
        self.assertNotIn(b"other-tenant secret", calls[0][0])

    def test_same_account_wrong_tenant_is_rejected_no_store(self):
        wrong_cfg = SimpleNamespace(**vars(self.cfg))
        wrong_cfg.tenant = OTHER
        calls, errors, send_error = self.run_exchange(self.send, receive_config=wrong_cfg)
        self.assertEqual(calls,[])
        self.assertEqual(errors,["ValueError"])
        self.assertIsNotNone(send_error)

    def test_untrusted_client_rejected_no_store(self):
        tls = tool.tls_context("send",self.wrong/"cert.pem",self.wrong/"key.pem",self.server/"cert.pem")
        calls, errors, send_error = self.run_exchange(lambda:tool.send_once(self.cfg,tls,testing=True))
        self.assertEqual(calls,[])
        self.assertEqual(errors,["SSLCertVerificationError"])
        self.assertIsNotNone(send_error)

    def test_digest_mismatch_rejected_no_store(self):
        wrong_cfg = SimpleNamespace(**vars(self.cfg))
        wrong_cfg.manifest_sha256 = "a"*64
        calls, errors, send_error = self.run_exchange(self.send, receive_config=wrong_cfg)
        self.assertEqual(calls,[])
        self.assertEqual(errors,["ValueError"])
        self.assertIsNotNone(send_error)

    def test_failed_commit_never_acknowledges(self):
        def fail(*args):
            raise RuntimeError("synthetic DB rollback")
        calls, errors, send_error = self.run_exchange(self.send, store=fail)
        self.assertEqual(calls,[])
        self.assertEqual(errors,["RuntimeError"])
        self.assertIsNotNone(send_error)

    def test_out_of_bounds_and_partial_frames(self):
        for frame in (tool.HEADER.pack(tool.MAGIC,tool.MAX_DB+1,1),
                      tool.HEADER.pack(tool.MAGIC,10,10)+b"partial"):
            with self.subTest(frame=frame):
                def broken():
                    with socket.create_connection((self.cfg.host,self.cfg.port),timeout=2) as raw:
                        with self.client_tls[0].wrap_socket(raw) as tls:
                            tls.sendall(frame)
                calls, errors, send_error = self.run_exchange(broken)
                self.assertEqual(calls,[])
                self.assertEqual(errors,["ValueError"])

    def test_address_restrictions(self):
        for addr in ("0.0.0.0","::","127.0.0.1","1.1.1.1","100.64.0.1","169.254.1.1","::ffff:127.0.0.1"):
            with self.subTest(addr=addr), self.assertRaises(ValueError):
                tool.private_addr(addr)
        for addr in ("10.1.1.1","172.16.0.1","fd00::1"):
            self.assertEqual(str(tool.private_addr(addr)),addr)


if __name__ == "__main__":
    unittest.main()
