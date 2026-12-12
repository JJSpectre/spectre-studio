"""Saved Code chats (C7e): Code page answers are saved, listed as Code and never keep file text.

Run from the project folder:  python -m unittest discover -s tests -v
Made-up folders and files in a temporary directory, a fake model and a temporary saved_chats folder;
nothing touches the real notes, index, saved chats or LM Studio.
"""

import contextlib
import copy
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import chats  # noqa: E402
import study_chat  # noqa: E402
from test_workspace_routes import RouteCase  # noqa: E402

MARKERS = {
    "read": "read-file-marker-1f2e",
    "excerpt": "attached-excerpt-marker-3d4c",
    "upload": "uploaded-file-marker-5b6a",
    "env": "env-secret-marker-7988",
}


class CodeChatCase(RouteCase):
    def saved(self):
        files = sorted(self.chats.glob("*.json"))
        return [json.loads(path.read_text(encoding="utf-8")) for path in files]

    def code_ask(self, question="What does alpha.py do?", **fields):
        return self.post("/api/code-ask", {"question": question, **fields})


class CodeAnswersAreSaved(CodeChatCase):
    def test_a_first_answer_starts_a_code_chat_and_a_second_adds_to_it(self):
        first = self.code_ask("What does len([]) return?")
        self.assertEqual(first["status"], 200, first)
        chat = first["value"]["chat"]
        self.assertEqual((chat["title"], chat["questions"]), ("What does len([]) return?", 1))
        second = self.code_ask("Why?", chat=chat["id"], conversation_id=first["value"]["conversation_id"])
        self.assertEqual(second["value"]["chat"]["id"], chat["id"])
        self.assertEqual(second["value"]["chat"]["questions"], 2)
        [saved] = self.saved()
        self.assertEqual(saved["page"], "code")
        self.assertEqual([turn["question"] for turn in saved["turns"]], ["What does len([]) return?", "Why?"])
        self.assertEqual({turn["mode"] for turn in saved["turns"]}, {"code"})
        self.assertEqual(saved["turns"][0]["answer"], "A made-up answer.")

    def test_the_list_shows_code_chats_as_code(self):
        self.code_ask("What does len([]) return?")
        [summary] = chats.list_chats(self.chats)
        self.assertEqual((summary["page"], summary["mode"]), ("code", "code"))

    def test_the_list_names_the_latest_folder_for_recent_code_chats(self):
        workspace = self.pick(self.folder_a)
        self.code_ask("What does alpha.py do?", workspace_id=workspace)
        [summary] = chats.list_chats(self.chats)
        self.assertEqual(summary["folder"], "project_a")

    def test_chats_own_chats_get_no_page(self):
        summary = chats.save_turn(self.chats, None, {}, {"question": "Q", "mode": "explain", "answer": "A"})
        self.assertNotIn("page", chats.load_chat(self.chats, summary["id"]))

    def test_a_failed_save_still_returns_the_answer(self):
        with mock.patch("chats.save_turn", side_effect=OSError("disk full")), \
                contextlib.redirect_stdout(io.StringIO()):
            sent = self.code_ask()
        self.assertEqual(sent["status"], 200, sent)
        self.assertEqual(sent["value"]["answer"], "A made-up answer.")
        self.assertEqual(sent["value"]["chat"], {"error": "This answer couldn't be added to Saved chats."})


class NoFileTextIsSaved(CodeChatCase):
    """The planted-secret test: markers in read files, an excerpt, an upload and .env never reach the
    saved chat JSON or the desktop log, and neither does the folder's full path."""

    def test_planted_markers_never_reach_saved_chats_or_the_log(self):
        (self.folder_a / "reader.py").write_text(f"X = '{MARKERS['read']}'\n", encoding="utf-8")
        (self.folder_a / "excerpt.py").write_text(f"Y = '{MARKERS['excerpt']}'\n", encoding="utf-8")
        (self.folder_a / ".env").write_text(f"API_KEY={MARKERS['env']}\n", encoding="utf-8")
        workspace = self.pick(self.folder_a)
        reads = [{"id": "r", "name": "read_workspace", "arguments": json.dumps({"path": "reader.py"})},
                 {"id": "e", "name": "read_workspace", "arguments": json.dumps({"path": ".env"})}]

        def stream(payload, started, tokens, stats=None):
            self.payloads.append(copy.deepcopy(payload))
            if "tools" in payload and not any(m["role"] == "tool" for m in payload["messages"]):
                return "", "", reads, "tool_calls", tokens + 1
            return "It sets a constant [1].", "", [], "stop", tokens + 1

        log = io.StringIO()
        with mock.patch.object(study_chat, "stream_completion", side_effect=stream), \
                contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            first = self.code_ask("What is in reader.py?", workspace_id=workspace, use_tools=True)
            chat_id = first["value"]["chat"]["id"]
            for fields in (
                {"workspace_id": workspace,
                 "ask_file": {"workspace_id": workspace, "path": "excerpt.py", "start": 1, "end": 1}},
                {"code_file": {"name": "upload.py", "text": f"Z = '{MARKERS['upload']}'\n"}},
            ):
                sent = self.code_ask("Explain this.", chat=chat_id, **fields)
                self.assertEqual(sent["status"], 200, sent)
        # The model really was given the files, so the test would catch them if they were saved.
        sent_to_model = json.dumps(self.payloads)
        for key in ("read", "excerpt", "upload"):
            self.assertIn(MARKERS[key], sent_to_model)

        [saved] = self.saved()
        raw = (self.chats / f"{chat_id}.json").read_text(encoding="utf-8")
        for text in (raw, log.getvalue()):
            for marker in MARKERS.values():
                self.assertNotIn(marker, text)
            self.assertNotIn(str(self.folder_a), text)
            self.assertNotIn(str(self.folder_a).replace("\\", "\\\\"), text)
            self.assertNotIn(workspace, text)
        first_turn, excerpt_turn, upload_turn = saved["turns"]
        self.assertEqual(first_turn["folder"], "project_a")
        self.assertEqual(first_turn["file_references"], [{"path": "reader.py", "start_line": 1, "end_line": 1}])
        self.assertEqual([step.get("refused") for step in first_turn["file_activity"]],
                         [None, "This file is excluded from workspace access."])
        self.assertEqual(first_turn["tool_usage"]["calls"], 2)
        self.assertEqual(excerpt_turn["file_references"], [{"path": "excerpt.py", "start_line": 1, "end_line": 1}])
        self.assertEqual(upload_turn["code_filename"], "upload.py")
        self.assertNotIn("folder", upload_turn)


if __name__ == "__main__":
    unittest.main()
