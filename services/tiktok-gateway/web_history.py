"""Read the ordinary rendered Direct conversation. No TikTok HTTP API or credentials."""
import asyncio
import base64
import re
from urllib.parse import unquote, urlsplit

from journal import Conflict, identifier

ITEM = '[data-e2e="dm-new-chat-item"]'
LIST = '[data-e2e="dm-new-message-list"]'
THREAD = '[data-e2e="dm-new-conversation-item"][data-conv-id]'
MESSAGE_ID = re.compile(r"more-action-icon-msg-([0-9]{1,30})\Z")


def handle(link):
    url = urlsplit(link)
    if url.scheme not in ("", "https") or url.netloc not in ("", "www.tiktok.com"):
        raise ValueError("Unrecognised sender origin")
    match = re.fullmatch(r"/@([A-Za-z0-9._]{1,64})/?", unquote(url.path))
    if not match:
        raise ValueError("Missing sender identity")
    return match.group(1).lower()


class PendingMessageIdentity(ValueError):
    """The rendered bubble is present before its final ID or author link."""


def normalize(raw, account_handle):
    result = []
    observed = {}
    owner = handle("/@" + account_handle)
    for msg in raw:
        key = MESSAGE_ID.fullmatch(msg.get("marker") or "")
        if not msg.get("marker") or not msg.get("sender"):
            raise PendingMessageIdentity("Waiting for the rendered message identity")
        if not key or not isinstance(msg.get("body"),str) or not msg["body"].strip():
            raise ValueError("Text message lacks an observable identity or content")
        sender = handle(msg.get("sender") or "")
        row = {"id":key.group(1), "sender":sender, "outgoing":sender == owner,
               "text":msg["body"]}
        if msg.get("quote"):
            row["quote"]=msg["quote"][:6000]
            if re.fullmatch(r"[0-9]{1,30}",msg.get("quoted_id") or ""):
                row["quoted_id"]=msg["quoted_id"]
        if msg.get("kind") in ("audio","video","image","share","unsupported"):
            row["kind"]=msg["kind"]
            link=msg.get("share_url")
            if link and re.fullmatch(r"https://(?:www\.)?tiktok\.com/@[\w.-]+/video/[0-9]+",link):
                row["share_url"]=link
        if re.fullmatch(r"[0-9]{1,30}",msg.get("sender_uid") or ""):
            row["sender_uid"]=msg["sender_uid"]
        if msg.get("stamp"):
            row["stamp"] = msg["stamp"]
        if row["id"] in observed:
            if observed[row["id"]] != row:
                raise ValueError("Conflicting rendered message")
            continue
        observed[row["id"]] = row
        result.append(row)
    return result


async def visible_messages(history, thread, account_handle):
    data = await history.evaluate(r"""(log, selectors) => {
      const selected = log.ownerDocument.querySelectorAll(selectors.thread + '[aria-selected="true"]');
      const entries = Array.from(log.querySelectorAll(selectors.item));
      return { thread: selected.length === 1 ? selected[0].getAttribute('data-conv-id') : null,
        rows: entries.flatMap(item => {
          const body = item.querySelector('[data-e2e="dm-new-message-text"]');
          const audio=item.querySelector('audio');
          const video=item.querySelector('video');
          const photo=Array.from(item.querySelectorAll('img')).find(img=>!img.closest('a[href*="/@"],[class*="avatar" i]') && (img.closest('[data-e2e*="image"],[data-e2e*="photo"],[data-e2e*="sticker"]')||img.naturalWidth>=100));
          const share=Array.from(item.querySelectorAll('a[href*="/video/"]')).find(a=>a.hostname==='www.tiktok.com'||a.hostname==='tiktok.com');
          const unavailable=/not supported|isn.t supported|unsupported|mobile app|не поддержив|мобильн|dəstəklənmir/i;
          const placeholder=(!body || /^\s*\[/.test(body.innerText) ||
              /^\s*(этот тип сообщения|this (type of )?message (type )?is)/i.test(body.innerText)) && unavailable.test(item.innerText);
          const attachment=item.querySelector('[data-e2e*="attachment"],[data-e2e*="media-card"],[data-e2e*="voice"],[data-e2e*="audio-message"]');
          const kind=audio?'audio':video?'video':share?'share':placeholder?'unsupported':photo?'image':attachment?'unsupported':null;
          if (!body && !kind) return [];
          // Missing identity on a transient bubble must never advance the cursor.
          const author=item.querySelector('a[href*="/@"]:not([href*="/video/"])');
          const marker=item.querySelector('[id^="more-action-icon-msg-"]')?.id;
          const quote=item.querySelector('[data-e2e="dm-quoted-message"],[data-e2e="reply-message-content"],blockquote');
          const sharedUrl=share?share.origin+share.pathname:null;
          return [{marker,kind,quote:quote?.innerText,quoted_id:quote?.getAttribute("data-message-id"),share_url:sharedUrl,sender:author?.getAttribute('href'),sender_uid:author?.getAttribute("data-user-id"),
                   stamp:item.querySelector("time[datetime]")?.dateTime, body:body?.innerText?.trim()?body.innerText:({audio:"[Audio]",video:"[Video]",image:"[Photo]",share:"[TikTok]",unsupported:"[TikTok: unsupported attachment]"}[kind])}];
        })};
    }""", {"thread": THREAD, "item": ITEM})
    if data["thread"] != thread:
        raise Conflict("The selected conversation changed")
    rows = normalize(data["rows"], account_handle)
    if not rows:
        raise LookupError("No verifiable text history in view")
    return rows


