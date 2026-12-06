"""Zernio TikTok adapter: bounded transport + exact-account webhook parsing.

The caller owns authorization, durable deduplication, delivery reconciliation,
and blob storage. No operation retries automatically, including reads.
"""
from dataclasses import dataclass, field
from datetime import datetime, timezone
from hashlib import sha256
import hmac
import json
import re
from urllib.parse import quote, urlsplit

import aiohttp


API = "https://zernio.com/api/v1"
MAX_EVENT = 128 * 1024
MAX_RESPONSE = 2 * 1024 * 1024
EVENTS = frozenset(("message.received", "message.sent", "comment.received"))
SENT_VIA = frozenset(("human", "api", "broadcast", "sequence", "workflow", "comment_automation", "bulk-api"))


class ProtocolError(ValueError):
    pass


class APIError(RuntimeError):
    def __init__(self, status, code, *, uncertain=False, retry_after=None):
        self.status, self.code = status, code
        self.uncertain, self.retry_after = uncertain, retry_after
        super().__init__(f"Zernio: {status or 'transport'} ({code})")


def _object(value):
    if not isinstance(value, dict):
        raise ProtocolError("invalid_object")
    return value


def _id(value, *, optional=False):
    if value is None and optional:
        return None
    if not isinstance(value, str) or not 1 <= len(value) <= 1024 or any(ch.isspace() or ord(ch) <= 31 or ord(ch) == 127 for ch in value):
        raise ProtocolError("invalid_id")
    return value


def _date(value):
    if not isinstance(value, str) or not 10 <= len(value) <= 40:
        raise ProtocolError("invalid_timestamp")
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if stamp.tzinfo is not None:
            return stamp.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        pass
    raise ProtocolError("invalid_timestamp")


def _text(value, *, limit=24000, optional=False):
    if value is None and optional:
        return None
    if not isinstance(value, str) or len(value) > limit:
        raise ProtocolError("invalid_text")
    return value


def _pairs(pairs):
    result = {}
    for key, val in pairs:
        if key in result:
            raise ProtocolError("duplicate_json_key")
        result[key] = val
    return result


def _decode(raw):
    try:
        return _object(json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs))
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        raise ProtocolError("invalid_json") from None


def _link(value):
    if not isinstance(value, str) or not value or len(value) > 4096 or any(ch.isspace() or ord(ch) < 32 for ch in value) or "\\" in value:
        return None
    try:
        url = urlsplit(value)
        if url.scheme == "https" and url.hostname and not (url.username or url.password) and url.port in (None, 443):
            return value
    except ValueError:
        pass
    return None


@dataclass(frozen=True)
class Attachment:
    # A remote locator is metadata only: never fetch it with a Zernio credential,
    # never fetch it with an unrestricted HTTP client, never log its signature.
    kind: str
    remote_url: str | None = field(repr=False)
    mime: str | None = None


@dataclass(frozen=True)
class Message:
    conversation_id: str
    message_id: str
    platform_message_id: str
    direction: str
    sent_at: datetime
    text: str | None = field(repr=False)
    sender_id: str
    participant_id: str | None
    sent_via: str | None
    quote_id: str | None
    attachments: tuple[Attachment, ...]
    metadata_type: str | None
    standby: bool
    participant_name: str | None = field(default=None,repr=False)
    participant_username: str | None = field(default=None,repr=False)


@dataclass(frozen=True)
class Comment:
    post_id: str
    comment_id: str
    zernio_post_id: str | None
    author_id: str
    text: str = field(repr=False)
    created_at: datetime
    parent_id: str | None
    own: bool | None
    ad: bool


@dataclass(frozen=True)
class Event:
    event_id: str
    kind: str
    account_id: str | None
    occurred_at: datetime
    item: Message | Comment | None
    test: bool
    truncated: bool


