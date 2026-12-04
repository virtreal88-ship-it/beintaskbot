"""Direct history and send receipts for the account pinned to this volume."""
from contextlib import closing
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
                CREATE TABLE IF NOT EXISTS gaps (
                    thread TEXT PRIMARY KEY, anchor TEXT NOT NULL, depth INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS sends (
                    request TEXT PRIMARY KEY, actor TEXT NOT NULL, thread TEXT NOT NULL,
                    fingerprint TEXT NOT NULL, state TEXT NOT NULL, provider_id TEXT);
            """)

    def cursor(self, name):
        with closing(self.source.connect()) as db:
            row = db.execute("SELECT cursor FROM cursors WHERE name=?", (name,)).fetchone()
        return row[0] if row else None

    @staticmethod
    def message(db, thread, item, owner):
        if not item.id or not item.timestamp or item.thread_id and str(item.thread_id) != thread:
            raise ValueError('invalid_message')
        sender = str(item.user_id or '')
        outgoing = item.is_sent_by_viewer if item.is_sent_by_viewer is not None else (
            sender == owner if sender else None)
        direction = 'unknown' if outgoing is None else ('outgoing' if outgoing else 'incoming')
        # Keep only the type and timestamp for disappearing content.
        body = (item.text or '') if not item.is_shh_mode and item.item_type == 'text' else ''
        db.execute("""INSERT INTO messages(thread,id,sender,direction,kind,body,ts) VALUES(?,?,?,?,?,?,?)
                   ON CONFLICT(thread,id) DO NOTHING""", (
                   thread,str(item.id),sender,direction,item.item_type or 'unknown',body,
                   int(item.timestamp.timestamp()*1_000_000)))

    def save_page(self, folder, threads, cursor, owner):
        with closing(self.source.connect()) as db, db:
            for thread in threads:
                peer = next((p for p in thread.users if str(p.pk) != owner), None) if not thread.is_group else None
                if not str(thread.id).isdecimal() or not thread.last_activity_at:
                    raise ValueError('invalid_thread')
                if thread.messages:
                    previous = db.execute("SELECT id,ts FROM messages WHERE thread=? ORDER BY ts DESC,id DESC LIMIT 1",
                                          (str(thread.id),)).fetchone()
                    if previous and min(m.timestamp.timestamp()*1_000_000 for m in thread.messages)>previous['ts']:
                        db.execute("INSERT OR IGNORE INTO gaps VALUES(?,?,50)",(str(thread.id),previous['id']))
                last_seen = thread.last_seen_at.get(owner)
                seen = int(last_seen.timestamp.timestamp()*1_000_000) if last_seen else 0
                db.execute("""INSERT INTO threads(id,title,peer,username,avatar,pending,updated,provider_seen) VALUES(?,?,?,?,?,?,?,?)
                    ON CONFLICT(id) DO UPDATE SET title=excluded.title,peer=excluded.peer,username=excluded.username,
                    avatar=excluded.avatar,pending=excluded.pending,updated=excluded.updated,
                    provider_seen=max(threads.provider_seen,excluded.provider_seen) WHERE excluded.updated>=threads.updated""",
                    (str(thread.id), (peer.full_name or peer.username if peer else thread.thread_title) or thread.id,
                     str(peer.pk) if peer else None,peer.username if peer else None,
                     str(peer.profile_pic_url) if peer and peer.profile_pic_url else None,
                     int(thread.pending),int(thread.last_activity_at.timestamp()*1_000_000),seen))
                for item in thread.messages:
                    self.message(db,str(thread.id),item,owner)
            if folder:
                db.execute("""INSERT INTO cursors VALUES(?,?,?) ON CONFLICT(name) DO UPDATE SET
                    cursor=excluded.cursor,updated=excluded.updated""",(folder,cursor,int(time.time())))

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

    def history_size(self, thread):
        with closing(self.source.connect()) as db:
            return db.execute("SELECT count(*) FROM messages WHERE thread=?", (thread,)).fetchone()[0]

    def gap(self):
        with closing(self.source.connect()) as db:
            row = db.execute("SELECT * FROM gaps ORDER BY depth,thread LIMIT 1").fetchone()
            return dict(row) if row else None

    def advance_gap(self, gap, messages):
        with closing(self.source.connect()) as db, db:
            if any(str(m.id)==gap['anchor'] for m in messages) or len(messages)<gap['depth']:
                db.execute("DELETE FROM gaps WHERE thread=? AND anchor=?", (gap['thread'],gap['anchor']))
            else:
                db.execute("UPDATE gaps SET depth=? WHERE thread=? AND anchor=?",
                           (gap['depth']+100,gap['thread'],gap['anchor']))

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
            if not db.execute("SELECT 1 FROM threads WHERE id=?", (thread,)).fetchone():
                raise LookupError('unknown_thread')
            db.execute("INSERT INTO sends VALUES(?,?,?,?,'unknown',NULL)", (request,actor,thread,digest))
            return True, {'state':'unknown'}

    def accepted(self, request, thread, message, owner):
        with closing(self.source.connect()) as db, db:
            self.message(db,thread,message,owner)
            db.execute("UPDATE sends SET state='accepted',provider_id=? WHERE request=? AND thread=?",
                       (str(message.id),request,thread))
