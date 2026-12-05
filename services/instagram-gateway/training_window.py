"""Private, bounded extraction from the durable, verified Direct archive."""
from contextlib import closing
import hashlib
import json
import re
import time
from aiohttp import web


MAX_MESSAGES = 100
MAX_BYTES = 64_000
MAX_WINDOW_US = 30 * 24 * 3600 * 1_000_000


def now_us():
    return time.time_ns() // 1000


def provision(db):
    db.execute("""CREATE TABLE IF NOT EXISTS direct_training_epoch (
        singleton INTEGER PRIMARY KEY CHECK(singleton=1), installed_us INTEGER NOT NULL)""")
    db.execute("INSERT OR IGNORE INTO direct_training_epoch VALUES(1,?)", (now_us(),))
    db.execute("""CREATE TRIGGER IF NOT EXISTS direct_training_reconnected
        AFTER UPDATE OF state,pk ON account WHEN NEW.state='connected'
          AND (OLD.state IS NOT NEW.state OR OLD.pk IS NOT NEW.pk)
        BEGIN
            UPDATE direct_training_epoch SET installed_us =
                CAST((julianday('now') - 2440587.5) * 86400000 AS INTEGER) * 1000 + 2000;
        END""")
    db.execute("""CREATE TABLE IF NOT EXISTS direct_training_observations (
        thread TEXT NOT NULL, mid TEXT NOT NULL, observed_us INTEGER, verified INTEGER NOT NULL, local_ack_us INTEGER,
        provider_quantum_us INTEGER NOT NULL DEFAULT 0, altered INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY(thread,mid))""")
    # A changed message cannot be replayed as the original snapshot. Never keep
    # previous content here. No-op provider refreshes do not invalidate evidence.
    db.execute("""CREATE TRIGGER IF NOT EXISTS direct_training_altered
        AFTER UPDATE OF sender,direction,kind,body,ts ON messages
        WHEN OLD.sender IS NOT NEW.sender OR OLD.direction IS NOT NEW.direction
          OR OLD.kind IS NOT NEW.kind OR OLD.body IS NOT NEW.body OR OLD.ts IS NOT NEW.ts
        BEGIN
            UPDATE direct_training_observations SET altered=1
            WHERE thread=NEW.thread AND mid=NEW.id AND verified=1;
        END""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS direct_training_deleted
        AFTER DELETE ON messages BEGIN
            UPDATE direct_training_observations SET altered=1
            WHERE thread=OLD.thread AND mid=OLD.id;
        END""")


def capture(db, thread, mid):
    """Called before upsert; pre-feature rows must never get inferred observations."""
    db.execute("""INSERT OR IGNORE INTO direct_training_observations
        (thread,mid,verified)
        SELECT ?,?,0 WHERE NOT EXISTS(SELECT 1 FROM messages WHERE thread=? AND id=?)""",
        (thread, mid, thread, mid))


def verify(db, thread, mid, quantum_us):
    pending = db.execute("""UPDATE direct_training_observations SET verified=1,provider_quantum_us=?
        WHERE thread=? AND mid=? AND verified=0""", (quantum_us, thread, mid)).rowcount
    return bool(pending)


def finalize(source, rows):
    if rows:
        with closing(source.connect()) as db, db:
            # Sample after the transcript committed, so a delayed commit cannot
            # give a message a false pre-cutoff observation.
            observed = now_us()
            db.executemany("""UPDATE direct_training_observations SET observed_us=?
                WHERE thread=? AND mid=? AND verified=1 AND observed_us IS NULL""",
                ((observed, thread, mid) for thread, mid in rows))


def timestamp_quantum(value):
    if isinstance(value, str) and not value.isdecimal() and re.search(r':\d{2}\.\d+', value):
        digits = re.search(r':\d{2}\.(\d+)', value)[1]
        return 10 ** max(0, 6 - len(digits))
    if isinstance(value, float) and not value.is_integer():
        return 1000  # Signed Meta webhook timestamps are integer milliseconds.
    return 1_000_000  # Graph commonly supplies whole-second timestamps.



def _source_role(db, thread, row, accepted, cutoff):
    if row['direction'] == 'incoming':
        return 'customer'
    # Account-side text can come from the Meta inbox, an agent, or a staff
    # member. Direction alone is not evidence of a human taking an action.
    ack=row['local_ack_us']
    if ack is None or not accepted < ack <= cutoff:
        return 'unverified'
    receipts=db.execute("""SELECT actor,fingerprint FROM sends
        WHERE thread=? AND provider_id=? AND state='accepted' LIMIT 2""",
        (thread,row['id'])).fetchall()
    if len(receipts)!=1:
        return 'unverified'
    actor=receipts[0]['actor']
    if not isinstance(actor,str) or not re.fullmatch(r'0|[1-9][0-9]{0,18}',actor):
        return 'unverified'
    fingerprint=hashlib.sha256(json.dumps([actor,thread,row['body']],ensure_ascii=False).encode()).hexdigest()
    if fingerprint!=receipts[0]['fingerprint']:
        return 'unverified'
    return 'ai' if actor=='0' else 'operator'


