"""Build only the two interactive message forms offered by the Instagram Login composer."""
from urllib.parse import urlsplit


def graph_message(text, template):
    if not isinstance(text, str) or not text.strip() or len(text.encode()) > 1000:
        raise ValueError("invalid_template_text")
    if not isinstance(template, dict) or set(template) != {"kind", "options"}:
        raise ValueError("invalid_template")
    kind, options = template["kind"], template["options"]
    if kind not in ("quick_replies", "buttons") or not isinstance(options, list):
        raise ValueError("invalid_template")
    if not 1 <= len(options) <= (13 if kind == "quick_replies" else 3) or kind == "buttons" and len(text) > 640:
        raise ValueError("invalid_template")
    buttons = []
    for index, option in enumerate(options):
        if not isinstance(option, dict):
            raise ValueError("invalid_template_option")
        operation, title = option.get("type"), option.get("title")
        if not isinstance(title, str) or not title.strip() or len(title) > 20 or any(ord(ch) < 32 for ch in title):
            raise ValueError("invalid_template_title")
        if operation == "web_url" and kind == "buttons" and set(option) == {"type", "title", "url"}:
            url = option["url"]
            if not isinstance(url, str) or len(url.encode()) > 2000 or any(ch.isspace() or ord(ch) < 32 or ch == "\\" for ch in url):
                raise ValueError("invalid_template_url")
            dest = urlsplit(url)
            if dest.scheme != "https" or not dest.hostname or dest.username is not None or dest.password is not None:
                raise ValueError("invalid_template_url")
            _ = dest.port
            buttons.append({"type": operation, "title": title, "url": url})
        elif set(option) == {"type", "title"} and ((kind == "quick_replies" and operation == "reply") or (kind == "buttons" and operation == "postback")):
            field, value = ("content_type", "text") if operation == "reply" else ("type", "postback")
            buttons.append({field: value, "title": title, "payload": f"crm_choice_{index + 1}"})
        else:
            raise ValueError("invalid_template_option")
    if kind == "quick_replies":
        return {"text": text, "quick_replies": buttons}
    return {"attachment": {"type": "template", "payload": {"template_type": "button", "text": text, "buttons": buttons}}}
