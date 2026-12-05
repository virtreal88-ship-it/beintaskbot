"""Witnessed TikTok Direct episode boundaries. No inferred historical receipts."""
import math
import time
from contextlib import closing
from datetime import datetime,timedelta,timezone
from journal import Conflict,identifier


class TrainingHistoryPending(Conflict):
    pass


def install(db):
    db.execute("""CREATE TABLE IF NOT EXISTS training_heads(
      tenant TEXT,account TEXT,thread TEXT,generation TEXT NOT NULL,peer TEXT NOT NULL,
      message TEXT NOT NULL,position REAL NOT NULL,checked_from_us INTEGER NOT NULL,
      PRIMARY KEY(tenant,account,thread))""")
    db.execute("""CREATE TABLE IF NOT EXISTS training_seen(
      tenant TEXT,account TEXT,thread TEXT,generation TEXT NOT NULL,message TEXT,
      first_seen_us INTEGER NOT NULL,sent_us INTEGER NOT NULL,PRIMARY KEY(tenant,account,thread,generation,message))""")
    db.execute("""CREATE TABLE IF NOT EXISTS training_acceptances(
      tenant TEXT,account TEXT,thread TEXT,generation TEXT NOT NULL,peer TEXT NOT NULL,
      revision INTEGER NOT NULL,operator TEXT NOT NULL,accepted_us INTEGER NOT NULL,
      message TEXT NOT NULL,position REAL NOT NULL,
      PRIMARY KEY(tenant,account,thread,generation,revision))""")


def _current(db,scope):
    row=db.execute("""SELECT g.generation,p.peer FROM account_generations g JOIN thread_peers p
      USING(tenant,account) WHERE p.tenant=? AND p.account=? AND p.thread=?""",scope).fetchone()
    return (row['generation'],row['peer']) if row else None


def record_page(db,scope,*,previous,peer,started_us,head,position,new,first_seen_us):
    """Only an authoritative overlapping browser capture advances this proof."""
    if (not previous or not peer or type(started_us) is not int or not 0<started_us<=first_seen_us
            or first_seen_us-started_us>120_000_000):
        return
    current=_current(db,scope)
    if not current or current[1]!=peer:
        return
    generation,_=current
    db.execute("""INSERT INTO training_heads VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(tenant,account,thread)
         DO UPDATE SET generation=excluded.generation,peer=excluded.peer,message=excluded.message,
          position=excluded.position,checked_from_us=excluded.checked_from_us
         WHERE training_heads.generation<>excluded.generation OR training_heads.checked_from_us<=excluded.checked_from_us""",
         (*scope,generation,peer,head,position,started_us))
    witnessed=[]
    for row in new:
        try:
            stamp=datetime.fromisoformat(row['stamp'].replace('Z','+00:00'))
            if stamp.tzinfo is None:
                continue
            sent_us=(stamp-datetime(1970,1,1,tzinfo=timezone.utc))//timedelta(microseconds=1)
        except (AttributeError,KeyError,TypeError,ValueError):
            continue
        if 1451606400_000000<=sent_us<=first_seen_us:
            witnessed.append((*scope,generation,row['id'],first_seen_us,sent_us))
    db.executemany("INSERT OR IGNORE INTO training_seen VALUES(?,?,?,?,?,?,?)",witnessed)


def capture_acceptance(db,scope,actor,revision):
    now=time.time_ns()//1000
    current=_current(db,scope)
    if not current:
        return
    gen,peer=current
    head=db.execute("""SELECT h.* FROM training_heads h JOIN checkpoints c USING(tenant,account,thread,message)
      JOIN inbox_activity a USING(tenant,account,thread)
      WHERE (h.tenant,h.account,h.thread)=(?,?,?) AND h.generation=? AND h.peer=?
        AND a.pending_since IS NULL AND a.failures=0""",(*scope,gen,peer)).fetchone()
    if not head or not 0<=now-head['checked_from_us']<=120_000_000:
        return
    db.execute("INSERT OR IGNORE INTO training_acceptances VALUES(?,?,?,?,?,?,?,?,?,?)",
               (*scope,gen,peer,revision,actor,now,head['message'],head['position']))


