"""Bounded attachments submitted through the native picker for the verified chat."""
import asyncio
import base64
import hashlib
import re
from contextlib import closing

from playwright.async_api import TimeoutError as BrowserTimeout

from journal import Conflict, SendReceipt
from web_history import THREAD, capture_media, sync_open_thread

TYPES={"image/png":"png","image/jpeg":"jpg","image/webp":"webp","image/gif":"gif",
       "video/mp4":"mp4","video/webm":"webm","audio/ogg":"ogg","audio/mpeg":"mp3",
       "audio/mp4":"m4a","audio/webm":"webm","audio/wav":"wav"}
MAX=8*1024*1024
LABEL={"image":"[Photo]","video":"[Video]","audio":"[Audio]"}


def decode(value):
    if not isinstance(value,dict) or set(value)!={"mime","data"} or value["mime"] not in TYPES:
        raise ValueError("Unsupported attachment")
    mime=value["mime"]
    if not isinstance(value["data"],str) or len(value["data"])>4*((MAX+2)//3):
        raise ValueError("File too large")
    content=base64.b64decode(value["data"],validate=True)
    if not 0<len(content)<=MAX:raise ValueError("Invalid size")
    signatures={"png":b"\x89PNG\r\n\x1a\n","jpg":b"\xff\xd8\xff","gif":b"GIF8","ogg":b"OggS",
                "webm":b"\x1a\x45\xdf\xa3"}
    ext=TYPES[mime]
    if ext in ("mp4","m4a"):valid=content[4:8]==b"ftyp"
    elif ext=="mp3":valid=content.startswith(b"ID3") or (len(content)>1 and content[0]==255 and content[1]&224==224)
    elif ext in ("webp","wav"):valid=content.startswith(b"RIFF") and content[8:12]==(b"WEBP" if ext=="webp" else b"WAVE")
    else:valid=content.startswith(signatures[ext])
    if not valid:raise ValueError("Content does not match its declared format")
    return mime,hashlib.sha256(content).hexdigest(),content


def accepts(accept,mime):
    tokens={s.strip().lower() for s in (accept or "").split(",") if s.strip()}
    return bool(tokens & {mime,mime.split("/")[0]+"/*","."+TYPES[mime],"*/*"})


async def upload(runtime,page,frame,job,previous,peer):
    from railway_runtime import on_inbox, VERIFICATION
    journal=runtime.journal
    with closing(journal.connection()) as db:
        file=db.execute("SELECT mime,content FROM outgoing_files WHERE tenant=? AND account=? AND request=?",
                        (*runtime.scope,job["request"])).fetchone()
    if not file:raise LookupError("Attachment unavailable")
    button=frame.locator('[data-e2e="dm-new-media-btn"]:visible label')
    if await button.count()!=1:raise Conflict("Native media picker unavailable")
    modal=frame.locator('[data-e2e="dm-new-select-media-modal"]:visible')
    send_label=re.compile(r"^(?:Send|Отправить|Göndər)$",re.IGNORECASE)
    legacy_submit=modal.locator('[data-e2e*="send"]:visible,button[type=submit]:visible').or_(
        modal.get_by_role("button",name=send_label))
    # The current Business Suite preview has an unmarked dialog and an icon-only send button.
    native_submit=frame.get_by_role("dialog").locator('button[data-e2e="dm-new-send-media-btn"]:visible')
    submit=native_submit.or_(legacy_submit)
    if await submit.count():raise Conflict("Another native media preview is open")
    async with page.expect_file_chooser(timeout=4000) as event:
        await button.click(timeout=3000)
    picker=await event.value
    mime=file["mime"]
    if not accepts(await picker.element.get_attribute("accept"),mime):raise Conflict("Format unavailable in this conversation")

    async def authorized():
        selected=frame.locator(THREAD+'[aria-selected="true"]')
        work=journal.work_state(*runtime.scope,job["thread"])
        assigned=(work["revision"]==job["work_revision"] and work["state"]=="accepted") or (
            work["revision"]==job["work_revision"]+1 and work["state"]=="closed")
        return (assigned and work["operator"]==job["operator"] and on_inbox(page)
            and not await page.locator(VERIFICATION).first.is_visible() and not await frame.locator(VERIFICATION).first.is_visible()
            and await selected.count()==1 and await selected.get_attribute("data-conv-id")==job["thread"]
            and runtime.dispatch_access and await runtime.dispatch_access(job))
    if not await authorized():raise Conflict("Target or access changed")
    job["_click_attempted"]=True
    await picker.set_files({"name":"attachment."+TYPES[mime],"mimeType":mime,"buffer":file["content"]})
    # Some releases submit the file on selection; only a distinct native preview may be confirmed.
    try:
        await submit.first.wait_for(state="visible",timeout=5000)
    except BrowserTimeout:
        pass
    else:
        if await submit.count()!=1 or not await authorized():return
        await submit.click(timeout=3000)
        journal.submitted(job)
    try:
        # Closing the tab can cancel the native upload. As with text, the freshly
        # rendered bubble may not have its permanent ID or author link yet.
        async with asyncio.timeout(45):
            while True:
                try:
                    await sync_open_thread(frame,journal,*runtime.scope,runtime.owner,job["thread"],peer,latest_first=True)
                    await capture_media(frame,journal,*runtime.scope,job["thread"])
                except Conflict:
                    return None
                except (LookupError,ValueError,BrowserTimeout):
                    await asyncio.sleep(.75)
                    continue
                with closing(journal.connection()) as db:
                    rows=db.execute("""SELECT m.message,x.content FROM messages m JOIN message_media x USING(tenant,account,thread,message)
                        JOIN messages p USING(tenant,account,thread) WHERE m.tenant=? AND m.account=? AND m.thread=?
                        AND p.message=? AND m.position>p.position AND m.outgoing=1 AND x.mime=?
                        AND x.content IS NOT NULL LIMIT 3""",(*runtime.scope,job["thread"],previous,mime)).fetchall()
                hits=[r["message"] for r in rows if hashlib.sha256(r["content"]).hexdigest()==job["file_digest"]]
                if len(hits)==1:return SendReceipt(*runtime.scope,job["thread"],job["request"],hits[0])
                await asyncio.sleep(.5)
    except TimeoutError:
        return None
