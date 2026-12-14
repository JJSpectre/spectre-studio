"""Web search routes against a temporary profile, a fake docker command and a fake SearXNG."""
import threading
from http.server import ThreadingHTTPServer
from unittest.mock import patch

import searxng_docker
import study_chat
import web_search
from test_searxng_docker import FakeDocker
from test_web_search import FakeSearxng
from test_workspace_routes import RouteCase


class WebSearchRouteCase(RouteCase):
    def setUp(self):
        super().setUp()
        self.profile = self.root / "local-app-data"
        self.docker = FakeDocker(container="running")
        FakeSearxng.reply = (200, {"results": [{"title": "T", "url": "https://a.example/", "content": "S",
                                                "engines": ["bing"]}]})
        FakeSearxng.requests = []
        FakeSearxng.delay = None
        self.searxng = ThreadingHTTPServer(("127.0.0.1", 0), FakeSearxng)
        threading.Thread(target=self.searxng.serve_forever, daemon=True).start()
        self.addCleanup(self.searxng.server_close)
        self.addCleanup(self.searxng.shutdown)
        for setting in (
            patch.dict("os.environ", {"LOCALAPPDATA": str(self.profile)}),
            patch.object(searxng_docker, "docker_path", return_value="C:/fake/docker.exe"),
            patch.object(searxng_docker, "_run", self.docker),
            patch.object(web_search, "SEARXNG_URL", f"http://127.0.0.1:{self.searxng.server_address[1]}"),
            patch.object(study_chat, "SEARXNG_START_WAIT", 1),
        ):
            setting.start()
            self.addCleanup(setting.stop)

    def status(self):
        sent = self.post("/api/web-search")
        self.assertEqual(sent["status"], 200, sent)
        return sent["value"]


class StatusAndSettings(WebSearchRouteCase):
    def test_status_reports_settings_docker_searxng_and_the_image(self):
        value = self.status()
        self.assertEqual(value["settings"], {"allowed": True, "ask_first": False})
        self.assertEqual(value["docker"], "running")
        self.assertEqual(value["searxng"], "running")
        self.assertEqual(value["image"], {"name": searxng_docker.IMAGE, "mb": searxng_docker.IMAGE_MB})
        self.assertEqual(value["address"], "http://127.0.0.1:8888")

    def test_running_container_that_does_not_answer_yet_is_starting(self):
        self.searxng.shutdown()
        self.searxng.server_close()
        self.assertEqual(self.status()["searxng"], "starting")

    def test_status_does_not_wait_for_other_work(self):
        with study_chat.WORK:
            self.assertEqual(self.post("/api/web-search")["status"], 200)

    def test_settings_save_and_validate(self):
        saved = self.post("/api/web-search-settings", {"allowed": True, "ask_first": False})
        self.assertEqual(saved, {"status": 200, "value": {"settings": {"allowed": True, "ask_first": False}}})
        self.assertEqual(self.status()["settings"], {"allowed": True, "ask_first": False})
        bad = self.post("/api/web-search-settings", {"allowed": "yes", "ask_first": True})
        self.assertEqual(bad["status"], 400, bad)

    def test_routes_need_the_page_token(self):
        for path in ("/api/web-search", "/api/web-search-settings", "/api/web-search-setup",
                     "/api/web-search-start", "/api/web-search-stop", "/api/web-search-test",
                     "/api/web-search-docker"):
            with self.subTest(path=path):
                sent = self.post(path, {}, headers={"X-Study-Token": "wrong"})
                self.assertEqual(sent["status"], 403, sent)
        self.assertEqual(self.docker.calls, [])


class SetupStartStop(WebSearchRouteCase):
    def test_setup_needs_an_explicit_ok_for_the_download(self):
        self.docker.container = None
        self.docker.image = False
        refused = self.post("/api/web-search-setup", {})
        self.assertEqual(refused["status"], 400, refused)
        self.assertNotIn("pull", self.docker.commands())
        sent = self.post("/api/web-search-setup", {"download": searxng_docker.IMAGE})
        self.assertEqual(sent["status"], 200, sent)
        self.assertIn("pull", self.docker.commands())
        self.assertTrue((self.profile / "Spectre Studio" / "searxng" / "settings.yml").is_file())

    def test_start_waits_for_searxng_to_answer(self):
        self.docker.container = "exited"
        sent = self.post("/api/web-search-start")
        self.assertEqual(sent["status"], 200, sent)
        self.assertEqual(sent["value"]["searxng"], "running")
        self.assertIn("/healthz", FakeSearxng.requests)

    def test_stop_and_problems_are_explained(self):
        self.assertEqual(self.post("/api/web-search-stop")["value"]["searxng"], "stopped")
        self.docker.engine = False
        sent = self.post("/api/web-search-start")
        self.assertEqual(sent["status"], 400, sent)
        self.assertIn("Docker Desktop", sent["value"]["error"])

    def test_open_docker_desktop(self):
        with patch.object(searxng_docker, "open_docker_desktop") as opened:
            self.assertEqual(self.post("/api/web-search-docker")["status"], 200)
        opened.assert_called_once()


class TestSearch(WebSearchRouteCase):
    def test_test_search_sends_only_the_fixed_phrase(self):
        sent = self.post("/api/web-search-test")
        self.assertEqual(sent["status"], 200, sent)
        self.assertEqual(sent["value"], {"results": 1, "engines": ["bing"], "unresponsive": []})
        searches = [path for path in FakeSearxng.requests if path.startswith("/search")]
        self.assertEqual(len(searches), 1)
        self.assertIn("q=" + study_chat.WEB_TEST_PHRASE.replace(" ", "+"), searches[0])

    def test_test_search_explains_a_stopped_searxng(self):
        self.searxng.shutdown()
        self.searxng.server_close()
        sent = self.post("/api/web-search-test")
        self.assertEqual(sent["status"], 400, sent)
        self.assertIn("isn’t running", sent["value"]["error"])
