"""Provider wire adapter for the documented Мои Звонки REST and webhook API.

No provider traffic, subscription writes, or public listener are enabled here.
A deployment must provision an authenticated test ingress and resolve its
tenant/connection on the server; the JSON account ID is only a consistency check.
"""
from datetime import datetime, timezone
from hashlib import sha256
from hmac import compare_digest
import json
import re
from urllib.parse import urlsplit

from tenant_moizvonki_calls import CallEvent, CallEventError, ingest, normalize_phone


_FINISH = "call.finish"
_LIMIT = 32 * 1024
_DIGITS = re.compile(r"[0-9]{1,19}\Z")
_TOKEN = re.compile(r"[A-Za-z0-9_-]{32,128}\Z")
_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
_IGNORED = {"call.start", "call.answer", "sms.message"}


class ProviderAccessError(PermissionError):
    pass


class ExistingSubscriptionError(ValueError):
    pass


def callback_digest(token):
    if not isinstance(token, str) or not _TOKEN.fullmatch(token):
        raise ProviderAccessError("invalid_callback_credential")
    return sha256(token.encode("ascii")).hexdigest()


def verify_callback(expected_digest, presented_token):
    if not isinstance(expected_digest, str) or not _DIGEST.fullmatch(expected_digest):
        raise ProviderAccessError("callback_not_configured")
    if not compare_digest(expected_digest, callback_digest(presented_token)):
        raise ProviderAccessError("invalid_callback_credential")


def _number(value, *, maximum=9223372036854775807):
    if type(value) is int:
        number = value
    elif isinstance(value, str) and _DIGITS.fullmatch(value):
        number = int(value)
    else:
        raise CallEventError("invalid_provider_number")
    if not 0 <= number <= maximum:
        raise CallEventError("invalid_provider_number")
    return number


def _id(value):
    if (number := _number(value)) == 0:
        raise CallEventError("invalid_provider_id")
    return str(number)


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise CallEventError("duplicate_provider_field")
        result[key] = value
    return result


def _bad_constant(_value):
    raise CallEventError("invalid_provider_json")


def _read_json(body):
    if not isinstance(body, bytes) or not 0 < len(body) <= _LIMIT:
        raise CallEventError("invalid_webhook_size")
    try:
        payload = json.loads(body.decode("utf-8"), object_pairs_hook=_unique_object,
                             parse_constant=_bad_constant)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise CallEventError("invalid_provider_json") from error
    if not isinstance(payload, dict):
        raise CallEventError("invalid_provider_json")
    return payload


def _https_url(value, *, allow_query=True):
    if not isinstance(value, str) or not 0 < len(value) <= 4096:
        return None
    if any(ord(char) <= 32 or ord(char) >= 127 for char in value) or "\\" in value:
        return None
    try:
        target = urlsplit(value)
        if (target.scheme != "https" or not target.hostname or target.username is not None
                or target.password is not None or target.port not in (None, 443)
                or target.fragment or (not allow_query and target.query)):
            return None
    except ValueError:
        return None
    if not re.fullmatch(r"[a-z0-9.-]+", target.hostname) or target.hostname.endswith("."):
        return None
    return target


def finish_event(body, *, expected_account_id, expected_digest, presented_token, azerbaijan=False):
    """Validate the documented POST envelope; return only a normalized event."""
    verify_callback(expected_digest, presented_token)
    envelope = _read_json(body)
    webhook, event = envelope.get("webhook"), envelope.get("event")
    if not isinstance(webhook, dict):
        raise CallEventError("invalid_webhook_metadata")
    if _id(webhook.get("account_id")) != _id(expected_account_id):
        raise ProviderAccessError("callback_account_not_bound")
    action = webhook.get("action")
    if not isinstance(action, str):
        raise CallEventError("invalid_webhook_action")
    if action in _IGNORED:
        return None
    if action != _FINISH:
        raise CallEventError("invalid_webhook_action")
    # Some relays wrap the one event in an array. Never consume an arbitrary
    # batch under credentials verified for just this envelope.
    if isinstance(event, list) and len(event) == 1:
        event = event[0]
    if not isinstance(event, dict) or _number(event.get("event_type"), maximum=32) != 4:
        raise CallEventError("invalid_finish_event")
    start = _number(event.get("start_time"), maximum=4102444800)
    end = _number(event.get("end_time"), maximum=4102444800)
    if not 946684800 <= start <= end:
        raise CallEventError("invalid_call_time")
    direction = _number(event.get("direction"), maximum=1)
    answered = _number(event.get("answered"), maximum=1)
    duration = _number(event.get("duration"), maximum=86400)
    employee = webhook.get("user_id")
    label = event.get("client_name")
    label = "".join(ch for ch in label[:400] if ch.isprintable()).strip()[:180] if isinstance(label,str) else ""
    return CallEvent(
        external_id="db:" + _id(event.get("db_call_id")),
        customer_phone=normalize_phone(event.get("client_number"), azerbaijan=azerbaijan),
        occurred_at=datetime.fromtimestamp(start, timezone.utc),
        direction="outgoing" if direction else "incoming",
        status="answered" if answered else "missed",
        duration_seconds=duration,
        employee_ref="user:" + _id(employee) if employee not in (None, "") else None,
        customer_name=label or None,
        # Never store the callback's URL. Playback may later resolve the
        # authoritative provider row by db_call_id after authorizing the viewer.
        recording_available=bool(answered and _https_url(event.get("recording"))),
    )


