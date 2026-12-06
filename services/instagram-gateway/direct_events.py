"""Signed-event projections joined only by the pinned account, peer and exact Meta message."""
import json
import time

import history_floor


def provision(db):
    db.execute("""CREATE TABLE IF NOT EXISTS direct_message_events (
        peer TEXT NOT NULL, mid TEXT NOT NULL, kind TEXT NOT NULL, actor TEXT NOT NULL,
        stamp INTEGER NOT NULL, version INTEGER NOT NULL, value TEXT NOT NULL,
        PRIMARY KEY(peer,mid,kind,actor))""")
    db.execute("""CREATE TABLE IF NOT EXISTS direct_pending_messages (
        peer TEXT NOT NULL, mid TEXT NOT NULL, stamp INTEGER NOT NULL, item TEXT NOT NULL,
        due INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(peer,mid))""")


def _message(event,sender,recipient,stamp):
    msg=event.get('message')
    postback=event.get('postback')
    if isinstance(msg,dict) and not msg.get('is_deleted'):
        mid=msg.get('mid')
        text=msg.get('text','')
        attachments=msg.get('attachments')
        quote=msg.get('reply_to')
    elif isinstance(postback,dict):
        mid=postback.get('mid')
        text=postback.get('title','')
        attachments=quote=None
    else:return
    if not isinstance(mid,str) or not 1<=len(mid)<=1024 or not isinstance(text,str) or len(text)>16384:return
    item={'id':mid,'from':{'id':sender},'to':{'data':[{'id':recipient}]},
          'created_time':stamp/1000,'message':text}
    if isinstance(attachments,list):item['attachments']=attachments[:32]
    if isinstance(quote,dict):item['reply_to']=quote
    return item


def _items(event):
    edit=event.get('message_edit')
    if isinstance(edit,dict) and isinstance(edit.get('text'),str):
        try:
            version=int(edit['num_edit'])
        except (KeyError,TypeError,ValueError):return
        if 0<version<2**31:
            yield edit.get('mid'),'edit',version,edit['text'][:16384]
    read=event.get('read')
    if isinstance(read,dict):
        yield read.get('mid'),'read',0,''
    reaction=event.get('reaction')
    if isinstance(reaction,dict) and reaction.get('action') in ('react','unreact'):
        emoji=reaction.get('emoji') or ('❤️' if reaction.get('reaction')=='love' else '')
        if reaction['action']=='unreact' or isinstance(emoji,str) and 0<len(emoji)<=32:
            yield reaction.get('mid'),'reaction',0,emoji if reaction['action']=='react' else ''
    msg=event.get('message')
    if isinstance(msg,dict) and msg.get('is_deleted') is True:
        yield msg.get('mid'),'delete',0,''


def ingest(db, entries, owners, on_comments=None, *, canonical_owner=None):
    boundary=history_floor.cutoff(db)
    for entry in entries:
        if not isinstance(entry,dict) or str(entry.get('id') or '') not in owners: continue
        if on_comments:
            changes=entry.get('changes') or ([entry] if entry.get('field') in ('comments','live_comments') else [])
            on_comments(db,canonical_owner if canonical_owner in owners else str(entry['id']),changes)
        for event in entry.get('messaging') or ():
            if not isinstance(event,dict): continue
            sender=str((event.get('sender') or {}).get('id') or '')
            recipient=str((event.get('recipient') or {}).get('id') or '')
            if (sender in owners)==(recipient in owners):continue
            peer=recipient if sender in owners else sender
            if not peer.isascii() or not peer.isdecimal() or len(peer)>32:continue
            actor='operator' if sender in owners else 'customer'
            stamp=event.get('timestamp')
            if type(stamp) is not int or not 0<stamp<=int(time.time()*1000)+300000:continue
            if stamp*1000 < boundary:continue
            item=_message(event,sender,recipient,stamp)
            if item:
                saved=db.execute("""SELECT 1 FROM messages m JOIN threads t ON t.id=m.thread
                    WHERE m.id=? AND t.peer=? AND m.sender=?""",(item['id'],peer,sender)).fetchone()
                if not saved:
                    db.execute("INSERT OR IGNORE INTO direct_pending_messages(peer,mid,stamp,item) VALUES(?,?,?,?)",
                               (peer,item['id'],stamp,json.dumps(item,separators=(',',':'))))
            for mid,kind,version,value in _items(event):
                if not isinstance(mid,str) or not 1<=len(mid)<=1024: continue
                db.execute("""INSERT INTO direct_message_events VALUES(?,?,?,?,?,?,?)
                    ON CONFLICT(peer,mid,kind,actor) DO UPDATE SET stamp=excluded.stamp,
                    version=excluded.version,value=excluded.value
                    WHERE (excluded.version,excluded.stamp)>(version,stamp)""",(peer,mid,kind,actor,stamp*1000,version,value))
                threads=db.execute("""SELECT m.thread FROM messages m JOIN threads t ON t.id=m.thread
                    WHERE m.id=? AND t.peer=? AND NOT EXISTS (SELECT 1 FROM conflicting_threads c WHERE c.id=t.id)
                    LIMIT 2""",(mid,peer)).fetchall()
                if len(threads)==1: apply(db,threads[0][0],peer,mid)


def apply(db,thread,peer,mid):
    """A stale poll must never resurrect content removed by a verified deletion."""
    message=db.execute("SELECT direction FROM messages WHERE thread=? AND id=?",(thread,mid)).fetchone()
    if not message or message[0] not in ('incoming','outgoing'):return
    author='customer' if message[0]=='incoming' else 'operator'
    rows={r['kind']:r for r in db.execute("""SELECT kind,value FROM direct_message_events
            WHERE peer=? AND mid=? AND actor=? AND kind IN ('edit','delete')""",(peer,mid,author))}
    if 'delete' in rows:
        db.execute("UPDATE messages SET body='',kind='deleted' WHERE thread=? AND id=?",(thread,mid))
        db.execute("DELETE FROM direct_attachments WHERE thread=? AND message=?",(thread,mid))
        db.execute("DELETE FROM direct_reply_to WHERE thread=? AND message=?",(thread,mid))
    elif 'edit' in rows:
        db.execute("UPDATE messages SET body=? WHERE thread=? AND id=?",(rows['edit']['value'],thread,mid))


def decorate(db,thread,messages):
    if not messages:return messages
    by_id={m['id']:m for m in messages}
    marks=','.join('?' for _ in by_id)
    for e in db.execute(f"""SELECT e.* FROM direct_message_events e JOIN threads t ON t.peer=e.peer
            WHERE t.id=? AND e.mid IN ({marks})""",(thread,*by_id)):
        m=by_id[e['mid']]
        if m['direction'] not in ('incoming','outgoing'):continue
        author='customer' if m['direction']=='incoming' else 'operator'
        if m.get('kind')=='deleted':
            m['deleted']=True
        elif e['kind']=='edit' and e['actor']==author:
            m['edited']=True
        elif e['kind']=='read' and author=='operator' and e['actor']=='customer':
            m['seen_at']=e['stamp']
        elif e['kind']=='reaction' and e['value']:
            m.setdefault('reactions',[]).append({'sender':e['actor'],'emoji':e['value']})
    return messages
