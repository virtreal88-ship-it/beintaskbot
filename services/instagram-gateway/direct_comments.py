"""Public Instagram comments and moderation receipts for the pinned account."""
import hashlib
import json
import re
import time
from http.client import HTTPException
from contextlib import closing
from datetime import datetime
from uuid import UUID

from graph import GraphError


ID=re.compile(r'[1-9][0-9]{0,31}')
FIELDS='id,text,timestamp,from,hidden,parent_id'
TYPES={'FEED','REELS','STORY','LIVE','AD'}


def install(db):
    for sql in (
        """CREATE TABLE IF NOT EXISTS ig_comment_media(owner TEXT,id TEXT,kind TEXT,permalink TEXT,
            caption TEXT,cursor TEXT,refreshed INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(owner,id))""",
        """CREATE TABLE IF NOT EXISTS ig_comments(owner TEXT,id TEXT,media TEXT NOT NULL,parent TEXT,
            peer TEXT,username TEXT,body TEXT,created INTEGER NOT NULL DEFAULT 0,hidden INTEGER,
            deleted INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(owner,id))""",
        "CREATE INDEX IF NOT EXISTS ig_comments_feed ON ig_comments(owner,deleted,created DESC,id DESC)",
        """CREATE TABLE IF NOT EXISTS ig_comment_ops(owner TEXT,request TEXT,actor TEXT,comment TEXT,action TEXT,
            digest TEXT,state TEXT,receipt TEXT,created INTEGER NOT NULL,PRIMARY KEY(owner,request))""",
        """CREATE UNIQUE INDEX IF NOT EXISTS ig_comment_private_once ON ig_comment_ops(owner,comment)
           WHERE action='private_reply' AND state IN ('accepted','unknown')""",
        """CREATE TABLE IF NOT EXISTS ig_comment_sync(owner TEXT PRIMARY KEY,media_after TEXT,media_refresh INTEGER DEFAULT 0,
           status TEXT DEFAULT 'pending',retry_at INTEGER DEFAULT 0)""",
        """CREATE TABLE IF NOT EXISTS ig_comment_detail_checks(owner TEXT,id TEXT,checked INTEGER NOT NULL,
           PRIMARY KEY(owner,id))""",
        """CREATE TABLE IF NOT EXISTS ig_comment_arrivals(seq INTEGER PRIMARY KEY AUTOINCREMENT,
           owner TEXT NOT NULL,comment TEXT NOT NULL,UNIQUE(owner,comment))""",
        """CREATE TABLE IF NOT EXISTS ig_comment_ai_arrivals(seq INTEGER PRIMARY KEY AUTOINCREMENT,
           owner TEXT NOT NULL,generation TEXT NOT NULL,media TEXT NOT NULL,comment TEXT NOT NULL,
           posted INTEGER NOT NULL,observed INTEGER NOT NULL,UNIQUE(owner,generation,comment))""",
        """CREATE INDEX IF NOT EXISTS ig_comment_ai_arrival_route
           ON ig_comment_ai_arrivals(owner,generation,seq)""",
        """CREATE TABLE IF NOT EXISTS ig_comment_reads(owner TEXT,actor TEXT,through INTEGER NOT NULL,
           PRIMARY KEY(owner,actor))""",
    ):
        db.execute(sql)
    if not any(row['name']=='generation' for row in db.execute('PRAGMA table_info(ig_comment_ops)')):
        db.execute('ALTER TABLE ig_comment_ops ADD COLUMN generation TEXT')
    if not any(row['name']=='ai' for row in db.execute('PRAGMA table_info(ig_comment_ops)')):
        db.execute('ALTER TABLE ig_comment_ops ADD COLUMN ai INTEGER NOT NULL DEFAULT 0')
    if not any(row['name']=='ai_generation' for row in db.execute('PRAGMA table_info(ig_comment_ops)')):
        db.execute('ALTER TABLE ig_comment_ops ADD COLUMN ai_generation TEXT')


def ident(value):
    value=str(value or '')
    return value if ID.fullmatch(value) else None


def timestamp(value):
    if isinstance(value,str):
        try:
            date=datetime.fromisoformat(value)
            if date.tzinfo:return int(date.timestamp())
        except (ValueError,OverflowError):pass
    return 0


