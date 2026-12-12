"""Chat's question route answers Explain and Solve only: Code and Agent live on the Code page.

Run from the project folder:  python -m unittest discover -s tests -v
Uses the route harness's temporary folders and a fake model; nothing reaches LM Studio, and no
notes are searched.
"""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import study_chat  # noqa: E402
from test_workspace_routes import RouteCase  # noqa: E402

MOVED = "Code questions moved to the Code page."


class ChatRefusesCodeQuestions(RouteCase):
    def test_code_agent_code_files_and_folders_are_refused_before_anything_runs(self):
        workspace = self.pick(self.folder_a)
        searched = []
        requests = {
            "code mode": {"mode": "code", "question": "Explain this function.", "scope": "course:Made Up"},
            "agent mode": {"mode": "agent", "workspace_id": workspace, "question": "What is this project?"},
            "a code file": {"mode": "explain", "question": "Explain this.", "scope": "course:Made Up",
                            "code_file": {"name": "add.py", "text": "def add(a, b):\n    return a + b\n"}},
            "a folder": {"mode": "solve", "question": "Read my project.", "scope": "course:Made Up",
                         "workspace_id": workspace},
        }
        with mock.patch.object(study_chat, "search_passages", lambda *args, **options: searched.append(args) or []):
            for name, request in requests.items():
                with self.subTest(request=name):
                    sent = self.post("/api/ask", request)
                    self.assertEqual((sent["status"], sent["value"].get("error")), (400, MOVED), sent)
        self.assertEqual((self.payloads, searched), ([], []), "a refused question reached the model or the notes")
        self.assertEqual(list(self.chats.glob("*.json")), [], "a refused question was saved")

    def test_unknown_modes_are_refused_as_before(self):
        sent = self.post("/api/ask", {"mode": "draw", "question": "Hi", "scope": "course:Made Up"})
        self.assertEqual((sent["status"], sent["value"]["error"]), (400, "Choose Explain or Solve."))


class ChatServerHasNoCodePath(unittest.TestCase):
    def test_the_old_helpers_are_gone(self):
        for name in ("answer_workspace_question", "question_code_file", "wants_notes"):
            self.assertFalse(hasattr(study_chat, name), name + " is still in study_chat.py")


if __name__ == "__main__":
    unittest.main()
