"""Web search client tests. A fake SearXNG runs on a local port; nothing leaves this PC."""
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import web_search


class FakeSearxng(BaseHTTPRequestHandler):
    """Answers like SearXNG. The test sets reply = (status, body) and reads requests."""
    reply = (200, {"results": []})
    requests = []
    delay = None

    def do_GET(self):
        type(self).requests.append(self.path)
        if type(self).delay is not None:
            type(self).delay.wait(5)
        if self.path == "/healthz":
            status, body = 200, "OK"
        else:
            status, body = type(self).reply
        raw = body.encode("utf-8") if isinstance(body, str) else json.dumps(body).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        except ConnectionError:
            pass  # The client gave up first (the timeout test).

    def log_message(self, *args):
        pass


class SearxngCase(unittest.TestCase):
    def setUp(self):
        FakeSearxng.reply = (200, {"results": []})
        FakeSearxng.requests = []
        FakeSearxng.delay = None
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeSearxng)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def closed_port(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), FakeSearxng)
        port = server.server_address[1]
        server.server_close()
        return f"http://127.0.0.1:{port}"


class Status(SearxngCase):
    def test_running_when_healthz_answers(self):
        self.assertEqual(web_search.status(self.base), "running")
        self.assertEqual(FakeSearxng.requests, ["/healthz"])

    def test_stopped_when_nothing_listens(self):
        self.assertEqual(web_search.status(self.closed_port()), "stopped")

    def test_only_this_pc_is_ever_contacted(self):
        for base in ("http://example.com:8888", "http://192.168.1.5:8888", "https://127.0.0.1:8888",
                     "http://localhost.example.com:8888", "http://127.0.0.1:8888/../x"):
            with self.subTest(base=base):
                with self.assertRaises(web_search.WebSearchProblem):
                    web_search.status(base)
                with self.assertRaises(web_search.WebSearchProblem):
                    web_search.search("python", base)


class Search(SearxngCase):
    def results(self, *rows, unresponsive=()):
        FakeSearxng.reply = (200, {"query": "x", "results": list(rows),
                                   "unresponsive_engines": [[name, "timeout"] for name in unresponsive]})

    def test_sends_only_the_phrase_as_json_request(self):
        self.results()
        web_search.search("  python   release notes ", self.base)
        path = FakeSearxng.requests[-1]
        parts = urlsplit(path)
        self.assertEqual(parts.path, "/search")
        self.assertEqual(parse_qs(parts.query), {"q": ["python release notes"], "format": ["json"]})

    def test_keeps_top_results_with_title_address_and_snippet(self):
        rows = [{"title": f"Result {n}", "url": f"https://site{n}.example/page", "content": f"Snippet {n}",
                 "engines": ["bing", "duckduckgo"]} for n in range(8)]
        self.results(*rows, unresponsive=("google",))
        found = web_search.search("python", self.base)
        self.assertEqual(found["phrase"], "python")
        self.assertEqual(len(found["results"]), web_search.MAX_RESULTS)
        self.assertEqual(found["results"][0], {"title": "Result 0", "url": "https://site0.example/page",
                                               "snippet": "Snippet 0"})
        self.assertEqual(found["engines"], ["bing", "duckduckgo"])
        self.assertEqual(found["unresponsive"], ["google"])

    def test_drops_unsafe_or_duplicate_addresses_and_caps_lengths(self):
        self.results(
            {"title": "Script", "url": "javascript:alert(1)", "content": "x"},
            {"title": "File", "url": "file:///C:/Windows/win.ini", "content": "x"},
            {"title": "No address", "content": "x"},
            {"title": "A" * 900, "url": "http://good.example/a", "content": "B" * 5000, "engines": ["bing"]},
            {"title": "Again", "url": "http://good.example/a", "content": "dup"},
            {"title": None, "url": "https://other.example/", "content": 12},
        )
        found = web_search.search("python", self.base)
        self.assertEqual([row["url"] for row in found["results"]], ["http://good.example/a", "https://other.example/"])
        first = found["results"][0]
        self.assertLessEqual(len(first["title"]), web_search.MAX_TITLE)
        self.assertLessEqual(len(first["snippet"]), web_search.MAX_SNIPPET)
        self.assertEqual(found["results"][1], {"title": "https://other.example/", "url": "https://other.example/",
                                               "snippet": ""})

    def test_no_results_is_an_empty_list_not_an_error(self):
        self.results()
        self.assertEqual(web_search.search("python", self.base)["results"], [])

    def test_bad_phrases_are_refused_before_anything_is_sent(self):
        for phrase in ("", "   ", "x" * (web_search.MAX_PHRASE + 1), "two\nlines", "tab\there", None, 12):
            with self.subTest(phrase=phrase):
                with self.assertRaises(web_search.WebSearchProblem):
                    web_search.search(phrase, self.base)
        self.assertEqual(FakeSearxng.requests, [])

    def test_json_turned_off_gets_a_plain_explanation(self):
        FakeSearxng.reply = (403, "Forbidden")
        with self.assertRaisesRegex(web_search.WebSearchProblem, "JSON"):
            web_search.search("python", self.base)

    def test_unreadable_reply_and_server_errors_are_explained(self):
        for reply in ((200, "<html>not json</html>"), (200, ["a list"]), (200, {"results": "nope"}),
                      (500, "boom")):
            with self.subTest(reply=reply):
                FakeSearxng.reply = reply
                with self.assertRaises(web_search.WebSearchProblem):
                    web_search.search("python", self.base)

    def test_not_running_says_so(self):
        with self.assertRaisesRegex(web_search.WebSearchProblem, "isn’t running"):
            web_search.search("python", self.closed_port())

    def test_slow_search_times_out(self):
        FakeSearxng.delay = threading.Event()
        self.addCleanup(FakeSearxng.delay.set)
        with patch.object(web_search, "SEARCH_TIMEOUT", 0.3):
            with self.assertRaisesRegex(web_search.WebSearchProblem, "in time"):
                web_search.search("python", self.base)

    def test_system_proxy_is_never_used(self):
        self.results()
        with patch.dict("os.environ", {"HTTP_PROXY": "http://10.255.255.1:9", "http_proxy": "http://10.255.255.1:9",
                                       "NO_PROXY": "", "no_proxy": ""}):
            self.assertEqual(web_search.search("python", self.base)["results"], [])