def media(db,owner,item):
    key=ident(item.get('id'))
    if not key:return
    kind=item.get('media_product_type')
    link=item.get('permalink')
    if not isinstance(link,str) or not re.fullmatch(r'https://(?:www\.)?instagram\.com/(?:p|reel|tv)/[A-Za-z0-9_-]+/?',link):
        link=None
    if not kind and link:
        kind='REELS' if '/reel/' in link else 'FEED'
    caption=item.get('caption')
    db.execute("""INSERT INTO ig_comment_media(owner,id,kind,permalink,caption) VALUES(?,?,?,?,?)
        ON CONFLICT(owner,id) DO UPDATE SET kind=CASE WHEN ig_comment_media.kind='LIVE' THEN 'LIVE'
        ELSE coalesce(excluded.kind,ig_comment_media.kind) END,
        permalink=coalesce(excluded.permalink,ig_comment_media.permalink),caption=coalesce(excluded.caption,ig_comment_media.caption)""",
        (owner,key,kind if kind in TYPES else None,link,caption[:240] if isinstance(caption,str) else None))


def save(db,owner,media_id,item):
    key=ident(item.get('id'))
    if not key:return
    author=item.get('from') or {}
    if not isinstance(author,dict):return
    name=author.get('username')
    text=item.get('text')
    hidden=item.get('hidden')
    db.execute("""INSERT INTO ig_comments(owner,id,media,parent,peer,username,body,created,hidden)
        VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(owner,id) DO UPDATE SET
        username=coalesce(excluded.username,ig_comments.username),peer=coalesce(excluded.peer,ig_comments.peer),
        body=coalesce(excluded.body,ig_comments.body),created=max(excluded.created,ig_comments.created),
        hidden=coalesce(excluded.hidden,ig_comments.hidden)
        WHERE ig_comments.media=excluded.media AND (ig_comments.peer IS NULL OR excluded.peer IS NULL OR ig_comments.peer=excluded.peer)""",
        (owner,key,media_id,ident(item.get('parent_id')),ident(author.get('id')),
         name[:100] if isinstance(name,str) else None,text[:10000] if isinstance(text,str) else None,
         timestamp(item.get('timestamp')),hidden if type(hidden) is bool else None))
    db.execute("""INSERT OR IGNORE INTO ig_comment_arrivals(owner,comment)
        SELECT owner,id FROM ig_comments WHERE owner=? AND id=? AND coalesce(peer,'')<>owner AND deleted=0""",(owner,key))


def ingest_changes(db,owner,changes,*,signed_identity=None,scoped_owner=None):
    """Only call after webhook signature and entry owner have been verified."""
    if not isinstance(changes,list) or not ident(owner):return
    if signed_identity and signed_identity['account_id']==owner:
        db.execute("""DELETE FROM ig_comment_ai_arrivals WHERE seq IN (
            SELECT seq FROM ig_comment_ai_arrivals WHERE owner=? AND observed<? ORDER BY seq LIMIT 100)""",
            (owner,int(time.time())-172800))
    for change in changes:
        if not isinstance(change,dict) or change.get('field') not in ('comments','live_comments'):continue
        item=change.get('value')
        if not isinstance(item,dict) or not isinstance(item.get('media'),dict):continue
        post=item['media'];key=ident(post.get('id'))
        if not key:continue
        media(db,owner,{**post,**({'media_product_type':'LIVE'} if change['field']=='live_comments' else {})})
        comment=ident(item.get('id'))
        # Only a first witnessed, authenticated arrival can start AI work;
        # an inbox crawl, edit, delayed replay or imported row cannot.
        first=bool(signed_identity and signed_identity['account_id']==owner and comment
                   and not db.execute('SELECT 1 FROM ig_comments WHERE owner=? AND id=?',(owner,comment)).fetchone())
        save(db,owner,key,item)
        if first and change['field']=='comments':
            now=int(time.time())
            db.execute("""INSERT OR IGNORE INTO ig_comment_ai_arrivals(owner,generation,media,comment,posted,observed)
                SELECT c.owner,?,c.media,c.id,c.created,? FROM ig_comments c WHERE c.owner=? AND c.id=? AND c.media=?
                AND c.deleted=0 AND coalesce(c.hidden,0)=0 AND c.parent IS NULL AND c.peer IS NOT NULL
                AND c.peer NOT IN (?,?) AND length(trim(c.body)) BETWEEN 1 AND 6000 AND c.created BETWEEN ? AND ?""",
                (signed_identity['generation'],now,owner,comment,key,owner,scoped_owner or owner,now-3600,now))


