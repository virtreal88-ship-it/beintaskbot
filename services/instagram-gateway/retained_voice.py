"""24-hour, authenticated copies of accepted outgoing Direct audio on the source volume."""
import asyncio
import base64
from contextlib import closing, suppress
import hashlib
import hmac
import json
import os
import sqlite3
import time

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

import direct_media

TTL = 24 * 60 * 60
MAX_BYTES = 128 * direct_media.MIB
MAX_ITEMS = 256
BOUND = ('tenant','source','owner','generation','peer','thread','message','key','request','actor',
         'mime','name','size','expires')


def cipher(source_key):
    material = hmac.digest(base64.urlsafe_b64decode(source_key), b'instagram/direct/outgoing-audio/v1', hashlib.sha256)
    return AESGCM(material)


def provision(db):
    db.execute("""CREATE TABLE IF NOT EXISTS retained_voice(
        tenant TEXT NOT NULL, source TEXT NOT NULL, owner TEXT NOT NULL, generation TEXT NOT NULL,
        peer TEXT NOT NULL, thread TEXT NOT NULL, message TEXT NOT NULL, key TEXT NOT NULL,
        request TEXT NOT NULL UNIQUE, actor TEXT NOT NULL, mime TEXT NOT NULL, name TEXT NOT NULL,
        size INTEGER NOT NULL, expires INTEGER NOT NULL, encrypted BLOB NOT NULL,
        PRIMARY KEY(thread,message,key))""")
    db.execute("CREATE INDEX IF NOT EXISTS accepted_voice_mid ON sends(thread,provider_id) WHERE state='accepted'")
    db.execute("""CREATE VIEW IF NOT EXISTS readable_voice AS SELECT v.* FROM retained_voice v
        JOIN account a ON a.singleton=1 AND a.state='connected' AND a.session IS NOT NULL
            AND (a.tenant,a.source,a.pk)=(v.tenant,v.source,v.owner)
        JOIN threads t ON t.id=v.thread AND t.peer=v.peer
        JOIN verified_participants p ON (p.thread,p.peer)=(v.thread,v.peer)
        JOIN sends s ON (s.request,s.actor,s.thread,s.provider_id)=(v.request,v.actor,v.thread,v.message)
            AND s.state='accepted'
        JOIN messages m ON (m.thread,m.id)=(v.thread,v.message) AND m.direction='outgoing' AND m.kind='attachment'
        WHERE v.expires>unixepoch() AND NOT EXISTS(SELECT 1 FROM conflicting_threads c WHERE c.id=v.thread)
        AND NOT EXISTS(SELECT 1 FROM direct_message_events e WHERE (e.peer,e.mid)=(v.peer,v.message)
            AND e.kind='delete' AND e.actor='operator')
        AND NOT EXISTS(SELECT 1 FROM sends other WHERE (other.thread,other.provider_id)=(v.thread,v.message)
            AND other.state='accepted' AND other.request<>v.request)
        AND NOT EXISTS(SELECT 1 FROM direct_attachments r WHERE (r.thread,r.message)=(v.thread,v.message)
            AND r.kind<>'audio')""")
    # Immediate revocations also apply if the account reconnects before scheduled cleanup.
    for name, event, condition in (
        ('account', """AFTER UPDATE ON account WHEN NEW.state<>'connected' OR NEW.session IS NULL
             OR (NEW.tenant,NEW.source,NEW.pk) IS NOT (OLD.tenant,OLD.source,OLD.pk)""", '1'),
        ('conflict', 'AFTER INSERT ON conflicting_threads', 'thread=NEW.id'),
        ('peer', 'AFTER UPDATE OF peer ON threads WHEN NEW.peer IS NOT OLD.peer', 'thread=OLD.id'),
        ('unverified', 'AFTER DELETE ON verified_participants', 'thread=OLD.thread'),
        ('deletion', """AFTER INSERT ON direct_message_events WHEN NEW.kind='delete' AND NEW.actor='operator'""",
         'peer=NEW.peer AND message=NEW.mid'),
        ('message', """AFTER UPDATE ON messages WHEN NEW.direction<>'outgoing' OR NEW.kind<>'attachment'""",
         'thread=NEW.thread AND message=NEW.id'),
        ('removed', 'AFTER DELETE ON messages', 'thread=OLD.thread AND message=OLD.id'),
        ('receipt', """AFTER UPDATE ON sends WHEN NEW.state<>'accepted' OR NEW.provider_id IS NOT OLD.provider_id
             OR (NEW.actor,NEW.thread) IS NOT (OLD.actor,OLD.thread)""", 'request=OLD.request'),
    ):
        db.execute(f'CREATE TRIGGER IF NOT EXISTS purge_voice_{name} {event} BEGIN DELETE FROM retained_voice WHERE {condition}; END')