def read(inbox, thread, proof, accepted, cutoff):
    now = now_us()
    if not 0 < accepted < cutoff <= now or cutoff - accepted > MAX_WINDOW_US:
        raise ValueError('invalid_training_window')
    with closing(inbox.source.connect()) as db:
        db.execute('BEGIN')
        peer = inbox.check_route(db, thread, proof)
        account = inbox.account_identity(db)
        epoch = db.execute("SELECT installed_us FROM direct_training_epoch").fetchone()[0]
        if accepted <= epoch:
            raise RuntimeError('training_window_incomplete')
        # An unresolved signed arrival may belong to this exact dialog. Stay
        # conservative across the same peer, but never return unrelated content.
        if db.execute("""SELECT 1 FROM direct_pending_messages WHERE peer=? AND stamp BETWEEN ? AND ? LIMIT 1""",
                      (peer, accepted // 1000, cutoff // 1000)).fetchone():
            raise RuntimeError('training_window_incomplete')
        # Include ambiguous lower-edge provider timestamps in the check; do not
        # silently guess whether events in a rounded second followed acceptance.
        rows = db.execute("""SELECT m.id,m.direction,m.sender,m.ts,m.kind,m.body,
                o.observed_us,o.verified,o.provider_quantum_us,o.altered,o.local_ack_us,
                EXISTS(SELECT 1 FROM direct_attachments a WHERE a.thread=m.thread AND a.message=m.id) AS has_attachment
            FROM messages m LEFT JOIN direct_training_observations o ON o.thread=m.thread AND o.mid=m.id
            WHERE m.thread=? AND m.ts>? AND m.ts<=? ORDER BY m.ts,m.id LIMIT ?""",
            (thread, accepted - 1_000_000, cutoff, MAX_MESSAGES + 1)).fetchall()
        if len(rows) > MAX_MESSAGES:
            raise RuntimeError('training_window_incomplete')
        if db.execute("""SELECT 1 FROM direct_training_observations o
            WHERE o.thread=? AND o.altered=1 AND o.observed_us BETWEEN ? AND ?
              AND NOT EXISTS(SELECT 1 FROM messages m WHERE m.thread=o.thread AND m.id=o.mid)
            LIMIT 1""", (thread, accepted, cutoff)).fetchone():
            raise RuntimeError('training_window_incomplete')
        messages = []
        size = 0
        for r in rows:
            # Older backfills are not training evidence even if first read now.
            if r['ts'] + (r['provider_quantum_us'] or 1_000_000) <= accepted:
                continue
            seen = r['observed_us']
            if not r['verified'] or seen is None:
                raise RuntimeError('training_window_incomplete')
            # Already observed at acceptance cannot have been added afterwards;
            # later backfills did not form part of the durable click snapshot.
            if seen <= accepted or seen > cutoff:
                if r['local_ack_us'] is not None and accepted < r['local_ack_us'] <= cutoff:
                    raise RuntimeError('training_window_incomplete')
                continue
            if (r['ts'] <= accepted or r['ts'] + r['provider_quantum_us'] - 1 > cutoff
                    or r['ts'] > seen or r['altered'] or r['kind'] != 'text' or r['has_attachment']
                    or not (r['direction'] == 'incoming' and r['sender'] == peer
                            or r['direction'] == 'outgoing' and r['sender'] and r['sender'] != peer)
                    or not isinstance(r['body'], str) or not r['body'].strip()):
                raise RuntimeError('training_window_incomplete')
            size += len(r['body'].encode())
            if size > MAX_BYTES:
                raise RuntimeError('training_window_incomplete')
            messages.append({'id':r['id'], 'direction':r['direction'], 'ts':r['ts'],
                             'first_seen_us':seen, 'body':r['body'],
                             'role':_source_role(db,thread,r,accepted,cutoff)})
        return {'provider':'instagram', 'account_id':account['account_id'], **proof, 'thread':thread,
                'accepted_us':accepted, 'cutoff_us':cutoff, 'messages':messages}


def handler(direct):
    async def serve(request):
        import asyncio
        # Company and source are enforced by create_app private middleware.
        if request.headers.get('X-Operator-Id') != '0':
            raise web.HTTPForbidden()
        fields = {'thread', 'peer', 'generation', 'accepted_us', 'cutoff_us'}
        query = request.query
        if set(query) != fields or len(query) != len(fields):
            raise web.HTTPBadRequest()
        thread, peer, generation = (query[k] for k in ('thread', 'peer', 'generation'))
        if (not 1 <= len(thread) <= 512 or any(ord(c)<33 for c in thread)
                or not re.fullmatch(r'[0-9]{1,32}', peer) or not re.fullmatch(r'[0-9a-f]{32}', generation)
                or any(not re.fullmatch(r'[0-9]{1,17}', query[k]) for k in ('accepted_us', 'cutoff_us'))):
            raise web.HTTPBadRequest()
        try:
            if not direct.provider.enabled:
                raise LookupError('account_unavailable')
            payload = await asyncio.to_thread(read, direct.inbox, thread,
                {'peer':peer, 'generation':generation}, int(query['accepted_us']), int(query['cutoff_us']))
        except ValueError:
            raise web.HTTPBadRequest() from None
        except LookupError:
            raise web.HTTPNotFound() from None
        except RuntimeError:
            raise web.HTTPConflict() from None
        return web.json_response(payload, headers={'Cache-Control':'no-store'})
    return serve