def ai_identity(db,direct):
    """A comment-only epoch rotates on reconnect without invalidating Direct."""
    identity=direct.inbox.account_identity(db)
    row=db.execute("SELECT comment_epoch FROM account WHERE singleton=1 AND state='connected'").fetchone()
    if not row or not isinstance(row['comment_epoch'],str) or not re.fullmatch(r'[a-f0-9]{32}',row['comment_epoch']):
        raise LookupError('account_changed')
    return {**identity,'generation':row['comment_epoch']}


def ai_feed(direct, generation, after, activated):
    """Read bounded event references, never transcript or customer identity."""
    if (type(after) is not int or not 0<=after<2**63 or type(activated) is not int or not 0<activated<2**63):
        raise ValueError('invalid_comment_cursor')
    with closing(direct.provider.source.connect()) as db:
        db.execute('BEGIN')
        identity=ai_identity(db,direct)
        if generation!=identity['generation']:
            raise LookupError('account_changed')
        now=int(time.time())
        floor=max(activated,now-3600)
        rows=db.execute("""SELECT a.seq,a.media AS publication,a.comment,a.posted
            FROM ig_comment_ai_arrivals a JOIN ig_comments c ON (c.owner,c.id,c.media)=(a.owner,a.comment,a.media)
            WHERE a.owner=? AND a.generation=? AND a.seq>? AND a.posted BETWEEN ? AND ?
            AND a.observed BETWEEN ? AND ? AND c.deleted=0 AND coalesce(c.hidden,0)=0 AND c.created=a.posted
            ORDER BY a.seq LIMIT 26""",(identity['account_id'],generation,after,floor,now,floor,now)).fetchall()
    return {'provider':'instagram','generation':generation,'events':[dict(row) for row in rows[:25]],
            'through':rows[min(len(rows),25)-1]['seq'] if rows else after,
            'more':len(rows)>25}


def page(graph,path,fields,cursor,*,strict=False):
    params={'limit':25,**({'after':cursor} if cursor else {})}
    try:result=graph.request(path,{**params,'fields':fields})
    except GraphError as error:
        # A deployment may permit reading comments but omit optional profile/moderation fields.
        if strict or error.code!=100 or fields!=FIELDS:raise
        result=graph.request(path,{**params,'fields':'id,text,timestamp'})
    items=result.get('data');paging=result.get('paging') or {}
    after=(paging.get('cursors') or {}).get('after') if paging.get('next') else None
    if strict and paging.get('next') and not after:raise ValueError('partial_comment_page')
    if not isinstance(items,list) or len(items)>25 or after is not None and (not isinstance(after,str) or len(after)>4096):
        raise ValueError('invalid_comment_page')
    return items,after