def _aad(row):
    return json.dumps([row[field] for field in BOUND], separators=(',',':')).encode()


def remember(inbox, request, actor, thread, message, proof, media, blob):
    if not proof or media['mime_type'] not in direct_media.FORMATS['audio']:
        return
    key, _, name, size, _ = direct_media.attachment(media, 0)
    if size != len(blob) or not 0 < size <= direct_media.media_limits('audio'):
        return
    source = inbox.source
    with closing(source.connect()) as db, db:
        db.execute('BEGIN IMMEDIATE')
        inbox.check_route(db, thread, proof)
        identity = inbox.account_identity(db)
        row = dict(tenant=source.scope[0],source=source.scope[1],owner=identity['account_id'],
                   generation=proof['generation'],peer=proof['peer'],thread=thread,message=message,key=key,
                   request=request,actor=actor,mime=media['mime_type'],name=name,size=size,
                   expires=int(time.time())+TTL)
        nonce = os.urandom(12)
        encrypted = nonce + source.voice_cipher.encrypt(nonce,blob,_aad(row))
        db.execute(f"INSERT INTO retained_voice ({','.join(BOUND)},encrypted) VALUES ({','.join('?' for _ in BOUND)},?)",
                   (*[row[field] for field in BOUND],encrypted))
        if not db.execute('SELECT 1 FROM readable_voice WHERE request=?',(request,)).fetchone():
            raise ValueError('unconfirmed_audio')
        db.execute("""DELETE FROM retained_voice WHERE expires<=unixepoch() OR request IN (
            SELECT request FROM (SELECT request,SUM(length(encrypted)) OVER w AS total,ROW_NUMBER() OVER w AS position
                FROM retained_voice WINDOW w AS (ORDER BY expires DESC,rowid DESC))
            WHERE total>? OR position>?)""",(MAX_BYTES,MAX_ITEMS))


def _find(db, thread, message, key, proof, fields):
    return db.execute(f'SELECT {fields} FROM readable_voice WHERE thread=? AND message=? AND key=? AND generation=? AND peer=?',
                      (thread,message,key,proof['generation'],proof['peer'])).fetchone()


def available(db, thread, message, key, proof):
    return _find(db,thread,message,key,proof,'1') is not None


def get(inbox, thread, message, key, proof):
    with closing(inbox.source.connect()) as db:
        inbox.check_route(db,thread,proof)
        row = _find(db,thread,message,key,proof,'*')
        if not row:
            raise LookupError('voice_unavailable')
        encrypted = row['encrypted']
        try:
            blob = inbox.source.voice_cipher.decrypt(encrypted[:12],encrypted[12:],_aad(row))
        except (ValueError, InvalidTag):
            raise LookupError('voice_unavailable') from None
        if len(blob)!=row['size'] or direct_media.verify_bytes(blob,row['mime'])!='audio':
            raise LookupError('voice_unavailable')
        return blob,row['mime']


def decorate(db, thread, messages):
    by_id = {m['id']:m for m in messages if m['direction']=='outgoing' and m['kind']=='attachment'}
    if by_id:
        placeholders = ','.join('?' for _ in by_id)
        for row in db.execute(f"""SELECT message,key,name,size FROM readable_voice
                WHERE thread=? AND message IN ({placeholders})""", (thread,*by_id)):
            items = by_id[row['message']].setdefault('attachments',[])
            same = next((a for a in items if a['key']==row['key']),None)
            if same is not None:
                same['available'] = True
            elif not any(a['kind']=='audio' and a['available'] for a in items):
                items.append({'key':row['key'],'kind':'audio','name':row['name'],'size':row['size'],'available':True})
    return messages


def prune(source, *, disabled=False):
    with closing(source.connect()) as db, db:
        if disabled:
            db.execute('DELETE FROM retained_voice')
        else:
            db.execute('DELETE FROM retained_voice WHERE request NOT IN (SELECT request FROM readable_voice)')


def cleanup(provider):
    async def context(app):
        async def run():
            while True:
                with suppress(sqlite3.Error):
                    await asyncio.to_thread(prune,provider.source,disabled=not provider.enabled)
                await asyncio.sleep(60)
        task = asyncio.create_task(run())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
    return context
