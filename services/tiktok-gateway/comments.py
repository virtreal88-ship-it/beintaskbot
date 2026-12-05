"""Comments shown on the account's own videos in the ordinary Business Suite."""
import asyncio
import json
import hashlib
import re
import time
from contextlib import closing
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import TimeoutError as BrowserTimeout

from journal import Conflict, identifier, text_body
from web_history import handle

SUITE = "https://www.tiktok.com/business-suite/comments"
VIDEOS = '[data-testid^="video-list-index-"]'
ROW = '[class*="DivCommentItemWrapper"]'
LEVEL = '[data-e2e="comment-level-1"]'
AUTHOR = '[data-e2e="comment-username-1"] a[href*="/@"]'


def install(db):
    db.execute("""CREATE TABLE IF NOT EXISTS video_comments(
        seq INTEGER PRIMARY KEY, tenant TEXT NOT NULL,account TEXT NOT NULL,generation TEXT NOT NULL,
        video TEXT NOT NULL,comment TEXT NOT NULL,owner TEXT NOT NULL,author TEXT NOT NULL,author_id TEXT NOT NULL,
        title TEXT NOT NULL,body TEXT NOT NULL,posted INTEGER NOT NULL,fresh INTEGER NOT NULL,
        UNIQUE(tenant,account,generation,video,comment))""")
    db.execute("""CREATE INDEX IF NOT EXISTS comments_inbox ON video_comments(tenant,account,generation,seq DESC)""")
    db.execute("""CREATE INDEX IF NOT EXISTS fresh_comments ON video_comments(tenant,account,generation,seq) WHERE fresh=1""")
    db.execute("""CREATE TABLE IF NOT EXISTS dm_peer_identity(tenant TEXT,account TEXT,generation TEXT,thread TEXT,
        peer TEXT NOT NULL,uid TEXT NOT NULL,PRIMARY KEY(tenant,account,generation,thread))""")
    db.execute("""CREATE TABLE IF NOT EXISTS comment_watermarks(tenant TEXT,account TEXT,generation TEXT,
        started REAL NOT NULL, PRIMARY KEY(tenant,account,generation))""")
    db.execute("""CREATE TABLE IF NOT EXISTS comment_reads(tenant TEXT,account TEXT,generation TEXT,
        actor TEXT,through_seq INTEGER NOT NULL,PRIMARY KEY(tenant,account,generation,actor))""")
    db.execute("""CREATE TABLE IF NOT EXISTS comment_outbox(tenant TEXT,account TEXT,generation TEXT,
        request TEXT,operator TEXT NOT NULL, video TEXT NOT NULL,comment TEXT NOT NULL,body TEXT NOT NULL,
        status TEXT NOT NULL,receipt TEXT,created REAL NOT NULL,PRIMARY KEY(tenant,account,request))""")
    fields={row['name'] for row in db.execute("PRAGMA table_info(comment_outbox)")}
    if 'ai_revision' not in fields:
        db.execute("ALTER TABLE comment_outbox ADD COLUMN ai_revision TEXT")
    if 'ai_armed' not in fields:
        db.execute("ALTER TABLE comment_outbox ADD COLUMN ai_armed INTEGER NOT NULL DEFAULT 0")


def generation(db, scope):
    row=db.execute("""SELECT generation FROM account_generations JOIN accounts USING(tenant,account)
                      WHERE tenant=? AND account=? AND enabled=1""",scope).fetchone()
    if not row:
        raise LookupError("Disconnected")
    return row[0]


