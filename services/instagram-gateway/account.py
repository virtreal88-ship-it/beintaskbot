"""Durable state of the single Instagram source. Never persist login credentials."""
import json
import sqlite3
import time
from contextlib import closing
from cryptography.fernet import Fernet
import retained_voice


class Source:
    def __init__(self, path, key, tenant, source):
        self.path = path
        self.cipher = Fernet(key)
        self.voice_cipher = retained_voice.cipher(key)
        self.scope = [tenant, source]
        with closing(self.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS account (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1), tenant TEXT NOT NULL,
                source TEXT NOT NULL, pk TEXT, username TEXT, session BLOB,
                state TEXT NOT NULL DEFAULT 'disconnected', retry_at INTEGER NOT NULL DEFAULT 0)""")
            if not any(row['name']=='comment_epoch' for row in db.execute('PRAGMA table_info(account)')):
                db.execute('ALTER TABLE account ADD COLUMN comment_epoch TEXT')
            db.execute("INSERT OR IGNORE INTO account(singleton,tenant,source) VALUES(1,?,?)", self.scope)
            db.execute("UPDATE account SET comment_epoch=lower(hex(randomblob(16))) WHERE state='connected' AND comment_epoch IS NULL")
            db.execute("""CREATE TABLE IF NOT EXISTS graph_sync (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1), last_ok INTEGER, state TEXT)""")
            db.execute("INSERT OR IGNORE INTO graph_sync VALUES(1,NULL,NULL)")
            row = db.execute("SELECT tenant,source FROM account").fetchone()
            if list(row) != self.scope:
                raise ValueError("instagram_volume_scope_mismatch")

    def connect(self):
        db = sqlite3.connect(self.path, timeout=3)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA secure_delete=ON')
        return db

    def status(self):
        with closing(self.connect()) as db:
            row = db.execute("""SELECT a.state, a.username, a.retry_at, g.last_ok AS last_sync, g.state AS sync_state
                FROM account a JOIN graph_sync g USING(singleton)""").fetchone()
            return dict(row)

    def save(self, pk, username, settings):
        pk = str(pk)
        if not pk.isdecimal() or not username or not settings.get("graph_token"):
            raise ValueError("invalid_session")
        payload = self.cipher.encrypt(json.dumps([*self.scope, pk, settings]).encode())
        with closing(self.connect()) as db, db:
            updated = db.execute("""UPDATE account SET pk=?, username=?, session=?, state='connected',
                comment_epoch=CASE WHEN state='connected' AND session IS NOT NULL AND comment_epoch IS NOT NULL
                  THEN comment_epoch ELSE lower(hex(randomblob(16))) END, retry_at=0 WHERE singleton=1 AND (pk IS NULL OR pk=?)""", (pk, username, payload, pk))
            if not updated.rowcount:
                raise ValueError("different_account")

    def sync_result(self, state):
        with closing(self.connect()) as db, db:
            db.execute("""UPDATE graph_sync SET state=?,last_ok=CASE WHEN ?='ok'
                THEN ? ELSE last_ok END WHERE singleton=1""", (state, state, int(time.time())))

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
            db.execute('UPDATE graph_sync SET state=NULL, last_ok=NULL')