async def capture_media(frame, journal, tenant, account, thread):
    """Read one displayed attachment through the logged-in browser with its ordinary CORS rules."""
    pending = await asyncio.to_thread(journal.missing_media,tenant,account,thread)
    if not pending:
        return
    value = await frame.locator(LIST).evaluate(r"""async (log,args)=>{
      const selected=()=>document.querySelector(args.selector+'[aria-selected="true"]')?.getAttribute('data-conv-id')===args.thread;
      if(!selected())return null;
      const deadline=performance.now()+3000;
      for(const item of Array.from(log.querySelectorAll(args.item)).reverse()){
        if(performance.now()>=deadline||!selected())return null;
        const id=item.querySelector('[id^="more-action-icon-msg-"]')?.id.split('-').pop();
        if(!args.ids.includes(id))continue;
        const el=item.querySelector('audio, video')||Array.from(item.querySelectorAll('img')).find(i=>!i.closest('a[href*="/@"],[class*="avatar" i]'));
        const src=el?.currentSrc||el?.src||el?.querySelector('source[src]')?.src;
        if(!src)continue;
        const url=new URL(src,location.href);
        if(url.protocol!=='blob:' && !(url.protocol==='https:' && /(^|[.])(tiktok\.com|tiktokcdn\.com|tiktokcdn-us\.com|tiktokcdn-eu\.com|byteoversea\.com)$/.test(url.hostname)))continue;
        const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),Math.max(1,deadline-performance.now()));
        try{
          const res=await fetch(url,{signal:controller.signal,redirect:'error'});
          if(!res.ok||!res.body)continue;
          let mime=(res.headers.get('Content-Type')||'').split(';')[0].trim().toLowerCase();
          // Business Suite can render a decoded photo from an untyped local Blob.
          const untyped=url.protocol==='blob:' && (!mime || mime==='application/octet-stream');
          const untypedImage=untyped && el.tagName==='IMG' && el.naturalWidth>0;
          const untypedVideo=untyped && el.tagName==='VIDEO' && el.videoWidth>0 && el.readyState>=1;
          const maxBytes=12*1024*1024;
          if(Number(res.headers.get('content-length'))>maxBytes) {await res.body.cancel();continue;}
          if(!untypedImage && !untypedVideo && !['audio/mpeg','audio/mp4','audio/ogg','audio/wav','audio/webm','video/mp4','video/webm','image/jpeg','image/png','image/webp','image/gif'].includes(mime))continue;
          const reader=res.body.getReader(),chunks=[];let size=0;
          for(;;){const {done,value}=await reader.read();if(done)break;size+=value.length;
            if(size>maxBytes){await reader.cancel();break;}chunks.push(value);}
          if(!selected())return null;
          if(!size || size>maxBytes)continue;
          const blob=new Blob(chunks);
          if(untypedImage){
            const magic=String.fromCharCode(...new Uint8Array(await blob.slice(0,12).arrayBuffer()));
            if(magic.startsWith('RIFF') && magic.slice(8,12)==='WEBP')mime='image/webp';
            else if(magic.startsWith('\x89PNG\r\n\x1a\n'))mime='image/png';
            else if(magic.startsWith('\xff\xd8\xff'))mime='image/jpeg';
            else if(magic.startsWith('GIF87a') || magic.startsWith('GIF89a'))mime='image/gif';
            else continue;
          }
          if(untypedVideo){
            const magic=new Uint8Array(await blob.slice(0,12).arrayBuffer());
            if(String.fromCharCode(...magic.slice(4,8))==='ftyp')mime='video/mp4';
            else if(magic[0]===0x1a && magic[1]===0x45 && magic[2]===0xdf && magic[3]===0xa3)mime='video/webm';
            else continue;
          }
          const data=await new Promise((ok,fail)=>{const r=new FileReader();r.onload=()=>ok(r.result.split(',')[1]);r.onerror=fail;r.readAsDataURL(blob);});
          return {id,mime,data};
        }catch{continue;}finally{clearTimeout(timer);}
      }
      return null;
    }""",{"thread":thread,"ids":list(pending),"item":ITEM,"selector":THREAD})
    if value:
        await asyncio.to_thread(journal.save_media,tenant,account,thread,value["id"],value["mime"],
                                base64.b64decode(value["data"],validate=True))