def save(journal, scope, observed_generation, owner, video, title, rows):
    with journal.transaction() as db:
        if generation(db,scope)!=observed_generation:
            raise Conflict("Account changed")
        key=(*scope,observed_generation)
        since=db.execute("SELECT started FROM comment_watermarks WHERE tenant=? AND account=? AND generation=?",key).fetchone()
        if not since:
            db.execute("INSERT INTO comment_watermarks VALUES(?,?,?,?)",(*key,time.time()))
        for item in rows:
            fresh=bool(since and item["posted"]>=since[0] and item["author"]!=owner)
            insert=db.execute("""INSERT OR IGNORE INTO video_comments
                (tenant,account,generation,video,comment,owner,author,author_id,title,body,posted,fresh)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",(*key,video,item["id"],owner,item["author"],item["uid"],
                                                     title[:500],item["text"],item["posted"],fresh))
            if insert.rowcount and fresh:
                db.execute("""INSERT INTO transport_events(tenant,account,generation,thread,kind,reference)
                    VALUES(?,?,?,?,'comment',?)""",(*key,video,item["id"]))


def summary(journal,scope,actor):
    with closing(journal.connection()) as db:
        key=(*scope,generation(db,scope))
        row=db.execute("""SELECT count(*) AS unread,max(seq) AS newest FROM video_comments
            WHERE tenant=? AND account=? AND generation=? AND fresh=1 AND seq>coalesce((
                SELECT through_seq FROM comment_reads WHERE tenant=? AND account=? AND generation=? AND actor=?),0)""",
            (*key,*key,actor)).fetchone()
        return dict(row)


def inbox(journal,scope,actor,before=None):
    with closing(journal.connection()) as db:
        db.execute("BEGIN")
        key=(*scope,generation(db,scope))
        through=db.execute("SELECT through_seq FROM comment_reads WHERE tenant=? AND account=? AND generation=? AND actor=?",
                           (*key,actor)).fetchone()
        rows=db.execute("""SELECT seq,video,comment,owner,author,title,body,posted,
            (SELECT CASE WHEN count(*)=1 THEN min(p.thread) END FROM dm_peer_identity p JOIN thread_peers t
             USING(tenant,account,thread,peer) WHERE p.tenant=c.tenant AND p.account=c.account AND
             p.generation=c.generation AND p.peer=c.author AND p.uid=c.author_id) AS thread FROM video_comments c
            WHERE tenant=? AND account=? AND generation=? AND seq<? ORDER BY seq DESC LIMIT 51""",
            (*key,int(before) if before else 2**63-1)).fetchall()
        newest,unread=db.execute("""SELECT max(seq),coalesce(sum(CASE WHEN fresh=1 AND seq>? THEN 1 ELSE 0 END),0)
            FROM video_comments WHERE tenant=? AND account=? AND generation=?""",((through or [0])[0],*key)).fetchone()
        return {"comments":[dict(r) for r in rows[:50]],"generation":key[-1],"unread":unread,
                "head":newest or 0,"before":rows[49]["seq"] if len(rows)>50 else None}


def ai_feed(journal,scope,expected_generation,after,activated):
    """Enumerate only current verified native arrivals; never authorize a reply."""
    if (type(after) is not int or not 0<=after<2**63 or type(activated) is not int or not 0<activated<2**63):
        raise ValueError('Invalid comment cursor')
    with closing(journal.connection()) as db:
        db.execute("BEGIN")
        gen=generation(db,scope)
        if gen!=expected_generation:
            raise Conflict("Account changed")
        now=int(time.time())
        rows=db.execute("""SELECT c.seq,c.video AS publication,c.comment,c.posted FROM video_comments c
            JOIN comment_watermarks w USING(tenant,account,generation)
            WHERE (c.tenant,c.account,c.generation)=(?,?,?) AND c.seq>? AND c.fresh=1
            AND c.author<>c.owner AND c.author_id<>'' AND length(trim(c.body)) BETWEEN 1 AND 6000
            AND c.posted BETWEEN ? AND ? AND c.posted>=w.started
            ORDER BY c.seq LIMIT 26""",(*scope,gen,after,max(activated,now-3600),now)).fetchall()
    return {'provider':'tiktok','generation':gen,'events':[dict(row) for row in rows[:25]],
            'through':rows[min(len(rows),25)-1]['seq'] if rows else after,'more':len(rows)>25}


def ai_capability(journal,scope,*,can_read,can_reply):
    with closing(journal.connection()) as db:
        db.execute("BEGIN")
        gen=generation(db,scope)
        proof=db.execute("""SELECT 1 FROM comment_outbox WHERE tenant=? AND account=? AND generation=?
          AND status='accepted' AND receipt IS NOT NULL AND created>=? LIMIT 1""",
          (*scope,gen,int(time.time())-7*86400)).fetchone()
    return {'provider':'tiktok','generation':gen,'connected':True,
            'comments_read':can_read is True,'comments_reply':bool(can_read and can_reply and proof),'schema':1}


def ai_candidate(journal,scope,video,comment):
    """Only the exact current generation and an observed native comment."""
    if not all(isinstance(value,str) and re.fullmatch(r'[0-9]{1,30}',value) for value in (video,comment)):
        raise ValueError('invalid_comment')
    with closing(journal.connection()) as db:
        db.execute("BEGIN")
        gen=generation(db,scope)
        row=db.execute("""SELECT c.body,c.posted,c.fresh,c.seq,
          EXISTS(SELECT 1 FROM comment_outbox r WHERE
             (r.tenant,r.account,r.generation,r.video,r.comment)=(c.tenant,c.account,c.generation,c.video,c.comment)
             AND r.status IN ('queued','sending','submitted','accepted','sent','unknown')) AS pending_or_done
          FROM video_comments c WHERE c.tenant=? AND c.account=? AND c.generation=?
            AND c.video=? AND c.comment=? AND c.author<>c.owner AND c.author_id<>''""",
          (*scope,gen,video,comment)).fetchone()
        if not row:
            raise LookupError('comment_unavailable')
        return {'provider':'tiktok','generation':gen,'publication':video,'comment':comment,
                'body':row['body'],'posted':row['posted'],'arrival':row['seq'] if row['fresh'] else None,
                'pending_or_done':bool(row['pending_or_done'])}


def seen(journal,scope,actor,gen,position):
    with journal.transaction() as db:
        if generation(db,scope)!=gen or type(position) is not int or not db.execute(
                "SELECT 1 FROM video_comments WHERE tenant=? AND account=? AND generation=? AND seq=?",
                (*scope,gen,position)).fetchone():
            raise Conflict("Comment page changed")
        db.execute("""INSERT INTO comment_reads VALUES(?,?,?,?,?) ON CONFLICT(tenant,account,generation,actor)
            DO UPDATE SET through_seq=max(through_seq,excluded.through_seq)""",(*scope,gen,actor,position))


def verified_rows(video, visible, native):
    # Never identify a comment by text alone. Bind an actual TikTok ID and stable user ID to the visible row.
    mapped={}
    for row in native:
        if not isinstance(row,dict) or str(row.get("aweme_id"))!=video:
            continue
        user=row.get("user") or {}
        if not isinstance(user,dict):continue
        cid=str(row.get("cid",""))
        uid=str(user.get("uid",""))
        posted=row.get("create_time")
        text=row.get("text")
        if (not re.fullmatch(r"[0-9]{1,30}",cid) or not re.fullmatch(r"[0-9]{1,30}",uid)
                or type(posted) is not int or not 1_450_000_000<posted<=time.time()+600
                or not isinstance(text,str) or not text.strip() or len(text)>6000):
            continue
        try:
            author=handle("/@"+str(user.get("unique_id") or ""))
        except ValueError:
            continue
        mapped.setdefault((author,text.strip()),{})[cid]=dict(id=cid,uid=uid,author=author,text=text,posted=posted)
    links={}
    for link,body in visible:
        try:
            key=(handle(link),body.strip())
        except (ValueError,AttributeError):
            continue
        links.setdefault(key,[]).append(link)
    matches=[]
    for key,hrefs in links.items():
        options=mapped.get(key,{})
        if len(options)==1 and len(hrefs)==1:
            matches.append({**next(iter(options.values())), "author_href":hrefs[0]})
    return matches


class NativeComments:
    """Observe only responses the first-party video page made to render its ordinary comment list."""
    def __init__(self,page):
        self.page=page
        self.native={}
        self.empty_videos=set()
        self.tasks=set()
        self.rows=[]
        self.title=""

    def response(self,res):
        url=urlsplit(res.url)
        if (url.scheme!="https" or url.hostname!="www.tiktok.com" or url.path.rstrip("/")!="/api/comment/list"
                or res.status!=200 or "json" not in res.headers.get("content-type","")):
            return
        if len(self.tasks)<4:
            task=asyncio.create_task(self.collect(res))
            self.tasks.add(task)
            task.add_done_callback(self.tasks.discard)

    async def collect(self,res):
        try:
            size=int(res.headers.get("content-length",0))
            if size>2_000_000:return
            raw=await res.body()
            if len(raw)>2_000_000:return
            payload=json.loads(raw)
            if not isinstance(payload,dict) or payload.get("status_code",0)!=0:
                return
            items=payload.get("comments") or []
            video_ids=parse_qs(urlsplit(res.url).query).get("aweme_id",[])
            if (len(video_ids)==1 and not items and payload.get("total")==0
                    and payload.get("has_more")==0 and payload.get("status_code")==0):
                self.empty_videos.add(video_ids[0])
            for data in items[:100]:
                if isinstance(data,dict) and len(self.native)<600:
                    self.native[str(data.get("cid"))]=data
        except Exception:
            return

    async def close(self):
        self.page.remove_listener("response",self.response)
        for task in list(self.tasks):
            task.cancel()
        await asyncio.gather(*self.tasks,return_exceptions=True)

    async def open(self,owner,index=0,target=None,find_comment=None):
        self.page.on("response",self.response)
        video=target
        if video is None:
            await self.page.goto(SUITE,wait_until="domcontentloaded",timeout=10000)
            videos=self.page.locator(VIDEOS)
            await videos.first.wait_for(timeout=7000)
            tile=videos.nth(index % await videos.count())
            video=(await tile.get_attribute("data-testid")).rsplit("-",1)[-1]
            self.title=(await tile.inner_text()).splitlines()[0][:500]
        if not re.fullmatch(r"[0-9]{1,30}",video):
            raise ValueError("Video ID")
        address=f"https://www.tiktok.com/@{owner}/video/{video}"
        await self.page.goto(address,wait_until="domcontentloaded",timeout=10000)
        if urlsplit(self.page.url)._replace(query="",fragment="").geturl()!=address:
            raise Conflict("Different video")
        frame=self.page.main_frame
        # The video shell arrives before the comment control or the already-open panel.
        # Navigating to the selected tile's own permalink also avoids a stale Suite iframe.
        level=frame.locator(LEVEL+":visible")
        action=frame.locator('[data-e2e="comment-icon"]:visible')
        panel=frame.locator('[data-e2e="comment-post"]:visible')
        await level.or_(action).or_(panel).first.wait_for(timeout=7500)
        if not await level.count() and not await panel.count():
            if await action.count()!=1:
                raise LookupError("Comment panel unavailable")
            await action.click(timeout=3500)
        if not self.title:
            self.title=(await self.page.title())[:500]
        async with asyncio.timeout(7):
            while not await level.count():
                if video in self.empty_videos:
                    self.rows=[]
                    return frame,video
                await asyncio.sleep(.15)
        await self.read(frame,video)
        found={row["id"]:row for row in self.rows}
        # Scroll only the normal comment panel. A partial page cannot invalidate
        # previously saved rows. A reply needs its parent mounted in the DOM.
        for _ in range(3):
            if find_comment in found:
                break
            moved=await level.last.evaluate("""el=>{
                for(let box=el.parentElement;box && box!==document.body;box=box.parentElement){
                    if(box.scrollHeight<=box.clientHeight || !/(auto|scroll)/.test(getComputedStyle(box).overflowY))continue;
                    const top=box.scrollTop;
                    box.scrollBy({top:box.clientHeight*0.8,behavior:'instant'});
                    return box.scrollTop>top;
                }
                return false;
            }""",timeout=1200)
            if not moved:
                break
            await asyncio.sleep(.25)
            try:
                await self.read(frame,video)
            except LookupError:
                break
            found.update((row["id"],row) for row in self.rows)
        self.rows=list(found.values())
        return frame,video

    async def read(self,frame,video):
        entries=await frame.locator(ROW).evaluate_all("""(items,args)=>items.map(item=>[
            item.querySelector(args.author)?.getAttribute('href'),item.querySelector(args.body)?.innerText
            ]).filter(([author,body])=>author&&body)""",{"author":AUTHOR,"body":LEVEL})
        # The renderer and its response callback can finish in either order.
        for attempt in range(8):
            if self.tasks:await asyncio.gather(*list(self.tasks),return_exceptions=True)
            self.rows=verified_rows(video,entries,list(self.native.values()))
            if self.rows:break
            await asyncio.sleep(.1)
        if not self.rows:raise LookupError("Comment identity not confirmed")



def queue_ai_reply(journal,scope,actor,data):
    """Private exact reservation. The queue item alone grants no send permission."""
    if (set(data)!={'video','comment','text','generation','request','revision'}
            or not re.fullmatch(r'[a-f0-9]{64}',str(data['revision']))):
        raise ValueError('Invalid AI reply')
    return queue_reply(journal,scope,actor,data,ai_revision=data['revision'])


def queue_reply(journal, scope, actor, data, *, ai_revision=None):
    from uuid import UUID
    key=(*scope,str(UUID(data["request"])))
    video,comment,body=identifier(data["video"]),identifier(data["comment"]),text_body(data["text"])
    with journal.transaction() as db:
        gen=generation(db,scope)
        if data["generation"]!=gen:raise Conflict("Account changed")
        prior=db.execute("SELECT * FROM comment_outbox WHERE tenant=? AND account=? AND request=?",key).fetchone()
        if prior:
            if (prior["generation"],prior["operator"],prior["video"],prior["comment"],prior["body"],prior["ai_revision"])!=(gen,actor,video,comment,body,ai_revision):
                raise Conflict("Different command")
            return prior["status"]
        target=(*scope,gen,video,comment)
        current=db.execute("""SELECT fresh,author,owner,author_id FROM video_comments
            WHERE (tenant,account,generation,video,comment)=(?,?,?,?,?)""",target).fetchone()
        if not current:raise LookupError()
        if ai_revision is not None and (not current['fresh'] or current['author']==current['owner'] or not current['author_id']):
            raise Conflict("AI requires an observed fresh customer comment")
        if ai_revision is None:
            # Staff can take over until the AI is atomically admitted for the
            # single click. Human-to-human publication behavior is unchanged.
            db.execute("""UPDATE comment_outbox SET status='cancelled'
                WHERE (tenant,account,generation,video,comment)=(?,?,?,?,?)
                AND ai_revision IS NOT NULL AND ai_armed=0 AND status IN ('queued','sending')""",target)
        if db.execute("""SELECT 1 FROM comment_outbox
                WHERE (tenant,account,generation,video,comment)=(?,?,?,?,?)
                AND (? IS NOT NULL OR ai_revision IS NOT NULL)
                AND status IN ('queued','sending','submitted','accepted','sent','unknown')""",
                (*target,ai_revision)).fetchone():raise Conflict("Reply already pending or sent")
        if db.execute("""SELECT 1 FROM comment_outbox WHERE tenant=? AND account=? AND generation=?
                    AND video=? AND comment=? AND body=? AND status IN ('queued','sending','submitted','unknown')""",
                      (*scope,gen,video,comment,body)).fetchone():raise Conflict("Unconfirmed reply")
        db.execute("""INSERT INTO comment_outbox
            (tenant,account,generation,request,operator,video,comment,body,status,receipt,created,ai_revision)
            VALUES(?,?,?,?,?,?,?,?,?,NULL,?,?)""",
            (*scope,gen,key[-1],actor,video,comment,body,"queued",time.time(),ai_revision))
        return "queued"


def arm_ai_reply(journal,scope,job,item):
    """Atomically recheck shared reply state after the independent lease check."""
    with journal.transaction() as db:
        gen=generation(db,scope)
        if gen!=job['generation']:return False
        target=(*scope,gen,job['video'],job['comment'])
        current=db.execute("""SELECT seq,body,posted,author,author_id,owner,fresh FROM video_comments
            WHERE (tenant,account,generation,video,comment)=(?,?,?,?,?)""",target).fetchone()
        if not current or not current['fresh'] or current['author']==current['owner']:
            return False
        if (item.get('id'),item.get('text'),item.get('posted'),item.get('author'),item.get('uid'))!=(
               job['comment'],current['body'],current['posted'],current['author'],current['author_id']):
            return False
        payload=['tiktok',gen,job['video'],job['comment'],current['posted'],current['seq'],current['body']]
        if hashlib.sha256(json.dumps(payload,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()!=job['ai_revision']:
            return False
        return db.execute("""UPDATE comment_outbox AS c SET ai_armed=1
            WHERE (tenant,account,generation,video,comment)=(?,?,?,?,?)
            AND request=? AND operator=? AND body=? AND ai_revision=? AND ai_armed=0 AND status='sending'
            AND NOT EXISTS(SELECT 1 FROM comment_outbox r
                WHERE (r.tenant,r.account,r.generation,r.video,r.comment)=(c.tenant,c.account,c.generation,c.video,c.comment)
                AND r.request<>c.request AND r.status IN ('queued','sending','submitted','accepted','sent','unknown'))""",
            (*target,job['request'],job['operator'],job['body'],job['ai_revision'])).rowcount==1


def command_status(journal,scope,actor,req):
    with closing(journal.connection()) as db:
        row=db.execute("""SELECT status,receipt FROM comment_outbox WHERE tenant=? AND account=? AND generation=?
            AND operator=? AND request=?""",(*scope,generation(db,scope),actor,req)).fetchone()
        if not row:raise LookupError()
        return dict(row)


def finish(journal,job,state,receipt=None):
    with journal.transaction() as db:
        db.execute("""UPDATE comment_outbox SET status=?,receipt=? WHERE tenant=? AND account=?
                   AND generation=? AND request=? AND status IN ('sending','submitted')""",
                   (state,receipt,job["tenant"],job["account"],job["generation"],job["request"]))


async def scan(runtime,page):
    next_due=getattr(runtime,"comments_due",0)
    if time.monotonic()<next_due or runtime.journal.has_queued_send(*runtime.scope):return
    runtime.comments_due=time.monotonic()+60
    with closing(runtime.journal.connection()) as db:
        gen=generation(db,runtime.scope)
    index=getattr(runtime,"comments_index",0)
    comment_page=await page.context.new_page()
    reader=NativeComments(comment_page)
    target=getattr(runtime,"requested_video",None)
    try:
        async with asyncio.timeout(24):
            _,video=await reader.open(runtime.owner,index,target=target)
            save(runtime.journal,runtime.scope,gen,runtime.owner,video,reader.title,reader.rows)
            runtime.comment_state="available"
            runtime.retry_comment_video=None
            if getattr(runtime,"requested_video",None) == target:
                runtime.requested_video=None
    except asyncio.CancelledError:
        runtime.comments_due=0
        raise
    except (LookupError,ValueError,TimeoutError,BrowserTimeout):
        runtime.comment_state="partial"
        if target and getattr(runtime,"requested_video",None) == target:
            if getattr(runtime,"retry_comment_video",None) == target:
                runtime.requested_video=None
                runtime.retry_comment_video=None
            else:
                runtime.retry_comment_video=target
                runtime.comments_due=time.monotonic()+15
        raise
    finally:
        if not target and runtime.comments_due:
            runtime.comments_index=index+1
        await reader.close()
        await comment_page.close()


async def publish(runtime,page,job):
    from railway_runtime import VERIFICATION, inbox_identity
    journal,scope=runtime.journal,runtime.scope
    video,comment=job["video"],job["comment"]
    comment_page=await page.context.new_page()
    reader=NativeComments(comment_page)
    attempted=False
    try:
        async with asyncio.timeout(35):
            frame,_=await reader.open(runtime.owner,target=video,find_comment=comment)
            item=next((r for r in reader.rows if r["id"]==comment),None)
            if not item:raise LookupError("Original comment unavailable")
            author = AUTHOR + "[href=" + json.dumps(item["author_href"]) + "]"
            row=frame.locator(ROW).filter(has=frame.locator(author)).filter(
                has=frame.get_by_text(item["text"].strip(),exact=True))
            if await row.count()!=1:raise Conflict("Ambiguous comment")
            await row.locator('[data-e2e="comment-reply-1"]').click(timeout=4000)
            wrapper=frame.locator('[class*="DivCommentObjectWrapper"]').filter(has=row)
            if await wrapper.count()!=1:raise Conflict("Reply form unavailable")
            editor=wrapper.locator('[data-e2e="comment-reply-input"] [contenteditable="true"][role=textbox]:visible')
            await editor.fill(job["body"],timeout=4000)
            post=wrapper.locator('[data-e2e="comment-reply-post"]:visible')
            if (await post.count()!=1 or not await post.is_enabled() or not runtime.dispatch_access
                    or not await runtime.dispatch_access(job) or await inbox_identity(page,runtime.owner)!=runtime.owner):
                raise Conflict("Comment posting unavailable")
            await reader.read(frame,video)
            if (item not in reader.rows or urlsplit(frame.url).path!=f"/@{runtime.owner}/video/{video}" or await row.count()!=1
                    or (await editor.inner_text()).strip()!=job["body"].strip()
                    or await frame.locator(VERIFICATION).first.is_visible()):raise Conflict("Composer changed")
            if job.get('ai_revision'):
                # Normal staff/source access is insufficient for automation.
                # No private lease verifier is configured until the Worker supports it.
                permit=getattr(runtime,'comment_ai_dispatch_access',None)
                if not permit or await permit(dict(job),dict(item)) is not True:
                    raise Conflict("AI lease no longer allows dispatch")
                await reader.read(frame,video)
                if (item not in reader.rows or urlsplit(frame.url).path!=f"/@{runtime.owner}/video/{video}"
                        or await row.count()!=1 or await post.count()!=1 or not await post.is_enabled()
                        or (await editor.inner_text()).strip()!=job["body"].strip()
                        or await frame.locator(VERIFICATION).first.is_visible()):
                    raise Conflict("Composer changed after AI permission check")
            def published(res):
                u=urlsplit(res.url)
                return u.scheme=="https" and u.netloc=="www.tiktok.com" and u.path.rstrip("/")=="/api/comment/publish" and res.request.method=="POST"
            async with comment_page.expect_response(published,timeout=7000) as result:
                if job.get('ai_revision') and not arm_ai_reply(journal,scope,job,item):
                    raise Conflict("Comment reply was taken over")
                attempted=True
                await post.click(timeout=4000)
                finish(journal,job,"submitted")
            response=await result.value
            data=await response.json()
            reply=data.get("comment") or {}
            cid=str(reply.get("cid",""))
            if (response.ok and data.get("status_code")==0 and str(reply.get("aweme_id"))==video
                    and str(reply.get("reply_id"))==comment and reply.get("text")==job["body"]
                    and (reply.get("user") or {}).get("unique_id","").lower()==runtime.owner
                    and re.fullmatch(r"[0-9]{1,30}",cid)):
                finish(journal,job,"accepted",cid)
                return
    finally:
        finish(journal,job,"unknown" if attempted else "cancelled")
        await reader.close()
        await comment_page.close()