def _participant_label(value, *, opaque, username=False):
    from unicodedata import category

    if not isinstance(value,str) or len(value)>256:
        return None
    value=value.strip()
    if username:
        value=value.removeprefix("@")
        if not re.fullmatch(r"[A-Za-z0-9_.]{1,64}",value):
            return None
    if (not value or any(category(c).startswith("C") for c in value)
            or value.casefold() in opaque or "://" in value
            or re.fullmatch(r"(?:[0-9]{10,}|[a-fA-F0-9]{24,})",value)):
        return None
    return value


def _parse_message(data, kind):
    m = _object(data.get("message"))
    conv = _object(data.get("conversation"))
    target = _id(m.get("conversationId"))
    if conv.get("id", target) != target:
        raise ProtocolError("conversation_mismatch")
    direction = "incoming" if kind == "message.received" else "outgoing"
    if m.get("platform") != "tiktok" or m.get("direction") != direction:
        raise ProtocolError("message_scope_mismatch")
    sender = _object(m.get("sender"))
    items = m.get("attachments")
    if not isinstance(items, list) or len(items) > 32:
        raise ProtocolError("invalid_attachments")
    assets = []
    for raw in items:
        item = _object(raw)
        tag = item.get("type")
        if not isinstance(tag, str):
            raise ProtocolError("invalid_attachment")
        media_type = tag if tag in {"image", "video", "file", "sticker", "audio", "share"} else "unsupported"
        assets.append(Attachment(media_type, _link(item.get("url")), _text(item.get("mimeType"), limit=128, optional=True)))
    meta = _object(data["metadata"]) if data.get("metadata") is not None else {}
    sent_via = m.get("sentVia")
    if direction == "incoming" and sent_via is not None:
        raise ProtocolError("invalid_attribution")
    sender_id=_id(sender.get("id"))
    participant_id=_id(conv.get("participantId"),optional=True)
    name=username=None
    # Generic Zernio message.received schema documents both fields as
    # optional. Never format a native key, business sender or guess as a name.
    if direction=="incoming" and sender_id==participant_id and meta.get("standby") is not True:
        opaque={value.casefold() for value in (target,sender_id)}
        name=_participant_label(sender.get("name"),opaque=opaque)
        username=_participant_label(sender.get("username"),opaque=opaque,username=True)
    return Message(target, _id(m.get("id")), _id(m.get("platformMessageId")), direction,
                   _date(m.get("sentAt")), _text(m.get("text"), optional=True),
                   sender_id,participant_id,
                   sent_via if isinstance(sent_via, str) and sent_via in SENT_VIA else None,
                   _id(meta.get("quotedMessageId"), optional=True), tuple(assets),
                   _text(meta.get("messageType"), limit=128, optional=True), meta.get("standby") is True,name,username)


def _parse_comment(data):
    comment = _object(data.get("comment"))
    post = _object(data.get("post"))
    author = _object(comment.get("author"))
    native_post = _id(comment.get("platformPostId"))
    native_comment = _id(comment.get("id"))
    internal = _id(comment.get("postId"), optional=True)
    parent = _id(comment.get("parentCommentId"), optional=True)
    reply, own = comment.get("isReply"), author.get("isOwnAccount")
    if (comment.get("platform") != "tiktok" or post.get("platformPostId") != native_post
            or post.get("id") != internal or type(reply) is not bool or reply != bool(parent)
            or native_comment == parent or "isOwnAccount" in author and type(own) is not bool):
        raise ProtocolError("comment_scope_mismatch")
    return Comment(native_post, native_comment, internal, _id(author.get("id")),
                   _text(comment.get("text")), _date(comment.get("createdAt")),
                   parent, own, comment.get("ad") is not None)