def sync(direct):
    owner,_,graph=direct.session()
    now=int(time.time())
    with closing(direct.provider.source.connect()) as db,db:
        db.execute('INSERT OR IGNORE INTO ig_comment_sync(owner) VALUES(?)',(owner,))
        db.commit()
        state=db.execute('SELECT * FROM ig_comment_sync WHERE owner=?',(owner,)).fetchone()
        if state['retry_at']>now:return
        post=db.execute('SELECT * FROM ig_comment_media WHERE owner=? ORDER BY refreshed,id LIMIT 1',(owner,)).fetchone()
        missing=db.execute("""SELECT c.id,c.media FROM ig_comments c LEFT JOIN ig_comment_detail_checks d
            ON (d.owner,d.id)=(c.owner,c.id) WHERE c.owner=? AND c.deleted=0 AND c.created=0
            AND coalesce(d.checked,0)<? ORDER BY coalesce(d.checked,0),c.rowid DESC LIMIT 1""",(owner,now-3600)).fetchone()
        media_page=not post or now-state['media_refresh']>180
        cursor=state['media_after'] if media_page else post['cursor']
        try:
            if missing and not media_page:
                db.execute('INSERT OR REPLACE INTO ig_comment_detail_checks VALUES(?,?,?)',(owner,missing['id'],now))
                db.commit()
                detail=graph.request('/v27.0/'+missing['id'],{'fields':FIELDS+',media{id,permalink}'})
                original=detail.get('media') or {}
                if ident(detail.get('id'))==missing['id'] and ident(original.get('id'))==missing['media']:
                    media(db,owner,original);save(db,owner,missing['media'],detail)
            elif media_page:
                rows,after=page(graph,'/v27.0/me/media','id,permalink',cursor)
                for row in rows:media(db,owner,row)
                db.execute('UPDATE ig_comment_sync SET media_after=?,media_refresh=? WHERE owner=?',(after,now,owner))
            else:
                rows,after=page(graph,'/v27.0/'+post['id']+'/comments',FIELDS,cursor)
                for row in rows:save(db,owner,post['id'],row)
                db.execute('UPDATE ig_comment_media SET cursor=?,refreshed=? WHERE owner=? AND id=?',(after,now,owner,post['id']))
        except GraphError as error:
            if cursor and error.code==100:
                if media_page:db.execute('UPDATE ig_comment_sync SET media_after=NULL WHERE owner=?',(owner,))
                else:db.execute('UPDATE ig_comment_media SET cursor=NULL,refreshed=? WHERE owner=? AND id=?',(now,owner,post['id']))
            elif not media_page and error.code==100:
                db.execute('UPDATE ig_comment_media SET refreshed=? WHERE owner=? AND id=?',(now,owner,post['id']))
            db.execute('UPDATE ig_comment_sync SET status=?,retry_at=? WHERE owner=?',
                       (error.state,now+max(error.retry,900 if error.state=='permission_required' else 120),owner))
        else:db.execute("UPDATE ig_comment_sync SET status='ok',retry_at=0 WHERE owner=?",(owner,))


def replies(direct,parent,cursor):
    owner,_,graph=direct.session()
    with closing(direct.provider.source.connect()) as db,db:
        root=db.execute('SELECT media FROM ig_comments WHERE owner=? AND id=? AND deleted=0',(owner,parent)).fetchone()
        if not root:raise LookupError('unknown_parent')
        rows,after=page(graph,'/v27.0/'+parent+'/replies',FIELDS,cursor)
        valid=[]
        for row in rows:
            if row.get('parent_id') and str(row['parent_id'])!=parent:continue
            save(db,owner,root['media'],{**row,'parent_id':parent})
            if ident(row.get('id')):valid.append(str(row['id']))
    return {**listing(direct,only_ids=valid),'next_reply':after}


def summary(db,owner,actor):
    row=db.execute("""SELECT count(*) AS unread,coalesce(max(a.seq),0) AS head FROM ig_comment_arrivals a
        JOIN ig_comments c ON c.owner=a.owner AND c.id=a.comment WHERE a.owner=? AND c.deleted=0
        AND a.seq>coalesce((SELECT through FROM ig_comment_reads WHERE owner=? AND actor=?),0)""",(owner,owner,actor)).fetchone()
    return dict(row)


def inbox_summary(direct,owner,actor):
    with closing(direct.provider.source.connect()) as db:return summary(db,owner,actor)


def mark_read(direct,actor,data):
    if set(data)!={'action','generation','through'} or type(data['through']) is not int or not 0<data['through']<2**63:
        raise ValueError('invalid_read')
    identity=direct.inbox.page_identity();owner=identity['account_id']
    if data['generation']!=identity['generation']:raise LookupError('account_changed')
    with closing(direct.provider.source.connect()) as db,db:
        if not db.execute('SELECT 1 FROM ig_comment_arrivals WHERE owner=? AND seq=?',(owner,data['through'])).fetchone():
            raise ValueError('invalid_read')
        db.execute("""INSERT INTO ig_comment_reads VALUES(?,?,?) ON CONFLICT(owner,actor) DO UPDATE
            SET through=max(through,excluded.through)""",(owner,actor,data['through']))
        return {'state':'read','summary':summary(db,owner,actor)}


