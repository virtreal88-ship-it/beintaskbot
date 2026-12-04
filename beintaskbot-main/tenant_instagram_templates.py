"""Validate the public, text-only choice editor before forwarding to the gateway."""
from urllib.parse import urlsplit


def validate(text, template):
    if not isinstance(text, str) or not text.strip() or len(text.encode()) > 1000:
        raise ValueError("invalid_template_text")
    if not isinstance(template, dict) or set(template) != {"kind", "options"}:
        raise ValueError("invalid_template")
    kind, options = template["kind"], template["options"]
    if kind not in ("quick_replies", "buttons") or not isinstance(options, list):
        raise ValueError("invalid_template")
    if not 1 <= len(options) <= (13 if kind == "quick_replies" else 3) or kind == "buttons" and len(text) > 640:
        raise ValueError("invalid_template")
    for item in options:
        if not isinstance(item, dict):
            raise ValueError("invalid_template_option")
        operation, title = item.get("type"), item.get("title")
        if operation not in (("reply",) if kind == "quick_replies" else ("web_url", "postback")):
            raise ValueError("invalid_template_option")
        if set(item) != ({"type", "title", "url"} if operation == "web_url" else {"type", "title"}):
            raise ValueError("invalid_template_option")
        if not isinstance(title, str) or not title.strip() or len(title) > 20 or any(ord(ch) < 32 for ch in title):
            raise ValueError("invalid_template_title")
        if operation == "web_url":
            url = item["url"]
            if not isinstance(url, str) or len(url.encode()) > 2000 or any(ch.isspace() or ord(ch) < 32 or ch == "\\" for ch in url):
                raise ValueError("invalid_template_url")
            dest = urlsplit(url)
            if dest.scheme != "https" or not dest.hostname or dest.username is not None or dest.password is not None:
                raise ValueError("invalid_template_url")
            _ = dest.port
    return template
