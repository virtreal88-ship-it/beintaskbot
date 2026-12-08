"""Read common text notes from explicitly allowlisted Kommo deals."""
import argparse
import getpass
import json
import os
from pathlib import Path
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
import warnings

PAGE_SIZE = 250
MAX_PAGES = 40
MAX_LEADS = 2000
MAX_BYTES = 4 * 1024 * 1024
MAX_OUTPUT = 32 * 1024 * 1024


class DownloadError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise DownloadError("Kommo returned a redirect; request refused.")


def host_name(value):
    if re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.kommo\.com", value) is None:
        raise DownloadError("Specify an exact lowercase account.kommo.com host.")
    return value


def number(value, minimum=1):
    return type(value) is int and minimum <= value <= 2**53 - 1


def positive(value):
    if not re.fullmatch(r"[1-9][0-9]{0,15}", value) or not number(int(value)):
        raise DownloadError("IDs must be positive integers.")
    return int(value)


def read_allowlist(path):
    with path.open("rb") as stream:
        content = stream.read(64_001)
    if len(content) > 64_000:
        raise DownloadError("Allowlist exceeds the size limit.")
    ids = tuple(dict.fromkeys(positive(v.strip()) for v in content.decode("ascii").splitlines() if v.strip()))
    if not 1 <= len(ids) <= MAX_LEADS:
        raise DownloadError("Allowlist is empty or exceeds 2000 deals.")
    return ids


def json_get(opener, host, token, path, *, pause=time.sleep):
    request = Request("https://" + host + path, method="GET", headers={
        "Authorization": "Bearer " + token,
        "Accept": "application/json",
    })
    for attempt in range(4):
        try:
            with opener.open(request, timeout=25) as response:
                if response.status == 204:
                    return None
                if response.status != 200:
                    raise DownloadError("Unexpected Kommo response status.")
                data = response.read(MAX_BYTES + 1)
                if len(data) > MAX_BYTES:
                    raise DownloadError("Kommo response exceeded the size limit.")
                try:
                    return json.loads(data)
                except (UnicodeError, ValueError):
                    raise DownloadError("Kommo returned invalid JSON.") from None
        except HTTPError as exc:
            code = exc.code
            retry_after = exc.headers.get("Retry-After", "") if exc.headers else ""
            exc.close()
            if code not in {429, 500, 502, 503, 504} or attempt == 3:
                raise DownloadError(f"Kommo request failed (HTTP {code}).") from None
            if retry_after and (not re.fullmatch(r"[0-9]{1,2}", retry_after) or int(retry_after) > 30):
                raise DownloadError("Kommo requested a longer or unsupported retry delay.") from None
            pause(max(2**attempt, int(retry_after or "0")))
        except (URLError, OSError):
            if attempt == 3:
                raise DownloadError("Kommo connection failed.") from None
            pause(2**attempt)
    raise AssertionError("unreachable")


def collect(get, host, account_id, lead_ids, *, pause=time.sleep):
    account = get("/api/v4/account")
    if (not isinstance(account, dict) or not number(account.get("id")) or account["id"] != account_id
            or account.get("subdomain") != host.split(".", 1)[0]):
        raise DownloadError("Kommo account does not match the expected host and account ID.")
    notes = {}
    size = 0
    for lead_id in lead_ids:
        for page in range(1, MAX_PAGES + 1):
            query = urlencode({"page": page, "limit": PAGE_SIZE, "filter[note_type][]": "common", "order[id]": "asc"})
            pause(0.25)
            doc = get(f"/api/v4/leads/{lead_id}/notes?{query}")
            if doc is None:
                break
            embedded = doc.get("_embedded") if isinstance(doc, dict) else None
            rows = embedded.get("notes") if isinstance(embedded, dict) else None
            links = doc.get("_links", {}) if isinstance(doc, dict) else None
            if not isinstance(rows, list) or len(rows) > PAGE_SIZE or not isinstance(links, dict):
                raise DownloadError("Unexpected Kommo notes format.")
            for row in rows:
                if (not isinstance(row, dict) or not number(row.get("entity_id")) or row["entity_id"] != lead_id
                        or not number(row.get("account_id")) or row["account_id"] != account_id):
                    raise DownloadError("Returned note has the wrong deal or account; no output written.")
                if row.get("note_type") != "common":
                    continue
                params = row.get("params")
                body = params.get("text") if isinstance(params, dict) else None
                note_id, author = row.get("id"), row.get("created_by")
                created, updated = row.get("created_at"), row.get("updated_at")
                if (not isinstance(body, str) or not number(note_id) or not number(created, 0)
                        or (author is not None and not number(author, 0))
                        or (updated is not None and not number(updated, 0))):
                    raise DownloadError("A text note had an unsupported format; no output written.")
                entry = {"lead_id": lead_id, "note_id": note_id, "text": body, "author_id": author,
                         "created_at": created, "updated_at": updated}
                key = (lead_id, note_id)
                if key in notes:
                    if notes[key] != entry:
                        raise DownloadError("A note changed during pagination; retry the download.")
                    continue
                size += len(json.dumps(entry, ensure_ascii=True)) + 2
                if size > MAX_OUTPUT:
                    raise DownloadError("The result exceeded the output size limit.")
                notes[key] = entry
            # Only use the next link as a pagination marker; never follow its URL.
            if not links.get("next") and len(rows) < PAGE_SIZE:
                break
        else:
            raise DownloadError("Kommo pagination exceeded the per-deal limit; no output written.")
    return {"account_domain": host, "account_id": account_id, "notes": list(notes.values())}


def extract(host, token, account_id, lead_ids):
    """Return a verified manifest; token is used in memory only."""
    host = host_name(host)
    if not number(account_id) or not isinstance(lead_ids, (tuple, list)) or not (
        1 <= len(lead_ids) <= MAX_LEADS and all(number(lead_id) for lead_id in lead_ids)
    ):
        raise DownloadError("Invalid account ID or deal allowlist.")
    if not isinstance(token, str) or not re.fullmatch(r"[!-~]{1,16384}", token):
        raise DownloadError("Invalid token format.")
    opener = build_opener(ProxyHandler({}), NoRedirect())
    return collect(lambda path: json_get(opener, host, token, path), host, account_id,
                   tuple(dict.fromkeys(lead_ids)))


def write_new(path, document):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(document, stream, ensure_ascii=True, separators=(",", ":"))
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True)
    parser.add_argument("--account-id", required=True)
    parser.add_argument("--allowlist", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        host = host_name(args.host)
        account = positive(args.account_id)
        leads = read_allowlist(args.allowlist)
        if os.path.lexists(args.output):
            raise DownloadError("The output path already exists.")
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            token = getpass.getpass("Kommo token (hidden): ")
        doc = extract(host, token, account, leads)
        del token
        write_new(args.output, doc)
    except DownloadError as exc:
        parser.exit(1, f"{exc}\n")
    except (getpass.GetPassWarning, EOFError):
        parser.exit(1, "A terminal with hidden input is required.\n")
    except (OSError, UnicodeError):
        parser.exit(1, "Could not read the allowlist or write the new output file.\n")
    print(f"Deals checked: {len(leads)}; text notes copied: {len(doc['notes'])}.")


if __name__ == "__main__":
    main()