def receive_finish(cur, *, tenant_id, connection_id, expected_account_id, expected_digest,
                   presented_token, body, azerbaijan=False):
    """Ingest within the caller's transaction. Respond only after commit."""
    event = finish_event(body, expected_account_id=expected_account_id,
                         expected_digest=expected_digest, presented_token=presented_token,
                         azerbaijan=azerbaijan)
    if event is None:
        return None
    return ingest(cur, tenant_id=tenant_id, connection_id=connection_id,
                  event=event, azerbaijan=azerbaijan)


def finish_subscription_plan(current_hooks, callback_url):
    """Return a proposed REST payload, never write or replace an existing URL.

    Use an authoritative webhook.list response. The operator must either retain
    the current recipient or explicitly choose a fan-out or a migration.
    """
    if not isinstance(current_hooks, dict):
        raise ValueError("invalid_subscription_list")
    target = _https_url(callback_url)
    if target is None or not target.path or target.path == "/":
        raise ValueError("invalid_callback_url")
    if _FINISH in current_hooks:
        current = current_hooks[_FINISH]
        if current != callback_url:
            raise ExistingSubscriptionError("call_finish_already_subscribed")
        return None
    return {"action": "webhook.subscribe", "hooks": {_FINISH: callback_url}}


def recording_lookup_plan(external_id):
    if not isinstance(external_id, str) or not external_id.startswith("db:"):
        raise CallEventError("invalid_call_lookup")
    return {"action": "calls.list", "from_id": int(_id(external_id[3:])),
            "max_results": 1, "supervised": 1}


def select_recording_url(response, external_id, *, allowed_hostnames):
    """Select a server-only URL from the exact row, not a higher neighboring ID.

    The future media transport still must constrain DNS and redirects,
    enforce size/content limits and check current call/contact access.
    """
    expected = recording_lookup_plan(external_id)["from_id"]
    rows = response.get("results") if isinstance(response, dict) else None
    if not isinstance(rows, list) or len(rows) > 1:
        raise CallEventError("invalid_call_lookup_response")
    if not rows:
        return None
    if not isinstance(rows[0], dict):
        raise CallEventError("invalid_call_lookup_response")
    if _number(rows[0].get("db_call_id")) != expected:
        return None
    url = rows[0].get("recording")
    if url in (None, ""):
        return None
    parsed = _https_url(url)
    if parsed is None or parsed.hostname not in allowed_hostnames:
        raise ProviderAccessError("recording_host_not_allowed")
    return url


def verified_rest_finish(event, response, *, account_id, token, digest, azerbaijan=False):
    """Only verified REST data, never parameters from a URL or webhook alone."""
    if not isinstance(event, CallEvent) or not isinstance(response,dict):
        return None
    rows=response.get('results')
    if not isinstance(rows,list) or len(rows)!=1 or not isinstance(rows[0],dict):
        return None
    row=rows[0]
    try:
        confirmed=finish_event(json.dumps({'webhook':{'action':_FINISH,'account_id':account_id,
            'user_id':row.get('user_id')}, 'event':{**row,'event_type':4}}).encode(),
            expected_account_id=account_id,expected_digest=digest,presented_token=token,azerbaijan=azerbaijan)
    except (CallEventError,ProviderAccessError,TypeError,ValueError):
        return None
    if not confirmed or any(getattr(event,f)!=getattr(confirmed,f) for f in
            ('external_id','customer_phone','occurred_at','direction','status','duration_seconds')):
        return None
    if event.employee_ref and confirmed.employee_ref and event.employee_ref!=confirmed.employee_ref:
        return None
    return confirmed