def verify_webhook(raw, *, secret, signature, header_id, header_event, account_id):
    """Verify bytes and require the caller's configured exact Zernio account."""
    if isinstance(secret, str):
        secret = secret.encode()
    if (not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_EVENT
            or not isinstance(secret, bytes) or len(secret) < 32
            or not isinstance(signature, str) or not re.fullmatch(r"[0-9a-f]{64}", signature)
            or not hmac.compare_digest(hmac.new(secret, raw, sha256).hexdigest(), signature)):
        raise ProtocolError("invalid_signature")
    data = _decode(raw)
    event_id, kind = _id(data.get("id")), _id(data.get("event"))
    if (event_id, kind) != (header_id, header_event):
        raise ProtocolError("envelope_mismatch")
    if any(key in data and type(data[key]) is not bool for key in ("test", "truncated")):
        raise ProtocolError("invalid_event_flags")
    at = _date(data.get("timestamp"))
    # The test envelope can contain synthetic accounts; it is never passed as
    # a business event. All non-test events require local account binding.
    test = data.get("test") is True or kind == "webhook.test"
    truncated = data.get("truncated") is True
    if test:
        return Event(event_id, kind, None, at, None, True, truncated)
    if kind not in EVENTS:
        raise ProtocolError("unsupported_event")
    account = _object(data.get("account"))
    observed = _id(account.get("accountId", account.get("id")) if kind == "comment.received" else account.get("accountId"))
    if observed != _id(account_id) or (account.get("id") not in (None, observed)) or account.get("platform", "tiktok") != "tiktok":
        raise ProtocolError("account_mismatch")
    item = _parse_comment(data) if kind == "comment.received" else _parse_message(data, kind)
    return Event(event_id, kind, observed, at, item, False, truncated)


def _path(value):
    value = _id(value)
    if value in (".", "..") or any(char in value for char in ("/", "\\", "%", "?", "#")):
        raise ProtocolError("unsafe_path_id")
    return quote(value, safe="")


def _paging(limit, cursor):
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ProtocolError("invalid_limit")
    params = {"limit": str(limit)}
    if cursor is not None:
        params["cursor"] = _text(cursor, limit=8192)
        if not cursor:
            raise ProtocolError("invalid_cursor")
    return params