def listing(direct,before=None,*,only_ids=None,actor=None):
    identity=direct.inbox.page_identity();owner=identity['account_id']
    with closing(direct.provider.source.connect()) as db:
        term='';params=[owner]
        if before:
            anchor=db.execute('SELECT created,id FROM ig_comments WHERE owner=? AND id=?',(owner,before)).fetchone()
            if not anchor:raise ValueError('invalid_cursor')
            term='AND (c.created,c.id)<(?,?)';params.extend(anchor)
        if only_ids is not None:
            term+=' AND c.id IN ('+','.join('?' for _ in only_ids)+')' if only_ids else ' AND 0'
            params.extend(only_ids)
        rows=db.execute(f"""SELECT c.id,c.media,c.parent,c.username,c.peer,c.body,c.created,c.hidden,
            m.permalink,m.kind,m.caption,
            EXISTS(SELECT 1 FROM ig_comment_ops r WHERE r.owner=c.owner AND r.comment=c.id
                AND r.action='private_reply' AND r.state IN ('unknown','accepted')) AS private_used,
            (SELECT count(*) FROM verified_participants v WHERE v.peer=c.peer) AS thread_count,
            (SELECT CASE WHEN count(*)=1 AND count(t.id)=1 AND count(q.id)=0 THEN min(t.id) END
             FROM verified_participants v LEFT JOIN threads t ON t.id=v.thread AND t.peer=v.peer
             LEFT JOIN conflicting_threads q ON q.id=v.thread WHERE v.peer=c.peer) AS thread
            FROM ig_comments c JOIN ig_comment_media m ON m.owner=c.owner AND m.id=c.media
            WHERE c.owner=? AND c.deleted=0 {term} ORDER BY c.created DESC,c.id DESC LIMIT 26""",params).fetchall()
        status=db.execute('SELECT status FROM ig_comment_sync WHERE owner=?',(owner,)).fetchone()
        items=[dict(r) for r in rows[:25]]
        if actor and items:
            visible={item['id']:item for item in items}
            marks=','.join('?' for _ in items)
            for op in db.execute(f"""SELECT comment,request,action FROM ig_comment_ops WHERE owner=? AND actor=?
                    AND state='unknown' AND comment IN ({marks})""",[owner,actor,*visible]):
                visible[op['comment']].setdefault('pending_checks',{})[op['action']]=op['request']
        return {**identity,'items':items,'next':rows[24]['id'] if len(rows)>25 else None,
                'sync_status':status[0] if status else 'pending','summary':summary(db,owner,actor) if actor else None}


def ai_capability(direct):
    """Return a current account-generation capability, without customer data."""
    owner,_,_=direct.session()
    with closing(direct.provider.source.connect()) as db:
        db.execute('BEGIN')
        identity=ai_identity(db,direct)
        if owner!=identity['account_id']:
            raise LookupError('account_changed')
        status=db.execute('SELECT status FROM ig_comment_sync WHERE owner=?',(owner,)).fetchone()
        read=bool(status and status['status']=='ok')
        proof=db.execute("""SELECT 1 FROM ig_comment_ops WHERE owner=? AND ai_generation=?
          AND action='public_reply' AND state='accepted' AND receipt IS NOT NULL
          AND created>=? LIMIT 1""",(owner,identity['generation'],int(time.time())-7*86400)).fetchone()
    return {'provider':'instagram','generation':identity['generation'],'connected':True,
            'comments_read':read,'comments_reply':bool(read and proof),'schema':1}