def accepted_route(journal,tenant,account,thread,actor):
    """Read an exact current witnessed assignment context without transcript."""
    scope=(tenant,account,identifier(thread))
    with closing(journal.connection()) as db:
        db.execute('BEGIN')
        journal.active(db,tenant,account)
        current=_current(db,scope)
        if not current:
            raise LookupError('No verified thread')
        generation,peer=current
        row=db.execute("""SELECT a.revision,a.accepted_us FROM training_acceptances a JOIN dialog_work w
          USING(tenant,account,thread,revision)
          WHERE (a.tenant,a.account,a.thread)=(?,?,?) AND a.generation=? AND a.peer=?
            AND w.state='accepted' AND w.operator=? AND a.operator=w.operator""",
          (*scope,generation,peer,actor)).fetchone()
        if not row:
            raise LookupError('No witnessed employee acceptance')
        return {'thread':thread,'generation':generation,'peer':peer,
                'work_revision':row['revision'],'accepted_us':row['accepted_us']}


def read(journal,tenant,account,thread,actor,cutoff_us):
    """Return one exact private episode, or fail without returning partial text."""
    scope=(tenant,account,identifier(thread))
    now=time.time_ns()//1000
    if type(cutoff_us) is not int or not 0<cutoff_us<=now:
        raise ValueError('Invalid submission time')
    with closing(journal.connection()) as db:
        db.execute('BEGIN')
        journal.active(db,tenant,account)
        current=_current(db,scope)
        if not current:
            raise LookupError('No verified thread')
        gen,peer=current
        accepted=db.execute("""SELECT a.* FROM training_acceptances a JOIN dialog_work w
          USING(tenant,account,thread,revision)
          WHERE (a.tenant,a.account,a.thread)=(?,?,?) AND a.generation=? AND a.peer=?
            AND w.state='accepted' AND w.operator=? AND a.operator=w.operator""",(*scope,gen,peer,actor)).fetchone()
        if not accepted or accepted['accepted_us']>=cutoff_us:
            raise LookupError('No witnessed employee acceptance')
        head=db.execute("""SELECT h.* FROM training_heads h JOIN checkpoints c USING(tenant,account,thread,message)
          JOIN inbox_activity a USING(tenant,account,thread) WHERE (h.tenant,h.account,h.thread)=(?,?,?)
            AND h.generation=? AND h.peer=? AND a.pending_since IS NULL AND a.failures=0""",
            (*scope,gen,peer)).fetchone()
        if (not head or not cutoff_us<=head['checked_from_us']<=now or head['position']<accepted['position']
                or now-head['checked_from_us']>300_000_000):
            raise TrainingHistoryPending('Training head not witnessed')
        lower=db.execute("""SELECT message FROM messages WHERE (tenant,account,thread)=(?,?,?) AND position=?""",
                         (*scope,accepted['position'])).fetchall()
        if len(lower)!=1 or lower[0]['message']!=accepted['message']:
            raise Conflict('Training lower boundary changed')
        rows=db.execute("""SELECT m.message,m.body,m.sent_at,m.outgoing,m.sender,x.first_seen_us,x.sent_us,
              EXISTS(SELECT 1 FROM message_media p WHERE (p.tenant,p.account,p.thread,p.message)
                =(m.tenant,m.account,m.thread,m.message)) AS media
              FROM messages m LEFT JOIN training_seen x
                ON (m.tenant,m.account,m.thread,m.message)=(x.tenant,x.account,x.thread,x.message) AND x.generation=?
              WHERE (m.tenant,m.account,m.thread)=(?,?,?) AND m.position>? AND m.position<=?
              ORDER BY position LIMIT 81""",(gen,*scope,accepted['position'],head['position'])).fetchall()
        if len(rows)>80:
            raise Conflict('Training window too large')
        result=[]
        prior=accepted['accepted_us']
        for row in rows:
            stamp,seen=row['sent_at'],row['first_seen_us']
            if type(stamp) not in (int,float) or not math.isfinite(stamp) or not seen or not row['sent_us']:
                raise Conflict('Unwitnessed history entry')
            at=row['sent_us']
            if abs(int(stamp*1_000_000)-at)>1:
                raise Conflict('History clock mismatch')
            if at>cutoff_us:
                if seen<at:
                    raise Conflict('History clock mismatch')
                continue
            if (not accepted['accepted_us']<at<=seen<=cutoff_us or at<prior or row['media']
                    or not row['body'].strip() or not row['outgoing'] and row['sender']!=peer):
                raise Conflict('Unverified training row')
            prior=at
            result.append({'id':row['message'],'role':'unverified' if row['outgoing'] else 'customer',
                           'body':row['body'],'ts':at,'first_seen_us':seen})
        if not any(row['role']=='customer' for row in result):
            raise LookupError('No verified customer content')
        return {'thread':thread,'peer':peer,'generation':gen,'operator':actor,'revision':accepted['revision'],
                'accepted_us':accepted['accepted_us'],'cutoff_us':cutoff_us,'messages':result}