class ZernioClient:
    """Caller must pass a trusted session (normal default: trust_env=False)."""

    def __init__(self, session, api_key, account_id):
        if not isinstance(api_key, str) or not re.fullmatch(r"[\x21-\x7e]{16,2048}", api_key):
            raise ProtocolError("invalid_credential")
        self._session, self._api_key = session, api_key
        self.account_id = _id(account_id)

    async def _request(self, method, path, *, params=None, payload=None, data=None, key=None):
        headers = {"Authorization": f"Bearer {self._api_key}", "Accept": "application/json"}
        if key is not None:
            if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", key):
                raise ProtocolError("invalid_idempotency_key")
            headers["Idempotency-Key"] = key
        mutation = method != "GET"
        kwargs = {"params": params, "headers": headers, "allow_redirects": False,
                  "timeout": aiohttp.ClientTimeout(total=12)}
        if data is not None:
            kwargs["data"] = data
        if payload is not None:
            kwargs["json"] = payload
        try:
            async with self._session.request(method, API + path, **kwargs) as response:
                body = bytearray()
                async for chunk in response.content.iter_chunked(8192):
                    body.extend(chunk)
                    if len(body) > MAX_RESPONSE:
                        raise ProtocolError("oversized_response")
                status = response.status
                value = _decode(bytes(body)) if body else {}
                if 200 <= status < 300:
                    if value.get("success") is False:
                        raise APIError(status, "unconfirmed_response", uncertain=mutation)
                    return value
                retry = response.headers.get("Retry-After")
                if not isinstance(retry, str) or not re.fullmatch(r"[0-9]{1,7}", retry):
                    retry = None
                code = value.get("code")
                if not isinstance(code, str) or not re.fullmatch(r"[A-Za-z0-9_]{1,80}", code):
                    code = "provider_error"
                raise APIError(status, code, uncertain=mutation and (status >= 500 or status in (408, 409) or 300 <= status < 400),
                               retry_after=int(retry) if retry is not None else None)
        except (aiohttp.ClientError, TimeoutError, ProtocolError):
            raise APIError(None, "unconfirmed_response", uncertain=mutation) from None

    async def list_accounts(self):
        return await self._request("GET", "/accounts", params={"platform": "tiktok"})

    async def list_conversations(self, *, limit=50, cursor=None):
        return await self._request("GET", "/inbox/conversations",
                                   params={"accountId": self.account_id, **_paging(limit, cursor)})

    async def get_conversation(self, conversation_id):
        """Scoped read; a successful metadata response is not a send permit."""
        thread = _id(conversation_id)
        result = await self._request("GET", f"/inbox/conversations/{_path(thread)}",
                                     params={"accountId": self.account_id})
        row = _object(result.get("data"))
        if (row.get("id") != thread or row.get("accountId") != self.account_id
                or row.get("platform") != "tiktok"):
            raise ProtocolError("conversation_identity_mismatch")
        _id(row.get("participantId"))
        return row

    async def list_messages(self, conversation_id, *, limit=50, cursor=None):
        return await self._request("GET", f"/inbox/conversations/{_path(conversation_id)}/messages",
                                   params={"accountId": self.account_id, "sortOrder": "desc", **_paging(limit, cursor)})

    async def send_message(self, conversation_id, *, key, text=None, image=None, mime=None):
        path = f"/inbox/conversations/{_path(conversation_id)}/messages"
        if not key:
            raise ProtocolError("idempotency_required")
        if image is None:
            if mime is not None or not isinstance(text, str) or not text.strip() or len(text) > 6000:
                raise ProtocolError("invalid_text")
            return await self._request("POST", path, key=key, payload={"accountId": self.account_id, "message": text})
        if text is not None or not isinstance(image, bytes) or not 0 < len(image) <= 3_000_000:
            raise ProtocolError("invalid_image")
        if mime == "image/jpeg" and image.startswith(b"\xff\xd8\xff"):
            name = "image.jpg"
        elif mime == "image/png" and image.startswith(b"\x89PNG\r\n\x1a\n"):
            name = "image.png"
        else:
            raise ProtocolError("invalid_image")
        form = aiohttp.FormData()
        form.add_field("accountId", self.account_id)
        form.add_field("file", image, filename=name, content_type=mime)
        return await self._request("POST", path, key=key, data=form)

    async def list_comments(self, post_id, *, parent_id=None, limit=25, cursor=None):
        params = {"accountId": self.account_id, **_paging(limit, cursor)}
        if parent_id is not None:
            params["commentId"] = _id(parent_id)
        return await self._request("GET", f"/inbox/comments/{_path(post_id)}", params=params)

    async def reply_comment(self, post_id, comment_id, *, text, key):
        if not key or not isinstance(text, str) or not text.strip() or len(text) > 1000:
            raise ProtocolError("invalid_comment_reply")
        return await self._request("POST", f"/inbox/comments/{_path(post_id)}", key=key,
                                   payload={"accountId": self.account_id, "commentId": _id(comment_id), "message": text})

    async def comment_action(self, post_id, comment_id, action, *, own=None):
        actions = {"like": ("POST", "/like"), "unlike": ("DELETE", "/like"),
                   "hide": ("POST", "/hide"), "unhide": ("DELETE", "/hide"),
                   "pin": ("POST", "/pin"), "unpin": ("DELETE", "/pin"),
                   "delete": ("DELETE", "")}
        if action not in actions or action == "delete" and own is not True:
            raise ProtocolError("unsupported_comment_action")
        method, suffix = actions[action]
        fields = {"accountId": self.account_id}
        return await self._request(method, f"/inbox/comments/{_path(post_id)}/{_path(comment_id)}{suffix}",
                                   **({"payload": fields} if method == "POST" else {"params": fields}))
