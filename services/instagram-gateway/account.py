"""Durable state of the single Instagram source. Never persist login credentials."""
import json
import sqlite3
import time
from contextlib import closing
from cryptography.fernet import Fernet


class Source:
    def __init__(self, path, key, tenant, source):
        self.path = path
        self.cipher = Fernet(key)
        self.scope = [tenant, source]
        with closing(self.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS account (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1), tenant TEXT NOT NULL,
                source TEXT NOT NULL, pk TEXT, username TEXT, session BLOB,
                state TEXT NOT NULL DEFAULT 'disconnected', retry_at INTEGER NOT NULL DEFAULT 0)""")
            db.execute("INSERT OR IGNORE INTO account(singleton,tenant,source) VALUES(1,?,?)", self.scope)
            row = db.execute("SELECT tenant,source FROM account").fetchone()
            if list(row) != self.scope:
                raise ValueError("instagram_volume_scope_mismatch")

    def connect(self):
        db = sqlite3.connect(self.path, timeout=3)
        db.row_factory = sqlite3.Row
        return db

    def status(self):
        with closing(self.connect()) as db:
            row = db.execute("SELECT state,username,retry_at FROM account").fetchone()
            return dict(row)

    def save(self, pk, username, settings):
        pk = str(pk)
        if not pk.isdecimal() or not username or not settings.get("authorization_data") and not settings.get("cookies"):
            raise ValueError("invalid_session")
        payload = self.cipher.encrypt(json.dumps([*self.scope, pk, settings]).encode())
        with closing(self.connect()) as db, db:
            updated = db.execute("""UPDATE account SET pk=?, username=?, session=?, state='connected',
                retry_at=0 WHERE singleton=1 AND (pk IS NULL OR pk=?)""", (pk, username, payload, pk))
            if not updated.rowcount:
                raise ValueError("different_account")

    def restore(self):
        with closing(self.connect()) as db:
            row = db.execute("SELECT pk,session FROM account").fetchone()
        if row['session'] is None:
            return None
        tenant, source, pk, settings = json.loads(self.cipher.decrypt(row['session']))
        if [tenant, source] != self.scope or pk != row['pk']:
            raise ValueError("instagram_session_scope_mismatch")
        return pk, settings

    def transition(self, state, delay=0):
        with closing(self.connect()) as db, db:
            db.execute("UPDATE account SET state=?,retry_at=?", (state, int(time.time()) + delay if delay else 0))

    def disconnect(self):
        # Retain the verified remote identity across disconnects and the provider cooldown.
        with closing(self.connect()) as db, db:
            db.execute("UPDATE account SET session=NULL, state='disconnected'")
