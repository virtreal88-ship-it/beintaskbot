"""Read the ordinary rendered Direct conversation. No TikTok HTTP API or credentials."""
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


def normalize(raw, account_handle):
    result = []
    observed = {}
    owner = handle("/@" + account_handle)
    for msg in raw:
        key = MESSAGE_ID.fullmatch(msg.get("marker") or "")
        if not key or not isinstance(msg.get("body"),str) or not msg["body"].strip():
            raise ValueError("Text message lacks an observable identity or content")
        sender = handle(msg.get("sender") or "")
        row = {"id":key.group(1), "sender":sender, "outgoing":sender == owner,
               "text":msg["body"]}
        if row["id"] in observed:
            if observed[row["id"]] != row:
                raise ValueError("Conflicting rendered message")
            continue
        observed[row["id"]] = row
        result.append(row)
    return result


async def sync_open_thread(frame, journal, tenant, account, account_handle, thread, peer_handle):
    """Read one already opened thread from one coherent DOM snapshot. Do not infer missing history."""
    identifier(thread)
    previous = journal.checkpoint(tenant, account, thread)
    history = frame.locator(LIST + '[role="log"]')
    await history.wait_for(state="visible", timeout=10000)
    data = await history.evaluate("""(log, selectors) => {
      const selected = log.ownerDocument.querySelectorAll(selectors.thread + '[aria-selected="true"]');
      const entries = Array.from(log.querySelectorAll(selectors.item));
      return { thread: selected.length === 1 ? selected[0].getAttribute('data-conv-id') : null,
        rows: entries.flatMap(item => {
          const body = item.querySelector('[data-e2e="dm-new-message-text"]');
          if (!body) return [];
          return [{marker:item.querySelector('[id^="more-action-icon-msg-"]')?.id,
                   sender:item.querySelector('a[href*="/@"]')?.getAttribute('href'),
                   body:body.innerText}];
        })};
    }""", {"thread": THREAD, "item": ITEM})
    if data["thread"] != thread:
        raise Conflict("The selected conversation changed")
    rows = normalize(data["rows"], account_handle)
    if not rows:
        raise LookupError("No verifiable text history in view")
    peer = handle("/@" + peer_handle)
    incoming = {row["sender"] for row in rows if not row["outgoing"]}
    if peer == account_handle.lower() or incoming - {peer} or (previous is None and peer not in incoming):
        raise Conflict("The visible history does not confirm this peer")
    journal.page(tenant, account, thread, rows, previous=previous)
    return rows[-1]["id"]
