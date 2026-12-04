"""Exercise the independent CRM and gateway trust boundaries with the same cases."""
import importlib.util
from pathlib import Path

import pytest
from direct_templates import graph_message

crm_path = Path(__file__).resolve().parents[2] / "beintaskbot-main" / "tenant_instagram_templates.py"
spec = importlib.util.spec_from_file_location("tenant_instagram_templates", crm_path)
crm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(crm)


def test_official_quick_reply_and_button_payloads():
    quick = {"kind": "quick_replies", "options": [{"type": "reply", "title": "Да"}]}
    buttons = {"kind": "buttons", "options": [{"type": "postback", "title": "Bəli"},
                                              {"type": "web_url", "title": "Support", "url": "https://example.com/help"}]}
    assert crm.validate("?", quick) == quick
    assert graph_message("?", quick) == {"text": "?", "quick_replies": [
        {"content_type": "text", "title": "Да", "payload": "crm_choice_1"}]}
    assert crm.validate("Next?", buttons) == buttons
    assert graph_message("Next?", buttons) == {"attachment": {"type": "template", "payload": {
        "template_type": "button", "text": "Next?", "buttons": [
            {"type": "postback", "title": "Bəli", "payload": "crm_choice_1"}, buttons["options"][1]]}}}


@pytest.mark.parametrize("validate", [crm.validate, graph_message])
@pytest.mark.parametrize("text,kind,options", [
    ("é" * 501, "quick_replies", [{"title": "Go", "type": "reply"}]),
    ("x" * 641, "buttons", [{"title": "Go", "type": "postback"}]),
    ("Next?", "quick_replies", [{"title": "x" * 21, "type": "reply"}]),
    ("Next?", "quick_replies", [{"title": "Go", "type": "reply"}] * 14),
    ("Next?", "quick_replies", [{"title": "Call", "type": "user_phone_number"}]),
    ("Next?", "buttons", [{"title": "Go", "type": "postback"}] * 4),
    ("Next?", "buttons", [{"title": "Go", "type": "postback", "payload": "injected"}]),
    ("Next?", "buttons", [{"title": "Go", "type": "web_url", "url": "https://user:pwd@example.com"}]),
    ("Next?", "buttons", [{"title": "Go", "type": "web_url", "url": "javascript:alert(0)"}]),
    ("Next?", "buttons", [{"title": "Go", "type": "web_url", "url": "https://example.com:broken"}]),
])
def test_reject_invalid_interactions(validate, text, kind, options):
    with pytest.raises(ValueError):
        validate(text, {"kind": kind, "options": options})