def ai_candidate(direct, media, comment, *, dispatch_request=None):
    """Private read of one active public comment, never a Direct route."""
    if not ident(media) or not ident(comment):
        raise ValueError('invalid_comment')
    owner,settings,_=direct.session()
    with closing(direct.provider.source.connect()) as db:
        db.execute('BEGIN')
        identity=ai_identity(db,direct)
        if owner!=identity['account_id']:
            raise LookupError('account_changed')
        row=db.execute("""SELECT c.body,c.created,c.peer,
            (SELECT seq FROM ig_comment_arrivals a WHERE a.owner=c.owner AND a.comment=c.id) AS arrival,
            EXISTS(SELECT 1 FROM ig_comment_ops r WHERE r.owner=c.owner AND r.comment=c.id
                AND r.action='public_reply' AND r.state IN ('accepted','unknown')
                AND (? IS NULL OR r.request<>? OR r.ai<>1 OR r.state<>'unknown')) AS pending_or_done,
            EXISTS(SELECT 1 FROM ig_comments r WHERE r.owner=c.owner AND r.parent=c.id
                AND r.peer IN (?,?) AND r.deleted=0) AS owned_reply
          FROM ig_comments c JOIN ig_comment_media m ON (m.owner,m.id)=(c.owner,c.media)
          WHERE c.owner=? AND c.media=? AND c.id=? AND c.deleted=0 AND COALESCE(c.hidden,0)=0""",
          (dispatch_request,dispatch_request,owner,settings.get('scoped_id') or owner,owner,media,comment)).fetchone()
        if (not row or not ident(row['peer']) or row['peer'] in (owner,settings.get('scoped_id'))
                or not isinstance(row['body'],str) or not row['body'].strip() or not row['created']):
            raise LookupError('comment_unavailable')
        return {'provider':'instagram','generation':identity['generation'],'publication':media,
                'comment':comment,'body':row['body'],'posted':row['created'],'arrival':row['arrival'],
                'pending_or_done':bool(row['pending_or_done'] or row['owned_reply'])}


def private_route(direct,comment):
    identity=direct.inbox.page_identity()
    with closing(direct.provider.source.connect()) as db:
        row=db.execute('SELECT peer FROM ig_comments WHERE owner=? AND id=? AND deleted=0',
                       (identity['account_id'],comment)).fetchone()
        if not row or not ident(row['peer']):raise LookupError('comment_unavailable')
        threads=db.execute("""SELECT t.id,q.id AS conflict FROM verified_participants v
            LEFT JOIN threads t ON t.id=v.thread AND t.peer=v.peer
            LEFT JOIN conflicting_threads q ON q.id=v.thread WHERE v.peer=? ORDER BY v.thread LIMIT 2""",
            (row['peer'],)).fetchall()
        if len(threads)>1 or threads and (not threads[0]['id'] or threads[0]['conflict']):
            raise LookupError('ambiguous_thread')
        return {'id':comment,'peer':row['peer'],'thread':threads[0][0] if threads else None,'generation':identity['generation']}


def reconcile(direct,actor,data):
    action=data.get('target_action')
    fields={'action','target_action','id','generation','request'}|({'proof'} if action=='private_reply' else set())
    if (set(data)!=fields or not ident(data['id']) or
            action not in ('public_reply','private_reply','hide','unhide','delete')):raise ValueError('invalid_reconciliation')
    owner,settings,graph=direct.session();identity=direct.inbox.page_identity()
    if owner!=identity['account_id'] or data['generation']!=identity['generation']:raise LookupError('account_changed')
    key=data['id'];request=str(UUID(data['request']))
    with closing(direct.provider.source.connect()) as db,db:
        row=db.execute("""SELECT state,receipt,digest,created FROM ig_comment_ops
            WHERE owner=? AND actor=? AND request=? AND comment=? AND action=?""",(owner,actor,request,key,action)).fetchone()
        if not row:raise LookupError('request_unavailable')
        if row['state']!='unknown':return {'state':row['state'],'receipt':row['receipt']}
        if action=='private_reply':
            proof=private_route(direct,key)
            if proof!=data['proof']:raise LookupError('comment_route_changed')
            messages=db.execute("""SELECT body FROM messages WHERE thread=? AND direction='outgoing'
                AND sender IN (?,?) AND ts>=? ORDER BY ts DESC LIMIT 25""",
                (proof['thread'],owner,settings.get('scoped_id'),row['created']*1000000)).fetchall()
            texts=[m[0] for m in messages]
        elif action=='public_reply':
            items,_=page(graph,'/v27.0/'+key+'/replies',FIELDS,None)
            texts=[i.get('text') for i in items if timestamp(i.get('timestamp'))>=row['created'] and
                   ident((i.get('from') or {}).get('id')) in (owner,settings.get('scoped_id') or owner)]
        elif action in ('hide','unhide'):
            result=graph.request('/v27.0/'+key,{'fields':'id,hidden'})
            if ident(result.get('id'))==key and result.get('hidden') is (action=='hide'):
                db.execute("UPDATE ig_comment_ops SET state='accepted',receipt=? WHERE owner=? AND request=?",(key,owner,request))
                db.execute('UPDATE ig_comments SET hidden=? WHERE owner=? AND id=?',(action=='hide',owner,key))
                return {'state':'accepted','receipt':key}
            texts=[]
        else:
            # An inaccessible comment can also mean permissions changed.
            texts=[]
        matches=sum(1 for text in texts if isinstance(text,str) and
            hashlib.sha256(json.dumps([actor,action,key,text,data['generation']]).encode()).hexdigest()==row['digest'])
        return {'state':'unknown','matching_messages':matches}