async def scroll(locator, direction):
    """Move within the visible list, retaining half a viewport for an overlap check."""
    return await locator.evaluate("""async (node, direction) => {
      let box = node;
      while (box && !(box.clientHeight && box.scrollHeight > box.clientHeight &&
                     /(auto|scroll|overlay)/.test(getComputedStyle(box).overflowY))) {
        box = box.parentElement;
      }
      if (!box) return false;
      const top = box.scrollTop, amount = Math.max(1, Math.floor(box.clientHeight / 2));
      const next = {first:0,last:box.scrollHeight,older:top-amount,newer:top+amount}[direction];
      box.scrollTo({top:next,behavior:'instant'});
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      return Math.abs(top-box.scrollTop) > 0.5;
    }""", direction)


def prepend_window(older, newer):
    """Join virtualized windows by exact shared IDs in the same contiguous order."""
    boundary = newer[0]["id"]
    start = next((i for i, row in enumerate(older) if row["id"] == boundary), None)
    if start is None:
        raise Conflict("No verified overlap between history windows")
    overlap = min(len(older) - start, len(newer))
    if older[start:start + overlap] != newer[:overlap]:
        raise Conflict("History changed during pagination")
    # Keep the newest boundary of the original read when more messages arrive.
    return older[:start] + newer


async def sync_open_thread(frame, journal, tenant, account, account_handle, thread, peer_handle,
                           *, backfill=False, max_windows=80, remember_peer=False, latest_first=False):
    """Read toward the saved anchor, optionally through the oldest rendered text."""
    identifier(thread)
    previous = journal.checkpoint(tenant, account, thread)
    backfill = backfill or (previous is None and not latest_first)
    history = frame.locator(LIST + '[role="log"]')
    await history.wait_for(state="visible", timeout=10000)
    messages = history.locator(ITEM)
    await messages.first.wait_for(state="visible", timeout=5000)
    # Business Suite nests its virtual scroller inside the log.
    import time
    training_started=time.time_ns()//1000
    await scroll(messages.first, "last")
    rows = await visible_messages(history, thread, account_handle)
    async with asyncio.timeout(45):
        for _ in range(max_windows):
            if not backfill and (previous is None or any(row["id"] == previous for row in rows)):
                break
            moved = await scroll(messages.first, "older")
            if not moved:
                # Give an asynchronously prepended page a chance to render at the edge.
                await asyncio.sleep(0.35)
            extended = prepend_window(await visible_messages(history, thread, account_handle), rows)
            if not moved and len(extended) == len(rows):
                break
            if len(extended) > 20000:
                raise Conflict("History exceeds the bounded sync window")
            rows = extended
        else:
            raise Conflict("History window budget exhausted before reaching the boundary")
    incoming = {row["sender"] for row in rows if not row["outgoing"]}
    peer = handle("/@" + peer_handle) if peer_handle else next(iter(incoming), None)
    if (len(incoming) > 1 or peer == account_handle.lower() or (peer and incoming - {peer})
            or (previous is None and peer_handle and peer not in incoming)):
        raise Conflict("The visible history does not confirm this peer")
    await asyncio.to_thread(journal.page, tenant, account, thread, rows, previous=previous, recent=latest_first,
                            training_observation=(peer,training_started) if previous and peer_handle and peer else None)
    if remember_peer and peer:
        await asyncio.to_thread(journal.bind_peer, tenant, account, thread, peer)
    return rows[-1]["id"]


async def conversation_window(nodes):
    return await nodes.evaluate_all("""nodes => nodes.map(row => [
        row.getAttribute('data-conv-id'),
        row.querySelector('[data-e2e="dm-new-conversation-nickname"]')?.innerText || '',
        (row.innerText || '').slice(0,1500) + '|' + (row.querySelector('time[datetime]')?.dateTime || ''),
        row.querySelector('time[datetime]')?.dateTime || null
    ])""")


