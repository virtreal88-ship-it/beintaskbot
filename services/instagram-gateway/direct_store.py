"""Direct history and send receipts for the account pinned to this volume."""
from contextlib import closing
from datetime import datetime
import hashlib
import json
import time
import re
from uuid import UUID, NAMESPACE_URL, uuid5
from phone_evidence import install as install_phone_evidence, index_pending as index_phone_evidence
import direct_media
import direct_events
import history_floor
import retained_voice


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
                CREATE TABLE IF NOT EXISTS conflicting_threads (id TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS incoming_receipts (
                    thread TEXT NOT NULL, message TEXT NOT NULL, first_seen_us INTEGER NOT NULL,
                    PRIMARY KEY(thread,message));
                CREATE TABLE IF NOT EXISTS verified_participants (thread TEXT PRIMARY KEY, peer TEXT NOT NULL);
                INSERT OR IGNORE INTO verified_participants SELECT id,peer FROM threads WHERE peer IS NOT NULL;
                CREATE TABLE IF NOT EXISTS cursors (
                    name TEXT PRIMARY KEY, cursor TEXT, updated INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS reads (
                    actor TEXT NOT NULL, thread TEXT NOT NULL, ts INTEGER NOT NULL, id TEXT NOT NULL,
                    PRIMARY KEY(actor,thread));
                CREATE TABLE IF NOT EXISTS sends (
                    request TEXT PRIMARY KEY, actor TEXT NOT NULL, thread TEXT NOT NULL,
                    fingerprint TEXT NOT NULL, state TEXT NOT NULL, provider_id TEXT);
            """)
            direct_media.provision(db)
            direct_events.provision(db)
            history_floor.provision(db)
            retained_voice.provision(db)
            db.execute("""CREATE TABLE IF NOT EXISTS direct_history_pages(
                thread TEXT NOT NULL, cursor TEXT NOT NULL, due INTEGER NOT NULL DEFAULT 0,
                done INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(thread,cursor))""")

            install_phone_evidence(db)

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
        observed_us = time.time_ns() // 1000
        with closing(self.source.connect()) as db, db:
            # Lock before reading the floor so a concurrent reset cannot commit
            # between this check and persisting the next Graph page.
            db.execute("BEGIN IMMEDIATE")
            boundary = history_floor.cutoff(db)
            for thread in threads:
                thread_id = thread['id']
                if not isinstance(thread_id, str) or not thread_id:
                    raise ValueError('invalid_thread')
                participants = {str(p['id']): p for p in (thread.get('participants') or {}).get('data', [])}
                items = (thread.get('messages') or {}).get('data', [])
                if boundary:
                    items = [item for item in items if self.timestamp(item['created_time']) >= boundary]
                    if not items:
                        continue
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
                if peer:
                    db.execute("INSERT OR IGNORE INTO verified_participants VALUES(?,?)", (thread_id,peer))
                    # Incomplete pages must never erase the original scoped participant.
                    db.execute("""INSERT OR IGNORE INTO conflicting_threads SELECT thread FROM verified_participants
                               WHERE thread=? AND peer<>?""", (thread_id,peer))
                if db.execute("SELECT 1 FROM conflicting_threads WHERE id=?", (thread_id,)).fetchone():
                    continue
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
                    if direction=='incoming':
                        # Old rows have no arrival timestamp. Re-reading pre-upgrade history is not a new event.
                        db.execute("""INSERT OR IGNORE INTO incoming_receipts(thread,message,first_seen_us)
                            SELECT ?,?,? WHERE NOT EXISTS(SELECT 1 FROM messages WHERE thread=? AND id=? AND direction<>'unknown')""",
                            (thread_id,item['id'],observed_us,thread_id,item['id']))
                    db.execute("""INSERT INTO messages VALUES(?,?,?,?,?,?,?)
                        ON CONFLICT(thread,id) DO UPDATE SET ts=excluded.ts,body=excluded.body,
                        kind=excluded.kind,sender=excluded.sender,direction=excluded.direction""",
                        (thread_id, item['id'], sender, direction, 'text' if body else 'attachment',
                         body, self.timestamp(item['created_time'])))
                    direct_media.save(db,thread_id,item)
                    if peer:
                        direct_events.apply(db,thread_id,peer,item['id'])
                        if direction!='unknown':
                            db.execute('DELETE FROM direct_pending_messages WHERE peer=? AND mid=?',(peer,item['id']))
                paging=(thread.get('messages') or {}).get('paging') or {}
                after=(paging.get('cursors') or {}).get('after')
                if peer and paging.get('next') and isinstance(after,str) and 1<=len(after)<=4096:
                    db.execute('INSERT OR IGNORE INTO direct_history_pages(thread,cursor) VALUES(?,?)',(thread_id,after))
                index_phone_evidence(db,thread_id)
            if folder:
                db.execute("""INSERT INTO cursors VALUES(?,?,?) ON CONFLICT(name) DO UPDATE SET
                    cursor=excluded.cursor,updated=excluded.updated""", (folder, cursor, int(time.time())))

    def account_identity(self, db):
        row = db.execute("""SELECT tenant,source,pk,username FROM account
                         WHERE singleton=1 AND state='connected' AND pk IS NOT NULL""").fetchone()
        if not row:
            raise LookupError('account_unavailable')
        scoped = json.dumps([row['tenant'],row['source'],row['pk']], separators=(',', ':')).encode()
        return {'provider':'instagram', 'account_id':row['pk'], 'account_username':row['username'],
                'capabilities':['media','templates','actions'],
                'generation':hashlib.sha256(scoped).hexdigest()[:32]}

    def page_identity(self):
        with closing(self.source.connect()) as db:
            return self.account_identity(db)

    def read_scope(self, thread):
        if not thread or len(thread)>512 or any(ord(c)<33 for c in thread):
            raise ValueError('invalid_thread')
        with closing(self.source.connect()) as db:
            db.execute('BEGIN')
            peer=self.check_route(db,thread,None)
            return {**self.account_identity(db),'thread':thread,'peer':peer}

    def history_page(self, thread, actor, limit, before=None):
        # Bind the transcript to the same account/thread snapshot as its identity.
        with closing(self.source.connect()) as db:
            db.execute('BEGIN')
            identity=self.account_identity(db)
            rows=self.dialogs(0,1,actor,thread=thread,connection=db)
            if not rows:
                raise LookupError('unknown_thread')
            messages=self.history(thread,limit+1,before,connection=db)
            return {'dialog':{**rows[0],**identity},'messages':messages[-limit:],'more':len(messages)>limit,'read_scope_snapshot':True}

    def notification_page(self, generation, after, since):
        """Read immutable arrivals without turning historical imports into new leads."""
        with closing(self.source.connect()) as db:
            db.execute("BEGIN")
            current = self.account_identity(db)['generation']
            if current != generation:
                high = db.execute('SELECT coalesce(max(rowid),0) FROM incoming_receipts').fetchone()[0]
                return {'generation':current,'after':high,'since':time.time_ns()//1000,'events':[]}
            rows = db.execute("""SELECT r.rowid AS seq,r.thread,r.message,r.first_seen_us,m.ts,t.peer,
                    m.direction='incoming' AND m.sender=t.peer AND m.kind<>'deleted' AND
                    NOT EXISTS(SELECT 1 FROM conflicting_threads c WHERE c.id=t.id) AS confirmed
                FROM incoming_receipts r LEFT JOIN messages m ON m.thread=r.thread AND m.id=r.message
                LEFT JOIN threads t ON t.id=r.thread WHERE r.rowid>? ORDER BY r.rowid LIMIT 100""",(after,)).fetchall()
            events=[{'thread':r['thread'],'mid':r['message'],'peer':r['peer'],'ts':r['ts'],'seen':r['first_seen_us']}
                    for r in rows if r['confirmed'] and r['first_seen_us']>=since and since<=r['ts']<=r['first_seen_us']+300_000_000]
            return {'generation':current,'after':rows[-1]['seq'] if rows else after,'since':since,'events':events}

    def notice_preview(self, actor, thread, message, generation, peer):
        """Project one attested still-unread inbound, never a later chat message."""
        if (not 1 <= len(thread) <= 512 or not 1 <= len(message) <= 1024
                or not 1 <= len(peer) <= 128 or not re.fullmatch('[0-9a-f]{32}', generation)
                or any(ord(ch) < 33 or ord(ch) == 127 for ch in thread + message + peer)):
            raise ValueError('invalid_notice_route')
        with closing(self.source.connect()) as db:
            db.execute("BEGIN")
            self.check_route(db, thread, {'generation': generation, 'peer': peer})
            row=db.execute("""SELECT m.kind,m.body,m.ts,t.username
                FROM messages m JOIN incoming_receipts a ON a.thread=m.thread AND a.message=m.id
                JOIN threads t ON t.id=m.thread
                LEFT JOIN reads r ON r.thread=t.id AND r.actor=?
                LEFT JOIN incoming_receipts ra ON ra.thread=r.thread AND ra.message=r.id
                WHERE m.thread=? AND m.id=? AND m.sender=t.peer AND m.direction='incoming' AND m.kind<>'deleted'
                  AND m.ts>t.provider_seen
                  AND (m.ts,a.first_seen_us,m.id)>(coalesce(r.ts,0),coalesce(ra.first_seen_us,0),coalesce(r.id,''))""",
                (actor,thread,message)).fetchone()
            if not row:
                raise LookupError('unknown_or_read_notice')
            return {'source':'instagram','thread':thread,'mid':message,'generation':generation,'peer':peer,
                    'sender':str(row['username'] or '')[:80],'text':str(row['body'] or '')[:180],
                    'kind':str(row['kind'] or '')[:32],'ts':row['ts']}

    def dialogs(self, offset, limit, actor='', thread=None, *, connection=None):
        from contextlib import nullcontext
        with (nullcontext(connection) if connection is not None else closing(self.source.connect())) as db:
            conditions = 'AND t.id=?' if thread is not None else ''
            arguments = (actor,thread,limit,offset) if thread is not None else (actor,limit,offset)
            return [dict(row) for row in db.execute(f"""SELECT t.*, (SELECT body FROM messages m
                WHERE m.thread=t.id ORDER BY ts DESC,id DESC LIMIT 1) AS preview,
                (SELECT m.id FROM messages m LEFT JOIN incoming_receipts a ON a.thread=m.thread AND a.message=m.id
                    WHERE m.thread=t.id AND direction='incoming' AND m.sender=t.peer
                    ORDER BY m.ts DESC,coalesce(a.first_seen_us,0) DESC,m.id DESC LIMIT 1) AS last_incoming,
                (SELECT a.first_seen_us FROM messages m LEFT JOIN incoming_receipts a ON a.thread=m.thread AND a.message=m.id
                    WHERE m.thread=t.id AND direction='incoming' AND m.sender=t.peer
                    ORDER BY m.ts DESC,coalesce(a.first_seen_us,0) DESC,m.id DESC LIMIT 1) AS incoming_first_seen_us,
                (SELECT max(ts) FROM messages m WHERE m.thread=t.id AND direction='incoming' AND m.sender=t.peer) AS incoming_at,
                (SELECT count(*) FROM messages m LEFT JOIN incoming_receipts a ON a.thread=m.thread AND a.message=m.id
                    WHERE m.thread=t.id AND direction='incoming'
                    AND m.sender=t.peer AND m.ts>t.provider_seen
                    AND (m.ts,coalesce(a.first_seen_us,0),m.id)>(coalesce(r.ts,0),coalesce(ra.first_seen_us,0),coalesce(r.id,''))) AS unread
                FROM threads t LEFT JOIN reads r ON r.thread=t.id AND r.actor=?
                LEFT JOIN incoming_receipts ra ON ra.thread=r.thread AND ra.message=r.id
                WHERE NOT EXISTS(SELECT 1 FROM conflicting_threads c WHERE c.id=t.id) {conditions}
                ORDER BY updated DESC,t.id LIMIT ? OFFSET ?""", arguments)]

    def check_route(self, db, thread, proof):
        row = db.execute("""SELECT peer FROM threads WHERE id=? AND NOT EXISTS
                         (SELECT 1 FROM conflicting_threads WHERE id=threads.id)""", (thread,)).fetchone()
        if not row:
            raise LookupError('unknown_thread')
        if proof is not None:
            identity = self.account_identity(db)
            if not row['peer'] or proof != {'peer':row['peer'], 'generation':identity['generation']}:
                raise LookupError('route_changed')
        return row['peer']

    def read(self, actor, thread, message, proof=None):
        with closing(self.source.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self.check_route(db, thread, proof)
            row = db.execute("SELECT ts,id FROM messages WHERE thread=? AND id=?", (thread,message)).fetchone()
            if not row:
                raise LookupError('unknown_message')
            db.execute("""INSERT INTO reads VALUES(?,?,?,?) ON CONFLICT(actor,thread) DO UPDATE
                SET ts=excluded.ts,id=excluded.id WHERE (excluded.ts,coalesce((
                    SELECT first_seen_us FROM incoming_receipts WHERE thread=excluded.thread AND message=excluded.id),0),excluded.id)
                    >(reads.ts,coalesce((SELECT first_seen_us FROM incoming_receipts WHERE thread=reads.thread AND message=reads.id),0),reads.id)""",
                (actor,thread,*row))

    def history(self, thread, limit, before=None, *, connection=None):
        from contextlib import nullcontext
        with (nullcontext(connection) if connection is not None else closing(self.source.connect())) as db:
            self.check_route(db, thread, None)
            args = [thread]
            boundary = ''
            if before:
                anchor = db.execute("SELECT ts,id FROM messages WHERE thread=? AND id=?", (thread,before)).fetchone()
                if not anchor:
                    raise LookupError('unknown_anchor')
                boundary = 'AND (ts,id)<(?,?)'
                args.extend(anchor)
            rows = [dict(row) for row in db.execute(f"""SELECT * FROM messages WHERE thread=? {boundary}
                ORDER BY ts DESC,id DESC LIMIT ?""", (*args,limit))][::-1]
            direct_media.decorate(db,thread,rows)
            retained_voice.decorate(db,thread,rows)
            return direct_events.decorate(db,thread,rows)

    def receipt(self, request, actor, thread, proof):
        with closing(self.source.connect()) as db:
            self.check_route(db, thread, proof)
            row = db.execute('SELECT state,provider_id FROM sends WHERE request=? AND actor=? AND thread=?',
                             (str(UUID(request)),actor,thread)).fetchone()
            if not row:
                raise LookupError('unknown_receipt')
            return dict(row)

    def automatic_request(self, thread, proof, expected):
        """Deterministic across leases, retries and agent reconfiguration."""
        return str(uuid5(NAMESPACE_URL,json.dumps([
            'instagram-direct-automatic',proof['generation'],proof['peer'],thread,expected['mid']
        ],separators=(',',':'))))

    def _current_automatic_trigger(self, db, thread, peer, expected):
        """Final compare under the send transaction; one fresh, exact incoming text."""
        if not isinstance(expected,dict) or set(expected)!={'mid','ts','seen','digest','after'}:
            raise ValueError('invalid_automatic_trigger')
        mid,stamp,seen,digest,after=(expected[k] for k in ('mid','ts','seen','digest','after'))
        if (not isinstance(mid,str) or not 1<=len(mid)<=1024 or '\x00' in mid
                or not isinstance(digest,str) or len(digest)!=64
                or type(stamp) is not int or type(seen) is not int or type(after) is not int):
            raise ValueError('invalid_automatic_trigger')
        now=time.time_ns()//1000
        if not 0<after<=min(stamp,seen) or not now-300_000_000<=min(stamp,seen)<=max(stamp,seen)<=now:
            return False
        # The notification proof and the latest incoming projection use the
        # immutable first observation to order same-second inbound messages.
        row=db.execute("""SELECT m.id,m.ts,m.kind,m.body,a.first_seen_us
            FROM messages m LEFT JOIN incoming_receipts a ON a.thread=m.thread AND a.message=m.id
            WHERE m.thread=? AND m.direction='incoming' AND m.sender=?
            ORDER BY m.ts DESC,coalesce(a.first_seen_us,0) DESC,m.id DESC LIMIT 1""",(thread,peer)).fetchone()
        if (not row or (row['id'],row['ts'],row['first_seen_us'])!=(mid,stamp,seen)
                or row['kind']!='text' or not row['body'].strip()
                or hashlib.sha256(row['body'].encode()).hexdigest()!=digest):
            return False
        # Whole-second Meta timestamps do not safely order a colliding
        # outbound/unknown row against the triggering inbound.
        blocked=db.execute("""SELECT 1 FROM messages WHERE thread=? AND direction<>'incoming' AND ts>=?
            UNION ALL SELECT 1 FROM direct_pending_messages WHERE peer=? AND stamp>=?
            UNION ALL SELECT 1 FROM messages h WHERE h.thread=? AND h.direction='outgoing' AND h.ts>=?
            AND NOT EXISTS(SELECT 1 FROM sends s WHERE s.thread=h.thread AND s.provider_id=h.id AND s.actor='0')
            LIMIT 1""",(thread,stamp,peer,stamp//1000,thread,after)).fetchone()
        return not blocked

    def reserve_send(self, request, actor, thread, text, proof=None, *, target=None, incoming_only=False,
                     automatic_trigger=None):
        request = str(UUID(request))
        digest = hashlib.sha256(json.dumps([actor,thread,text],ensure_ascii=False).encode()).hexdigest()
        with closing(self.source.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            peer = self.check_route(db, thread, proof)
            if automatic_trigger is not None and (actor!='0' or proof is None or target is not None
                    or request!=self.automatic_request(thread,proof,automatic_trigger)):
                raise ValueError('invalid_automatic_send')
            row = db.execute("SELECT fingerprint,state,provider_id FROM sends WHERE request=?", (request,)).fetchone()
            if row:
                if row['fingerprint'] != digest:
                    raise ValueError('request_changed')
                return False, {'state':row['state'], 'provider_id':row['provider_id']}
            if automatic_trigger is not None:
                if not self._current_automatic_trigger(db,thread,peer,automatic_trigger):
                    return False, {'state':'stale_trigger'}
            if target is not None:
                if not isinstance(target,str) or not 1<=len(target)<=1024:
                    raise ValueError('invalid_message')
                origin = db.execute("SELECT direction,sender FROM messages WHERE thread=? AND id=? AND kind<>'deleted'",
                                    (thread,target)).fetchone()
                if not origin or origin['direction']=='unknown' or (incoming_only and
                        (origin['direction']!='incoming' or origin['sender']!=peer)):
                    raise LookupError('unknown_message')
            incoming = db.execute("""SELECT max(ts) FROM messages
                WHERE thread=? AND direction='incoming' AND sender=?""", (thread, peer)).fetchone()[0]
            if not peer or not incoming or incoming <= (time.time() - 86400) * 1_000_000:
                return False, {'state': 'outside_window'}
            db.execute("INSERT INTO sends VALUES(?,?,?,?,'unknown',NULL)", (request,actor,thread,digest))
            return True, {'recipient':peer}

    def accepted(self, request, thread, message_id, owner, body, *, media=None, reply_to=None):
        now = int(time.time() * 1_000_000)
        with closing(self.source.connect()) as db, db:
            db.execute("INSERT OR IGNORE INTO messages VALUES(?,?,?,'outgoing',?,?,?)",
                       (thread,message_id,owner,'attachment' if media else 'text',body,now))
            if media or reply_to:
                item = {'id':message_id}
                if media:
                    item['attachments'] = [media]
                if reply_to:
                    item['reply_to'] = {'mid':reply_to}
                direct_media.save(db,thread,item)
            db.execute("UPDATE threads SET updated=max(updated,?) WHERE id=?", (now, thread))
            db.execute("UPDATE sends SET state='accepted',provider_id=? WHERE request=? AND thread=?",
                       (message_id, request, thread))

    def rejected(self, request):
        with closing(self.source.connect()) as db, db:
            db.execute("UPDATE sends SET state='rejected' WHERE request=? AND state='unknown'", (request,))

    def action_accepted(self, request):
        with closing(self.source.connect()) as db, db:
            db.execute("UPDATE sends SET state='accepted' WHERE request=? AND state='unknown'",(request,))
