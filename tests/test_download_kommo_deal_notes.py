"""Offline tests for the restricted Kommo note downloader."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request

spec = importlib.util.spec_from_file_location(
    "reader", Path(__file__).resolve().parents[1] / "scripts/download_kommo_deal_notes.py"
)
reader = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reader)
HOST = "example.kommo.com"
ACCOUNT = {"id": 99, "subdomain": "example"}


def note(**changes):
    item = {"id": 50, "entity_id": 7, "account_id": 99, "created_by": 11,
            "created_at": 100, "updated_at": 111, "note_type": "common",
            "params": {"text": "example", "ignored": "not captured"}}
    item.update(changes)
    return item


def response(rows, nxt=False):
    return {"_embedded": {"notes": rows},
            "_links": {"next": {"href": "https://untrusted.test/elsewhere"}} if nxt else {}}


class DownloaderTests(unittest.TestCase):
    def collect(self, responses, leads=(7,)):
        paths = []
        it = iter(responses)
        def get(path):
            paths.append(path)
            return next(it)
        return reader.collect(get, HOST, 99, leads, pause=lambda _: None), paths

    def test_host_validation_and_redirect(self):
        self.assertEqual(reader.host_name(HOST), HOST)
        for value in ("kommo.com", "evil.com", HOST + ".evil.com", HOST + "/x", HOST + ":443",
                      "name@" + HOST, "https://" + HOST, "x.y.kommo.com", "-x.kommo.com"):
            with self.assertRaises(reader.DownloadError):
                reader.host_name(value)
        with self.assertRaisesRegex(reader.DownloadError, "redirect"):
            reader.NoRedirect().redirect_request(Request("https://" + HOST), None, 302, None, {},
                                                 "https://untrusted.test")

    def test_account_mismatch_stops_before_notes(self):
        for account in ({"id": 98, "subdomain": "example"}, {"id": 99, "subdomain": "another"},
                        {"id": "99", "subdomain": "example"}):
            with self.assertRaisesRegex(reader.DownloadError, "expected host and account ID"):
                self.collect([account])

    def test_exact_deal_pagination_dedup_filters_and_minimizes(self):
        doc, paths = self.collect([ACCOUNT, response([note(), note(id=51, note_type="call_in")], True),
                                   response([note(), note(id=52)]), response([])], (7, 8))
        self.assertEqual(doc["account_domain"], HOST)
        self.assertEqual(doc["notes"][0], {"lead_id": 7, "note_id": 50, "text": "example",
                                          "author_id": 11, "created_at": 100, "updated_at": 111})
        self.assertEqual([n["note_id"] for n in doc["notes"]], [50, 52])
        self.assertEqual(paths[0], "/api/v4/account")
        for path, lead, page in zip(paths[1:], [7, 7, 8], [1, 2, 1], strict=True):
            parsed = urlsplit(path)
            self.assertEqual(parsed.path, f"/api/v4/leads/{lead}/notes")
            params = parse_qs(parsed.query)
            self.assertEqual(params["filter[note_type][]"], ["common"])
            self.assertEqual(params["page"], [str(page)])
            self.assertEqual(params["order[id]"], ["asc"])

    def test_wrong_deal_or_account_aborts(self):
        for item in (note(entity_id=8), note(account_id=98), note(account_id=None)):
            with self.assertRaisesRegex(reader.DownloadError, "wrong deal or account"):
                self.collect([ACCOUNT, response([item])])

    def test_fails_at_page_limit(self):
        with self.assertRaisesRegex(reader.DownloadError, "page|pagination"):
            self.collect([ACCOUNT] + [response([], True)] * reader.MAX_PAGES)

    def test_retry_is_bounded_and_uses_get(self):
        class Unavailable:
            def __init__(self):
                self.calls = 0
            def open(self, req, timeout):
                self.calls += 1
                if req.full_url != "https://" + HOST + "/api/v4/account" or req.method != "GET":
                    raise AssertionError("incorrect request")
                raise HTTPError(req.full_url, 429, "rate limited", {"Retry-After": "2"}, None)
        service = Unavailable()
        delays = []
        with self.assertRaisesRegex(reader.DownloadError, "429"):
            reader.json_get(service, HOST, "fake", "/api/v4/account", pause=delays.append)
        self.assertEqual(delays, [2, 2, 4])
        self.assertEqual(service.calls, 4)

    def test_write_never_replaces_existing_document(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "out.json"
            reader.write_new(path, {"notes": []})
            self.assertEqual(json.loads(path.read_bytes()), {"notes": []})
            with self.assertRaises(FileExistsError):
                reader.write_new(path, {"notes": [{"text": "replacement"}]})
            self.assertEqual(json.loads(path.read_bytes()), {"notes": []})


if __name__ == "__main__":
    unittest.main()
