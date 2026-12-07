"""The Code page's read-only folder routes: /api/workspace-list and /api/workspace-preview (C2).

Run from the project folder:  python -m unittest discover -s tests -v
Requests go through the real Handler.do_POST. Folders are picked through the real
/api/workspace-pick with the folder dialog faked, so switching folders works as in the app.
Temporary folders with made-up files only; the model is faked; nothing talks to LM Studio.
"""

import io
import json
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.error import URLError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import study_chat  # noqa: E402

MADE_UP_IDS = (None, "", "made-up-id", 123, ["list"])


class RouteCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="spectre-routes-test-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.folder_a, self.folder_b = self.root / "project_a", self.root / "project_b"
        for folder, name in ((self.folder_a, "alpha.py"), (self.folder_b, "beta.py")):
            (folder / "src").mkdir(parents=True)
            (folder / name).write_text(f"print('{name}')\n", encoding="utf-8")
            (folder / ".env").write_text("API_KEY=made-up-secret\n", encoding="utf-8")
            (folder / "README.md").write_text("A made-up project.\n", encoding="utf-8")
        self.payloads = []

        def refuse(request, timeout=None):
            raise URLError(ConnectionRefusedError("no request leaves this test"))

        def stream(payload, started, tokens):
            self.payloads.append(payload)
            return "A made-up answer.", "", [], "stop", tokens + 5

        chosen = {"id": "maker/fake-8b", "name": "Fake 8B", "instance": "maker/fake-8b:1", "role": "code",
                  "vision": False, "tools": True}
        for patch in (mock.patch.object(study_chat, "ACTIVE_WORKSPACE", None),
                      mock.patch.object(study_chat, "urlopen", refuse),
                      mock.patch.object(study_chat, "answer_model", lambda *args, **options: chosen),
                      mock.patch.object(study_chat, "stream_completion", stream)):
            patch.start()
            self.addCleanup(patch.stop)

    def post(self, path, value=None, headers=None):
        body = json.dumps(value or {}).encode("utf-8")
        handler = study_chat.Handler.__new__(study_chat.Handler)
        handler.path = path
        handler.headers = {"Host": f"{study_chat.HOST}:{study_chat.PORT}", "Origin": study_chat.ORIGIN,
                           "X-Study-Token": study_chat.TOKEN, "Content-Length": str(len(body))}
        for name, header in (headers or {}).items():
            if header is None:
                handler.headers.pop(name, None)
            else:
                handler.headers[name] = header
        handler.rfile = io.BytesIO(body)
        sent = {}
        handler.reply = lambda status, reply, as_html=False: sent.update(status=status, value=reply)
        handler.do_POST()
        return sent

    def pick(self, folder):
        with mock.patch.object(study_chat, "PICK_WORKSPACE", lambda: str(folder)):
            sent = self.post("/api/workspace-pick")
        self.assertEqual(sent["status"], 200, sent)
        return sent["value"]["workspace_id"]

    def listing(self, workspace_id, path="."):
        return self.post("/api/workspace-list", {"workspace_id": workspace_id, "path": path})

    def preview(self, workspace_id, path, start_line=1):
        return self.post("/api/workspace-preview", {"workspace_id": workspace_id, "path": path,
                                                    "start_line": start_line})

    def ask(self, workspace_id):
        return self.post("/api/ask", {"mode": "agent", "workspace_id": workspace_id,
                                      "question": "What is this project?"})

    def names(self, sent):
        self.assertEqual(sent["status"], 200, sent)
        return {entry["name"] for entry in sent["value"]["entries"]}


class ListAndPreview(RouteCase):
    def test_the_list_shows_what_the_assistant_may_read(self):
        workspace = self.pick(self.folder_a)
        self.assertEqual(self.names(self.listing(workspace)), {"src", "alpha.py", "README.md"})   # .env hidden

    def test_the_preview_shows_a_file(self):
        workspace = self.pick(self.folder_a)
        sent = self.preview(workspace, "README.md")
        self.assertEqual(sent["status"], 200, sent)
        self.assertEqual((sent["value"]["kind"], sent["value"]["lines"]), ("text", ["A made-up project."]))

    def test_a_blocked_file_comes_back_as_blocked_with_no_content(self):
        workspace = self.pick(self.folder_a)
        sent = self.preview(workspace, ".env")
        self.assertEqual((sent["status"], sent["value"]["kind"]), (200, "blocked"))
        self.assertNotIn("made-up-secret", json.dumps(sent))

    def test_the_routes_answer_while_an_answer_is_running(self):
        workspace = self.pick(self.folder_a)
        self.assertTrue(study_chat.WORK.acquire(blocking=False))
        try:
            self.assertEqual(self.listing(workspace)["status"], 200)
            self.assertEqual(self.preview(workspace, "README.md")["status"], 200)
        finally:
            study_chat.WORK.release()