async def inbox_head(frame, journal, tenant, account, *, track_new=False):
    nodes = frame.locator(THREAD)
    await nodes.first.wait_for(state="visible", timeout=10000)
    await scroll(nodes.first, "first")
    rows = await conversation_window(nodes)
    await asyncio.to_thread(journal.observe_threads, tenant, account, rows, enqueue_new=True, front=True, track_new=track_new)
    return list(dict.fromkeys(row[0] for row in rows))


async def sync_thread_list(frame, journal, tenant, account, *, max_windows=80, enqueue_new=False, recent_only=False):
    """Upsert observed conversations. A partial or inaccessible list never removes existing rows."""
    nodes = frame.locator(THREAD)
    first = nodes.first
    await first.wait_for(state="visible", timeout=10000)
    await scroll(first, "first")
    seen = set()
    previous = set()
    unchanged = 0
    head_keys = None
    async with asyncio.timeout(45):
        windows = min(max_windows, 6) if recent_only else max_windows
        for index in range(windows):
            raw = await conversation_window(nodes)
            keys = {entry[0] for entry in raw}
            if not keys or previous and not keys.intersection(previous):
                raise Conflict("Conversation list changed without an overlapping window")
            changed = await asyncio.to_thread(journal.observe_threads, tenant, account, raw, enqueue_new=enqueue_new)
            seen.update(keys)
            if head_keys is None:
                head_keys=keys
            if recent_only and index + 1 == windows:
                # A scheduled recent pass is complete at its chosen boundary.
                # The periodic directory scan continues to require the actual end.
                return len(seen)
            if recent_only and not keys.intersection(head_keys):
                unchanged=0 if changed else unchanged+1
                if unchanged>=2:
                    return len(seen)
            previous = keys
            if not await scroll(first, "newer"):
                await asyncio.sleep(0.35)
                current = await nodes.evaluate_all("nodes => nodes.map(row => row.getAttribute('data-conv-id'))")
                if set(current) == keys and not await scroll(first, "newer"):
                    return len(seen)
        raise Conflict("Conversation list exceeds the bounded sync window")


async def open_thread(frame, thread, *, max_windows=80):
    """Select the exact conversation, including a row initially outside a virtualized viewport."""
    identifier(thread)
    escaped = "".join("\\" + format(ord(char), "x") + " " for char in thread)
    target = frame.locator(THREAD + f'[data-conv-id="{escaped}"]')
    nodes = frame.locator(THREAD)
    await nodes.first.wait_for(state="visible", timeout=10000)
    if not await target.is_visible():
        await scroll(nodes.first, "first")
    async with asyncio.timeout(30):
        for _ in range(max_windows):
            if await target.count() == 1:
                if await target.get_attribute("aria-selected") != "true":
                    old_marker = frame.locator(LIST + ' [id^="more-action-icon-msg-"]').first
                    old_id = await old_marker.get_attribute("id") if await old_marker.count() else None
                    await target.click(timeout=5000)
                    await frame.locator(THREAD + f'[data-conv-id="{escaped}"][aria-selected="true"]').wait_for(timeout=5000)
                    if old_id and MESSAGE_ID.fullmatch(old_id):
                        await frame.locator(LIST + f' [id="{old_id}"]').wait_for(state="detached", timeout=5000)
                return
            if not await scroll(nodes.first, "newer"):
                break
    raise LookupError("Pilot conversation unavailable")


class BrowserPilotTransport:
    """One admitted account and test recipient. The caller supplies an authenticated browser context."""

    def __init__(self, open_inbox, account_handle, thread, peer_handle, *, send_with_receipt=None):
        self.open_inbox = open_inbox
        self.owner = handle("/@" + account_handle)
        self.thread = identifier(thread)
        self.peer = handle("/@" + peer_handle)
        self.send_with_receipt = send_with_receipt

    async def run(self, journal, job):
        scope = job["tenant"], job["account"]
        async with self.open_inbox(*scope) as (frame, verified_handle):
            if self.owner != handle("/@" + verified_handle):
                raise Conflict("Unexpected active TikTok account")
            sending = job["kind"] == "send"
            if sending and (not self.send_with_receipt or job["thread"] != self.thread):
                raise Conflict("Test recipient or send capability unavailable")
            if not sending:
                await sync_thread_list(frame, journal, *scope)
            await open_thread(frame, self.thread)
            await sync_open_thread(frame, journal, *scope, self.owner, self.thread, self.peer)
            if sending:
                receipt = await self.send_with_receipt(frame, job)
                # Preserve correlated evidence even if the browser closes before displaying the echo.
                await asyncio.to_thread(journal.complete_send, job, receipt)
                await sync_open_thread(frame, journal, *scope, self.owner, self.thread, self.peer)
                return receipt
