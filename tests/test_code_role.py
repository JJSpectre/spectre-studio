"""Chat's Code mode and Agent use the Code assistant role (Engine phase 1, E3f).

Run from the project folder:  python -m unittest discover -s tests -v
A fake backend with made-up models (rule 10) and a fake model. prepare_question is the real one;
only the scope and retrieval are faked. Agent uses a temporary folder with made-up files. Nothing
talks to LM Studio, and every test checks that nothing was loaded or ejected.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import study_chat  # noqa: E402
import workspace_reader  # noqa: E402
from test_chat_models import ChatFake  # noqa: E402
from test_engine import model  # noqa: E402
from test_solve_tools import SolveCase  # noqa: E402

CODER = model("maker/tiny-coder-1.5b", "Tiny Coder 1.5B", vision=False, tools=False)
VAGUE = model("maker/vague-6b", "Vague 6B", vision=None, tools=None)
TOOLED = model("maker/tooled-8b", "Tooled 8B", vision=False, tools=True)
BIG = model("maker/big-27b", "Big 27B", vision=True, tools=True)
KEEPER = model("maker/keeper-1b", "Keeper 1B", vision=False, tools=False)
CODE_FILE = {"name": "add.py", "text": "def add(a, b):\n    return a + b\n"}


class CodeRoleCase(SolveCase):
    def fake(self, loaded=(), roles=None, keep=(), choice=None):
        self.save(roles, keep)
        fake = ChatFake(models=(CODER, VAGUE, TOOLED, BIG, KEEPER))
        fake.set_states({key: "loaded" for key in loaded})
        for patch in (mock.patch.object(study_chat, "BACKEND", fake), mock.patch.object(study_chat, "CHAT_CHOICE", choice)):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(lambda: self.assertEqual(fake.changes(), [], "a question loaded or ejected a model"))
        return fake

    def code(self, **data):
        return study_chat.answer_question({"mode": "code", "question": "Explain this function.",
                                           "scope": "course:Made Up", "search_notes": False, **data})

    def models_used(self):
        return {payload["model"] for payload in self.model.payloads}


class PlainCodeMode(CodeRoleCase):
    def test_plain_code_answers_whatever_tool_use_is_reported(self):
        for entry in (CODER, VAGUE, TOOLED):
            with self.subTest(model=entry["name"], tools=entry["tools"]):
                self.model.payloads.clear()
                self.fake(loaded=[entry["id"]])
                result = self.code()
                self.assertEqual(result["model"], entry["name"])
                self.assertEqual(self.models_used(), {entry["id"] + ":1"})
                self.assertTrue(all("tools" not in payload for payload in self.model.payloads))
                self.assertFalse(result["answer"].startswith("*This answer"))

    def test_an_attached_code_file_still_reaches_the_model(self):
        self.fake(loaded=["maker/tiny-coder-1.5b"])
        self.code(code_file=CODE_FILE)
        user = self.model.payloads[0]["messages"][1]["content"]
        self.assertIn("Attached source file add.py", user)
        self.assertIn("return a + b", user)

    def test_notes_are_searched_only_when_asked(self):
        self.fake(loaded=["maker/tiny-coder-1.5b"])
        self.code()
        self.assertEqual(self.searches, [])
        result = self.code(search_notes=True)
        self.assertEqual(len(self.searches), 1)
        self.assertEqual(len(result["sources"]), 1)


class CodeRoleChoice(CodeRoleCase):
    def test_a_saved_code_role_wins_over_the_chat_picker(self):
        self.fake(loaded=["maker/tiny-coder-1.5b", "maker/big-27b"], roles={"code": "maker/tiny-coder-1.5b"},
                  choice="maker/big-27b")
        self.assertEqual(self.code()["model"], "Tiny Coder 1.5B")
        self.assertEqual(self.ask(mode="explain", question="What is a z-interval?")["model"], "Big 27B")

    def test_without_a_code_role_code_follows_chats_session_choice(self):
        self.fake(loaded=["maker/tooled-8b", "maker/big-27b"], roles={"chat": "maker/big-27b"},
                  choice="maker/tooled-8b")
        self.assertEqual(self.code()["model"], "Tooled 8B")

    def test_then_chats_saved_role(self):
        self.fake(loaded=["maker/tooled-8b", "maker/big-27b"], roles={"chat": "maker/big-27b"})
        self.assertEqual(self.code()["model"], "Big 27B")

    def test_then_the_one_loaded_model_not_counting_keep_loaded(self):
        self.fake(loaded=["maker/tooled-8b", "maker/keeper-1b"], keep=["maker/keeper-1b"])
        self.assertEqual(self.code()["model"], "Tooled 8B")

    def test_two_loaded_models_and_no_code_role_asks_for_a_choice(self):
        self.fake(loaded=["maker/tooled-8b", "maker/big-27b"])
        with self.assertRaises(study_chat.AppError) as caught:
            self.code()
        self.assertIn("No model is chosen for Code assistant", str(caught.exception))
        self.assertEqual(self.model.payloads, [])

    def test_an_uninstalled_code_role_falls_back_to_chats_model(self):
        self.fake(loaded=["maker/tooled-8b", "maker/big-27b"], roles={"code": "maker/removed-3b"},
                  choice="maker/tooled-8b")
        self.assertEqual(self.code()["model"], "Tooled 8B")

    def test_an_unloaded_saved_code_role_is_named_and_nothing_loads(self):
        self.fake(loaded=["maker/big-27b"], roles={"code": "maker/tiny-coder-1.5b"}, choice="maker/big-27b")
        with self.assertRaises(study_chat.AppError) as caught:
            self.code()
        self.assertIn("Code assistant uses Tiny Coder 1.5B, which isn't loaded", str(caught.exception))
        self.assertIn("load it", str(caught.exception))
        self.assertEqual((self.searches, self.model.payloads), ([], []))

    def test_an_unloaded_chat_model_used_by_code_is_named_and_nothing_loads(self):
        self.fake(loaded=["maker/tooled-8b"], roles={"chat": "maker/big-27b"})
        with self.assertRaises(study_chat.AppError) as caught:
            self.code()
        self.assertIn("Big 27B isn't loaded", str(caught.exception))
        self.assertEqual(self.model.payloads, [])


class AgentNeedsToolUse(CodeRoleCase):
    def setUp(self):
        super().setUp()
        workspace = tempfile.TemporaryDirectory(prefix="spectre-code-role-test-")
        self.addCleanup(workspace.cleanup)
        folder = Path(workspace.name).resolve()
        (folder / "README.md").write_text("A made-up project.\n", encoding="utf-8")
        self.touched = []
        real_for, real_list, real_read = (study_chat.workspace_for, workspace_reader.list_workspace_directory,
                                          workspace_reader.read_workspace_excerpt)

        def counted(name, real):
            def call(*args, **options):
                self.touched.append(name)
                return real(*args, **options)
            return call
        for patch in (mock.patch.object(study_chat, "ACTIVE_WORKSPACE", ("test-id", folder, folder.lstat())),
                      mock.patch.object(study_chat, "workspace_for", counted("workspace_for", real_for)),
                      mock.patch.object(workspace_reader, "list_workspace_directory", counted("list", real_list)),
                      mock.patch.object(workspace_reader, "read_workspace_excerpt", counted("read", real_read))):
            patch.start()
            self.addCleanup(patch.stop)

    def agent(self):
        return study_chat.answer_workspace_question({"mode": "agent", "workspace_id": "test-id",
                                                     "question": "What is this project?"})

    def test_a_model_without_tool_use_is_refused_before_anything_runs(self):
        self.fake(loaded=["maker/tiny-coder-1.5b"])
        with self.assertRaises(study_chat.AppError) as caught:
            self.agent()
        self.assertIn("Tiny Coder 1.5B doesn't support tool use", str(caught.exception))
        self.assertIn("Pick a model with tool use", str(caught.exception))
        self.assertEqual((self.touched, self.model.payloads), ([], []))

    def test_unknown_tool_use_is_refused_with_its_own_wording(self):
        self.fake(loaded=["maker/vague-6b"])
        with self.assertRaises(study_chat.AppError) as caught:
            self.agent()
        self.assertIn("Vague 6B doesn't report whether it supports tool use", str(caught.exception))
        self.assertIn("Pick a model with tool use", str(caught.exception))
        self.assertEqual((self.touched, self.model.payloads), ([], []))

    def test_agent_uses_the_code_role_not_the_chat_picker(self):
        self.fake(loaded=["maker/tooled-8b", "maker/big-27b"], roles={"code": "maker/tooled-8b"},
                  choice="maker/big-27b")
        self.assertEqual(self.agent()["model"], "Tooled 8B")
        self.assertEqual(self.models_used(), {"maker/tooled-8b:1"})

    def test_every_round_of_an_agent_turn_uses_the_same_copy(self):
        self.fake(loaded=["maker/tooled-8b"])
        call = lambda number, name, args: {"id": f"c{number}", "name": name, "arguments": json.dumps(args)}
        self.model.replies = [
            ("", "", [call(1, "list_workspace", {"path": "."})], "tool_calls", 3),
            ("", "", [call(2, "read_workspace", {"path": "README.md", "start_line": 1, "end_line": 1})], "tool_calls", 6),
            ("It is a made-up project [1].", "", [], "stop", 9)]
        result = self.agent()
        self.assertEqual(len(self.model.payloads), 3)
        self.assertEqual(self.models_used(), {"maker/tooled-8b:1"})
        self.assertEqual(self.touched[0], "workspace_for")
        self.assertIn("list", self.touched)
        self.assertIn("read", self.touched)
        self.assertEqual(result["answer"], "It is a made-up project [1].")


if __name__ == "__main__":
    unittest.main()