def ai_public_reply(direct,actor,data,*,authorize):
    """Private invocation only, while the account command lock is held.

    The authorization callback belongs to the trusted dispatcher, not the
    ordinary browser command. It must recheck the current lease and staff
    takeover, and bind the authorization to the full exact publication.
    """
    if not callable(authorize) or set(data)!={'id','request','generation','action','text','publication','revision'}:
        raise ValueError('invalid_ai_command')
    if data['action']!='public_reply' or not ident(data['publication']) or not re.fullmatch(r'[a-f0-9]{64}',str(data['revision'])):
        raise ValueError('invalid_ai_command')
    exact=dict(data)
    return command(direct,actor,{key:value for key,value in exact.items() if key not in ('publication','revision')},
                   ai=(exact,authorize))


def command(direct,actor,data,*,ai=None):
    action=data.get('action')
    message=action in ('public_reply','private_reply')
    fields={'id','request','generation','action'}|({'text'} if message else set())
    if action=='private_reply':fields.add('proof')
    if (action not in ('public_reply','private_reply','hide','unhide','delete') or
            set(data)!=fields or not ident(data['id'])):
        raise ValueError('invalid_command')
    text=data.get('text','')
    if message and (not isinstance(text,str) or not text.strip() or len(text.encode())>1000):raise ValueError('invalid_text')
    request=str(UUID(data['request']));key=data['id']
    identity=direct.inbox.page_identity()
    owner,settings,graph=direct.session()
    if owner!=identity['account_id'] or not ai and data['generation']!=identity['generation']:raise LookupError('account_changed')
    if action=='private_reply' and data['proof']!=private_route(direct,key):raise LookupError('comment_route_changed')
    # Human digests stay compatible with existing idempotency/reconciliation.
    digest_values=[actor,action,key,text,data['generation']]
    if ai:
        exact,authorize=ai
        digest_values.extend((exact['publication'],exact['revision'],'ai'))
    digest=hashlib.sha256(json.dumps(digest_values).encode()).hexdigest()
    source=direct.provider.source
    with closing(source.connect()) as db,db:
        db.execute('BEGIN IMMEDIATE')
        epoch=ai_identity(db,direct)
        if epoch['account_id']!=owner or ai and data['generation']!=epoch['generation']:
            raise LookupError('account_changed')
        prior=db.execute('SELECT digest,state,receipt FROM ig_comment_ops WHERE owner=? AND request=?',(owner,request)).fetchone()
        if prior:
            if prior['digest']!=digest:raise ValueError('request_changed')
            return {'state':prior['state'],'receipt':prior['receipt']}
        row=db.execute("""SELECT c.peer,c.media,c.created,c.hidden,m.kind FROM ig_comments c JOIN ig_comment_media m
            ON (m.owner,m.id)=(c.owner,c.media) WHERE c.owner=? AND c.id=? AND c.deleted=0""",(owner,key)).fetchone()
        if not row:raise LookupError('comment_unavailable')
        if db.execute("""SELECT 1 FROM ig_comment_ops WHERE owner=? AND comment=? AND action=? AND
            (state='unknown' OR (state='accepted' AND (action='private_reply' OR ai=1 OR ?=1)))""",(owner,key,action,int(bool(ai)))).fetchone():
            return {'state':'already_pending_or_sent'}
        if ai:
            if row['media']!=exact['publication'] or row['hidden'] or not ident(row['peer']) or row['peer'] in (owner,settings.get('scoped_id')):
                return {'state':'cancelled','receipt':None}
            if db.execute("""SELECT 1 FROM ig_comments WHERE owner=? AND media=? AND parent=?
                    AND peer IN (?,?) AND deleted=0""",(owner,row['media'],key,owner,settings.get('scoped_id') or owner)).fetchone():
                return {'state':'already_pending_or_sent'}
        if action=='private_reply':
            if row['kind'] not in TYPES or not row['peer'] or row['peer'] in (owner,settings.get('scoped_id')):
                return {'state':'private_reply_unavailable'}
            if row['kind']!='LIVE' and not 0<=time.time()-row['created']<7*86400:
                return {'state':'private_reply_unavailable'}
        db.execute("""INSERT INTO ig_comment_ops(owner,request,actor,comment,action,digest,state,created,generation,ai,ai_generation)
            VALUES(?,?,?,?,?,?,'unknown',?,?,?,?)""",(owner,request,actor,key,action,digest,int(time.time()),identity['generation'],int(bool(ai)),epoch['generation']))
    receipt=None;state='unknown'
    try:
        if action=='private_reply':
            if row['kind']=='LIVE':
                # Only a positive fresh match on Meta's current live broadcasts permits this action.
                try:
                    live,_=page(graph,'/v27.0/me/live_media','id',None)
                    live_now=any(ident(item.get('id'))==row['media'] for item in live)
                except (GraphError,ValueError,OSError,HTTPException):
                    live_now=False
                if not live_now:
                    with closing(source.connect()) as db,db:
                        db.execute("UPDATE ig_comment_ops SET state='private_reply_unavailable' WHERE owner=? AND request=?",(owner,request))
                    return {'state':'private_reply_unavailable','receipt':None}
            res=graph.request('/v27.0/me/messages',payload={'recipient':{'comment_id':key},'message':{'text':text}})
            if str(res.get('recipient_id'))==row['peer'] and isinstance(res.get('message_id'),str):
                receipt=res['message_id']
        elif action=='public_reply':
            if ai:
                # An outside reply may precede the local journal. If the
                # live response is partial or ambiguous, don't publish.
                state='cancelled'
                try:
                    items,after=page(graph,'/v27.0/'+key+'/replies',FIELDS,None,strict=True)
                    authors=[ident((item.get('from') or {}).get('id')) for item in items]
                    safe=(not after and all(authors)
                          and not set(authors).intersection({owner,settings.get('scoped_id')})
                          and authorize(dict(exact)) is True)
                    if safe:
                        latest=ai_candidate(direct,row['media'],key,dispatch_request=request)
                        payload=['instagram',latest['generation'],row['media'],key,
                                 latest['posted'],latest['arrival'],latest['body']]
                        revision=hashlib.sha256(json.dumps(payload,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
                        safe=(latest['generation']==data['generation'] and latest['arrival'] is not None
                              and not latest['pending_or_done'] and revision==exact['revision'])
                except (GraphError,LookupError,AttributeError,TypeError,ValueError,OSError,HTTPException):
                    safe=False
                if not safe:
                    with closing(source.connect()) as db,db:
                        db.execute("UPDATE ig_comment_ops SET state='cancelled' WHERE owner=? AND request=?",(owner,request))
                    return {'state':'cancelled','receipt':None}
                state='unknown'
            receipt=ident(graph.request('/v27.0/'+key+'/replies',payload={'message':text}).get('id'))
        else:
            res=(graph.request('/v27.0/'+key,method='DELETE') if action=='delete' else
                 graph.request('/v27.0/'+key,payload={'hide':action=='hide'}))
            if res.get('success') is True:receipt=key
        if receipt:state='accepted'
    except GraphError as error:
        if 400<=error.status<500 and error.status!=408:state='rejected'
    except (ValueError,OSError,HTTPException):pass
    with closing(source.connect()) as db,db:
        db.execute('UPDATE ig_comment_ops SET state=?,receipt=? WHERE owner=? AND request=?',(state,receipt,owner,request))
        if state=='accepted':
            if action=='delete':db.execute('UPDATE ig_comments SET deleted=1 WHERE owner=? AND id=?',(owner,key))
            if action in ('hide','unhide'):db.execute('UPDATE ig_comments SET hidden=? WHERE owner=? AND id=?',(action=='hide',owner,key))
            if action=='public_reply':
                save(db,owner,row['media'],{'id':receipt,'parent_id':key,'from':{'id':owner,'username':identity.get('account_username')},
                                            'text':text,'timestamp':datetime.now().astimezone().isoformat()})
    return {'state':state,'receipt':receipt}
