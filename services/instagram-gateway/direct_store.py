"""Direct history and send receipts for the account pinned to this volume."""
from contextlib import closing
from datetime import datetime
import hashlib
import json
import time
from uuid import UUID


class Inbox:
    def __init__(self, source):
        self.source = source
        with closing(source.connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS threads (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, peer TEXT, username TEXT,
                    avatar TEXT, pending INTEGER NOT NULL, updated INTEGER NOT NULL, provider_seen INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS messages (
                    thread TEXT NOT NULL, id TEXT NOT NULL, sender TEXT, direction TEXT NOT NULL,
                    kind TEXT NOT NULL, body TEXT NOT NULL, ts INTEGER NOT NULL, PRIMARY KEY(thread,id));
                CREATE INDEX IF NOT EXISTS messages_page ON messages(thread,ts,id);
                CREATE TABLE IF NOT EXISTS cursors (
                    name TEXT PRIMARY KEY, cursor TEXT, updated INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS reads (
                    actor TEXT NOT NULL, thread TEXT NOT NULL, ts INTEGER NOT NULL, id TEXT NOT NULL,
                    PRIMARY KEY(actor,thread));
                CREATE TABLE IF NOT EXISTS sends (
                    request TEXT PRIMARY KEY, actor TEXT NOT NULL, thread TEXT NOT NULL,
                    fingerprint TEXT NOT NULL, state TEXT NOT NULL, provider_id TEXT);
            """)

    def cursor(self, name):
        with closing(self.source.connect()) as db:
            row = db.execute("SELECT cursor FROM cursors WHERE name=?", (name,)).fetchone()
        return row[0] if row else None

    @staticmethod
    def timestamp(value):
        if isinstance(value, (int, float)) or (isinstance(value, str) and value.isdecimal()):
            return int(float(value) * 1_000_000)
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            raise ValueError('missing_timezone')
        return int(parsed.timestamp() * 1_000_000)

    def save_page(self, folder, threads, cursor, owners):
        with closing(self.source.connect()) as db, db:
            for thread in threads:
                thread_id = thread['id']
                if not isinstance(thread_id, str) or not thread_id:
                    raise ValueError('invalid_thread')
                participants = {str(p['id']): p for p in (thread.get('participants') or {}).get('data', [])}
                items = (thread.get('messages') or {}).get('data', [])
                if not participants:
                    # Some responses contain only message endpoints. Use verified sender/recipient IDs.
                    for item in items:
                        sender = item.get('from') or {}
                        recipients = (item.get('to') or {}).get('data', [])
                        if sender.get('id') and len(recipients) == 1 and recipients[0].get('id'):
                            endpoints = {str(p['id']): p for p in (sender, recipients[0])}
                            if owners.intersection(endpoints):
                                participants.update(endpoints)
                peer_ids = set(participants) - owners
                peer = peer_ids.pop() if len(peer_ids) == 1 and owners.intersection(participants) else None
                user = participants.get(peer, {})
                title = user.get('name') or user.get('username') or peer or 'Instagram'
                updated = self.timestamp(thread['updated_time'])
                db.execute("""INSERT INTO threads VALUES(?,?,?,?,?,0,?,0)
                    ON CONFLICT(id) DO UPDATE SET title=excluded.title,peer=excluded.peer,
                    username=excluded.username,updated=excluded.updated WHERE excluded.updated>=threads.updated""",
                    (thread_id, title, peer, user.get('username'), None, updated))
                for item in items:
                    sender = str((item.get('from') or {}).get('id') or '')
                    direction = 'outgoing' if sender in owners else 'incoming' if peer and sender == peer else 'unknown'
                    if not isinstance(item.get('id'), str) or not item['id']:
                        raise ValueError('invalid_message_id')
                    body = item.get('message') or ''
                    db.execute("""INSERT INTO messages VALUES(?,?,?,?,?,?,?)
                        ON CONFLICT(thread,id) DO UPDATE SET ts=excluded.ts,body=excluded.body,
                        kind=excluded.kind,sender=excluded.sender,direction=excluded.direction""",
                        (thread_id, item['id'], sender, direction, 'text' if body else 'attachment',
                         body, self.timestamp(item['created_time'])))
            if folder:
                db.execute("""INSERT INTO cursors VALUES(?,?,?) ON CONFLICT(name) DO UPDATE SET
                    cursor=excluded.cursor,updated=excluded.updated""", (folder, cursor, int(time.time())))

    def dialogs(self, offset, limit, actor=''):
        with closing(self.source.connect()) as db:
            return [dict(row) for row in db.execute("""SELECT t.*, (SELECT body FROM messages m
                WHERE m.thread=t.id ORDER BY ts DESC,id DESC LIMIT 1) AS preview,
                (SELECT id FROM messages m WHERE m.thread=t.id AND direction='incoming'
                    ORDER BY ts DESC,id DESC LIMIT 1) AS last_incoming,
                (SELECT max(ts) FROM messages m WHERE m.thread=t.id AND direction='incoming') AS incoming_at,
                (SELECT count(*) FROM messages m WHERE m.thread=t.id AND direction='incoming'
                    AND m.ts>t.provider_seen
                    AND (m.ts,m.id)>(coalesce(r.ts,0),coalesce(r.id,''))) AS unread
                FROM threads t LEFT JOIN reads r ON r.thread=t.id AND r.actor=?
                ORDER BY updated DESC,t.id LIMIT ? OFFSET ?""", (actor,limit,offset))]

    def read(self, actor, thread, message):
        with closing(self.source.connect()) as db, db:
            row = db.execute("SELECT ts,id FROM messages WHERE thread=? AND id=?", (thread,message)).fetchone()
            if not row:
                raise LookupError('unknown_message')
            db.execute("""INSERT INTO reads VALUES(?,?,?,?) ON CONFLICT(actor,thread) DO UPDATE
                SET ts=excluded.ts,id=excluded.id WHERE (excluded.ts,excluded.id)>(reads.ts,reads.id)""",
                (actor,thread,*row))

    def history(self, thread, limit, before=None):
        with closing(self.source.connect()) as db:
            if not db.execute("SELECT 1 FROM threads WHERE id=?", (thread,)).fetchone():
                raise LookupError('unknown_thread')
            args = [thread]
            boundary = ''
            if before:
                anchor = db.execute("SELECT ts,id FROM messages WHERE thread=? AND id=?", (thread,before)).fetchone()
                if not anchor:
                    raise LookupError('unknown_anchor')
                boundary = 'AND (ts,id)<(?,?)'
                args.extend(anchor)
            return [dict(row) for row in db.execute(f"""SELECT * FROM messages WHERE thread=? {boundary}
                ORDER BY ts DESC,id DESC LIMIT ?""", (*args,limit))][::-1]

    def reserve_send(self, request, actor, thread, text):
        request = str(UUID(request))
        digest = hashlib.sha256(json.dumps([actor,thread,text],ensure_ascii=False).encode()).hexdigest()
        with closing(self.source.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT fingerprint,state,provider_id FROM sends WHERE request=?", (request,)).fetchone()
            if row:
                if row['fingerprint'] != digest:
                    raise ValueError('request_changed')
                return False, {'state':row['state'], 'provider_id':row['provider_id']}
            peer = db.execute("SELECT peer FROM threads WHERE id=?", (thread,)).fetchone()
            if not peer:
                raise LookupError('unknown_thread')
            incoming = db.execute("""SELECT max(ts) FROM messages
                WHERE thread=? AND direction='incoming' AND sender=?""", (thread, peer[0])).fetchone()[0]
            if not peer[0] or not incoming or incoming <= (time.time() - 86400) * 1_000_000:
                return False, {'state': 'outside_window'}
            db.execute("INSERT INTO sends VALUES(?,?,?,?,'unknown',NULL)", (request,actor,thread,digest))
            return True, {'recipient':peer[0]}

    def accepted(self, request, thread, message_id, owner, body):
        now = int(time.time() * 1_000_000)
        with closing(self.source.connect()) as db, db:
            db.execute("INSERT OR IGNORE INTO messages VALUES(?,?,?,'outgoing','text',?,?)",
                       (thread, message_id, owner, body, now))
            db.execute("UPDATE threads SET updated=max(updated,?) WHERE id=?", (now, thread))
            db.execute("UPDATE sends SET state='accepted',provider_id=? WHERE request=? AND thread=?",
                       (message_id, request, thread))

    def rejected(self, request):
        with closing(self.source.connect()) as db, db:
            db.execute("UPDATE sends SET state='rejected' WHERE request=? AND state='unknown'", (request,))
