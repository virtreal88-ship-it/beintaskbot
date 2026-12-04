"""Phone details explicitly provided by the proven peer, never account identity."""
import re
from contextlib import closing


LABEL = re.compile(r'\b(?:мой номер|номер телефона|телефон\w*|тел|my number|phone(?: number)?|mobile|'
                   r'(?:telefon )?nömrəm|(?:telefon )?nomrem|əlaqə nömrəsi|nömrə|telefon)\b[\s:.,–—-]*$', re.I)
JOIN = re.compile(r'\s*(?:(?:или|и|or|and|və|yaxud)\s+|[,;/|]\s*)',re.I)
PHONE = re.compile(r'(?<![\w+])(?:\+[1-9](?:[ ().-]?[0-9]){6,14}|(?:0|994)[1-9](?:[ ().-]?[0-9]){8})(?![\w0-9]|[ ().-]*[0-9])')


def canonical(value):
    if not isinstance(value, str) or not re.fullmatch(r'[+0-9 ().-]{7,35}', value):
        return None
    digits = re.sub('[^0-9]', '', value)
    if value.startswith('+') and re.fullmatch(r'[1-9][0-9]{6,14}', digits):
        return '+' + digits
    if re.fullmatch(r'0[1-9][0-9]{8}', digits):
        return '+994' + digits[1:]
    if re.fullmatch(r'994[1-9][0-9]{8}', digits):
        return '+' + digits
    return None


def candidates(body):
    if not isinstance(body, str) or len(body) > 12000:
        return []
    text = body.strip()
    hits = list(PHONE.finditer(text))
    standalone = re.fullmatch(r'[\s,;/|]*', PHONE.sub('', text))
    numbers = []
    previous = None
    for hit in hits:
        prefix = text[:hit.start()]
        if (standalone or LABEL.search(prefix) or previous is not None and JOIN.fullmatch(text[previous:hit.start()])):
            phone = canonical(hit.group())
            if phone and phone not in numbers:
                numbers.append(phone)
            previous = hit.end()
        else:
            previous = None
    return numbers


def install(db):
    """An ordinary SQLite dirty queue also notices writes from an older gateway after rollback."""
    if not db.in_transaction:
        db.execute('BEGIN IMMEDIATE')
    exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='phone_pending'").fetchone()
    db.execute('CREATE TABLE IF NOT EXISTS phone_pending(thread TEXT,id TEXT,PRIMARY KEY(thread,id))')
    db.execute('CREATE TABLE IF NOT EXISTS phone_sources(thread TEXT,id TEXT,phone TEXT,PRIMARY KEY(thread,id,phone))')
    # An outer UPSERT can override INSERT OR IGNORE in its triggers. Keep the original
    # trigger names so an older binary can safely reopen this migrated database.
    for name in ('phone_insert','phone_change'):
        old=db.execute("SELECT sql FROM sqlite_master WHERE type='trigger' AND name=?",(name,)).fetchone()
        if old and 'INSERT OR IGNORE' in old[0].upper():
            db.execute('DROP TRIGGER '+name)
    db.execute("""CREATE TRIGGER IF NOT EXISTS phone_insert AFTER INSERT ON messages
        WHEN NEW.direction='incoming' AND NEW.kind='text' BEGIN
        INSERT INTO phone_pending SELECT NEW.thread,NEW.id WHERE NOT EXISTS
          (SELECT 1 FROM phone_pending WHERE thread=NEW.thread AND id=NEW.id); END""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS phone_change AFTER UPDATE ON messages
        WHEN OLD.body IS NOT NEW.body OR OLD.direction IS NOT NEW.direction OR OLD.kind IS NOT NEW.kind
          OR OLD.sender IS NOT NEW.sender BEGIN
        INSERT INTO phone_pending SELECT NEW.thread,NEW.id WHERE NOT EXISTS
          (SELECT 1 FROM phone_pending WHERE thread=NEW.thread AND id=NEW.id); END""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS phone_delete AFTER DELETE ON messages BEGIN
        DELETE FROM phone_pending WHERE thread=OLD.thread AND id=OLD.id;
        DELETE FROM phone_sources WHERE thread=OLD.thread AND id=OLD.id; END""")
    if not exists:
        db.execute("""INSERT OR IGNORE INTO phone_pending SELECT thread,id FROM messages
            WHERE direction='incoming' AND kind='text'""")


def index_pending(db, thread):
    dirty = db.execute("""SELECT p.id,m.body,m.direction,m.kind FROM phone_pending p
        LEFT JOIN messages m ON (m.thread,m.id)=(p.thread,p.id) WHERE p.thread=?""",(thread,)).fetchall()
    for row in dirty:
        db.execute('DELETE FROM phone_sources WHERE thread=? AND id=?',(thread,row['id']))
        if row['direction']=='incoming' and row['kind']=='text':
            db.executemany('INSERT INTO phone_sources VALUES(?,?,?)',
                           [(thread,row['id'],number) for number in candidates(row['body'])])
        db.execute('DELETE FROM phone_pending WHERE thread=? AND id=?',(thread,row['id']))


def evidence(source, thread):
    with closing(source.connect()) as db, db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute("""SELECT a.pk,t.peer FROM threads t CROSS JOIN account a
            WHERE t.id=? AND a.singleton=1 AND a.state='connected' AND t.peer IS NOT NULL
              AND NOT EXISTS (SELECT 1 FROM conflicting_threads c WHERE c.id=t.id)""", (thread,)).fetchone()
        if not row:
            raise LookupError('thread_unavailable')
        index_pending(db,thread)
        found = db.execute("""SELECT phone,id FROM (
            SELECT p.phone,p.id,m.ts,row_number() OVER(PARTITION BY p.phone ORDER BY m.ts,p.id) AS first
            FROM phone_sources p JOIN messages m ON (m.thread,m.id)=(p.thread,p.id)
            WHERE p.thread=? AND m.sender=? AND m.direction='incoming' AND m.kind='text')
            WHERE first=1 ORDER BY ts,id,phone LIMIT 26""",(thread,row['peer'])).fetchall()
        return {'account_id':row['pk'], 'thread':thread, 'peer':row['peer'],
                'truncated':len(found)>25, 'phones':[
                    {'phone':item['phone'], 'message_id':item['id']} for item in found[:25]]}