class OldOrMadeUpIds(RouteCase):
    def test_an_old_id_fails_on_list_preview_and_ask_after_a_folder_switch(self):
        old = self.pick(self.folder_a)
        new = self.pick(self.folder_b)
        self.assertNotEqual(old, new)
        for name, sent in (("list", self.listing(old)), ("preview", self.preview(old, "README.md")),
                           ("ask", self.ask(old))):
            with self.subTest(surface=name):
                self.assertEqual(sent["status"], 400, sent)
                self.assertEqual(sent["value"]["error"], "Choose the workspace again before asking.")
        self.assertEqual(self.payloads, [], "the old id reached the model")
        self.assertEqual(self.names(self.listing(new)), {"src", "beta.py", "README.md"})

    def test_a_missing_or_made_up_id_fails_everywhere(self):
        self.pick(self.folder_a)
        for workspace_id in MADE_UP_IDS:
            for name, sent in (("list", self.listing(workspace_id)),
                               ("preview", self.preview(workspace_id, "README.md")),
                               ("ask", self.ask(workspace_id))):
                with self.subTest(workspace_id=workspace_id, surface=name):
                    self.assertEqual(sent["status"], 400, sent)
        self.assertEqual(self.payloads, [])

    def test_with_no_folder_chosen_nothing_is_listed(self):
        self.assertEqual(self.listing("made-up-id")["status"], 400)

    def test_a_folder_replaced_after_it_was_picked_fails(self):
        workspace = self.pick(self.folder_a)
        shutil.rmtree(self.folder_a)
        (self.folder_a / "src").mkdir(parents=True)
        sent = self.listing(workspace)
        self.assertEqual(sent["status"], 400)
        self.assertEqual(sent["value"]["error"], "The approved folder changed. Choose it again before asking.")


class Errors(RouteCase):
    def test_errors_never_show_paths_from_this_pc(self):
        workspace = self.pick(self.folder_a)
        for sent in (self.listing(workspace, "no_such_folder"), self.listing(workspace, "../project_b"),
                     self.preview(workspace, "C:/Windows/win.ini"), self.preview(workspace, "README.md", 99)):
            with self.subTest(sent=sent):
                self.assertEqual(sent["status"], 400, sent)
                self.assertNotIn(str(self.root), json.dumps(sent))
                self.assertNotIn("project_a", sent["value"]["error"])

    def test_a_missing_folder_says_so(self):
        workspace = self.pick(self.folder_a)
        self.assertEqual(self.listing(workspace, "no_such_folder")["value"]["error"],
                         "This folder is no longer in the workspace.")

    def test_while_the_folder_dialog_is_open_the_routes_dont_hang(self):
        workspace = self.pick(self.folder_a)
        self.assertTrue(study_chat.WORKSPACE_LOCK.acquire(blocking=False))   # as the open dialog does
        try:
            with mock.patch.object(study_chat, "WORKSPACE_WAIT", 0.05):
                sent = self.listing(workspace)
        finally:
            study_chat.WORKSPACE_LOCK.release()
        self.assertEqual((sent["status"], sent["value"]["error"]), (400, "Finish choosing a folder first."))


class RequestGuard(RouteCase):
    def test_both_routes_refuse_a_request_without_the_apps_token_or_origin(self):
        workspace = self.pick(self.folder_a)
        bad = {"no token": {"X-Study-Token": None}, "wrong token": {"X-Study-Token": "made-up-token"},
               "wrong origin": {"Origin": "http://example.invalid"}, "wrong host": {"Host": "example.invalid"}}
        for route, value in (("/api/workspace-list", {"workspace_id": workspace, "path": "."}),
                             ("/api/workspace-preview", {"workspace_id": workspace, "path": "README.md"})):
            for name, headers in bad.items():
                with self.subTest(route=route, request=name):
                    sent = self.post(route, value, headers)
                    self.assertEqual(sent["status"], 403, sent)
                    self.assertNotIn("entries", sent["value"])
                    self.assertNotIn("lines", sent["value"])


class PickerWaitsForTheLock(RouteCase):
    def hold_lock(self, seconds):
        """Hold the workspace lock in another thread, as a list or preview request does."""
        held = threading.Event()

        def holder():
            with study_chat.WORKSPACE_LOCK:
                held.set()
                time.sleep(seconds)
        thread = threading.Thread(target=holder)
        thread.start()
        self.addCleanup(thread.join)   # the lock is always released, even if the test fails early
        held.wait()
        return thread

    def test_a_pick_while_a_request_holds_the_lock_succeeds_after_it_is_released(self):
        thread = self.hold_lock(0.3)
        started = time.monotonic()
        workspace = self.pick(self.folder_b)
        thread.join()
        self.assertGreaterEqual(time.monotonic() - started, 0.25, "the picker didn't wait for the lock")
        self.assertEqual(self.names(self.listing(workspace)), {"src", "beta.py", "README.md"})

    def test_a_pick_still_refuses_if_the_lock_stays_held_too_long(self):
        thread = self.hold_lock(0.3)
        try:
            with mock.patch.object(study_chat, "WORKSPACE_WAIT", 0.05), \
                    mock.patch.object(study_chat, "PICK_WORKSPACE", lambda: str(self.folder_b)):
                sent = self.post("/api/workspace-pick")
        finally:
            thread.join()
        self.assertEqual((sent["status"], sent["value"]["error"]), (400, "A workspace picker is already open."))


if __name__ == "__main__":
    unittest.main()