class Settings(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.folder = self.base / "Spectre Studio" / "web-search"

    def test_profile_folder_uses_local_app_data(self):
        with patch.dict("os.environ", {"LOCALAPPDATA": str(self.base)}):
            self.assertEqual(web_search.profile_folder(), self.folder)
        with patch.dict("os.environ", {"LOCALAPPDATA": ""}):
            with self.assertRaises(web_search.WebSearchProblem):
                web_search.profile_folder()

    def test_defaults_are_on_without_asking_first(self):
        # Always on (user, 2026-12-14): the model decides when a question needs the web.
        self.assertEqual(web_search.load_settings(self.folder), {"allowed": True, "ask_first": False})
        self.assertFalse(self.folder.exists())

    def test_saved_settings_round_trip(self):
        saved = web_search.save_settings(self.folder, {"allowed": True, "ask_first": False})
        self.assertEqual(saved, {"allowed": True, "ask_first": False})
        self.assertEqual(web_search.load_settings(self.folder), saved)
        self.assertEqual(list(self.folder.iterdir()), [self.folder / "settings.json"])

    def test_invalid_settings_are_refused_and_nothing_is_written(self):
        for data in ({"allowed": "yes", "ask_first": True}, {"allowed": True}, {"allowed": True, "ask_first": True,
                                                                               "extra": 1}, [], None):
            with self.subTest(data=data):
                with self.assertRaises(web_search.WebSearchProblem):
                    web_search.save_settings(self.folder, data)
        self.assertFalse(self.folder.exists())

    def test_damaged_file_falls_back_to_off(self):
        # A damaged file may have said "off", so it never turns web search on.
        self.folder.mkdir(parents=True)
        (self.folder / "settings.json").write_text("{not json", encoding="utf-8")
        self.assertEqual(web_search.load_settings(self.folder), {"allowed": False, "ask_first": True})


if __name__ == "__main__":
    unittest.main()
