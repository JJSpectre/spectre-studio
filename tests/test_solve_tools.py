"""Solve without tool use, and the Solve + image choice (Engine phase 1, E3e).

Run from the project folder:  python -m unittest discover -s tests -v
A fake backend with made-up models (rule 10) and a fake model. prepare_question is the real one,
so the prompt is checked for real; only the scope and retrieval are faked. Nothing talks to
LM Studio, and nothing writes outside a temporary folder.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import study_chat  # noqa: E402
from test_chat_models import ChatFake  # noqa: E402
from test_chat_switch import FakeModel, SwitchCase  # noqa: E402
from test_engine import model  # noqa: E402

SEEING = model("maker/seeing-9b", "Seeing 9B", vision=True, tools=False)
VAGUE = model("maker/vague-6b", "Vague 6B", vision=True, tools=None)
TEXT = model("maker/text-3b", "Text 3B", vision=False, tools=False)
ALPHA = model("maker/alpha-27b", "Alpha 27B", vision=True, tools=True)
ZED = model("maker/zed-14b", "Zed 14B", vision=True, tools=True)
MU = model("maker/mu-7b", "Mu 7B", vision=True, tools=True)
NU = model("maker/nu-4b", "Nu 4B", vision=True, tools=True)
IMAGE = "data:image/png;base64,iVBORw0KGgo="
NOTE = ("*This answer's arithmetic wasn't checked with the calculator. "
        "Pick a model with tool use in the sidebar, or make one Chat's default on the Engine page.*")


class SolveCase(SwitchCase):
    def setUp(self):
        super().setUp()
        self.model, self.phrases, self.searches = FakeModel(), [], []
        scope = SimpleNamespace(id="course:Made Up", heading="Searching the course Made Up.",
                                label="Made Up", files=[])

        def search(query, scope, count, ask=None):
            self.searches.append(query)
            return [({"source": "Made Up/notes.txt", "course": "Made Up"}, "A one-proportion interval uses p-hat.")]

        def image_query(instance, image):
            self.phrases.append(instance)
            return "one proportion interval"

        for patch in (mock.patch.object(study_chat, "search_scope", lambda scope_id, files=(): scope),
                      mock.patch.object(study_chat, "save_last_scope", lambda scope_id: None),
                      mock.patch.object(study_chat, "named_files", lambda question, scope, files: []),
                      mock.patch.object(study_chat, "search_passages", search),
                      mock.patch.object(study_chat, "stream_completion", self.model),
                      mock.patch.object(study_chat, "image_query", image_query),
                      mock.patch.object(study_chat, "question_image", lambda value: value)):
            patch.start()
            self.addCleanup(patch.stop)

    def fake(self, loaded=(), roles=None, models=(SEEING, VAGUE, TEXT, ALPHA, ZED, MU, NU)):
        self.save(roles)
        fake = ChatFake(models=models)
        fake.set_states({key: "loaded" for key in loaded})
        patch = mock.patch.object(study_chat, "BACKEND", fake)
        patch.start()
        self.addCleanup(patch.stop)
        return fake

    def ask(self, **data):
        return study_chat.answer_question({"mode": "solve", "question": "Construct a 95% interval.",
                                           "scope": "course:Made Up", **data})

    def system_prompt(self):
        return self.model.payloads[0]["messages"][0]["content"]


class TextSolve(SolveCase):
    def test_a_model_with_tool_use_gets_the_tools_and_no_note(self):
        self.fake(loaded=["maker/alpha-27b"])
        result = self.ask()
        self.assertIn("tools", self.model.payloads[0])
        self.assertIn("call ti84_test", self.system_prompt())
        self.assertFalse(result["answer"].startswith("*This answer"))

    def test_without_tool_use_no_tools_are_offered_and_the_note_comes_first(self):
        self.fake(loaded=["maker/text-3b"])
        result = self.ask()
        self.assertTrue(all("tools" not in payload for payload in self.model.payloads))
        self.assertNotIn("ti84_test", self.system_prompt())
        self.assertNotIn("must come from a tool result", self.system_prompt())
        self.assertIn("Do the arithmetic yourself", self.system_prompt())
        self.assertTrue(result["answer"].startswith(NOTE + "\n\n"), result["answer"][:160])

    def test_unknown_tool_use_is_treated_as_not_reported(self):
        self.fake(loaded=["maker/vague-6b"])
        result = self.ask()
        self.assertTrue(all("tools" not in payload for payload in self.model.payloads))
        self.assertTrue(result["answer"].startswith(NOTE))

    def test_explain_never_gets_the_note(self):
        self.fake(loaded=["maker/text-3b"])
        result = self.ask(mode="explain")
        self.assertFalse(result["answer"].startswith("*This answer"))

    def test_the_saved_chat_keeps_the_note(self):
        self.fake(loaded=["maker/text-3b"])
        with tempfile.TemporaryDirectory(prefix="spectre-chats-test-") as folder:
            with mock.patch.object(study_chat, "CHATS", Path(folder)):
                result = study_chat.ask({"mode": "solve", "question": "Construct a 95% interval.",
                                         "scope": "course:Made Up", "chat_meta": {}})
                saved = json.loads(next(Path(folder).glob("*.json")).read_text(encoding="utf-8"))
        self.assertEqual(result["chat"]["title"], "Construct a 95% interval.")
        self.assertTrue(saved["turns"][0]["answer"].startswith(NOTE))


class ImageSolveChoice(SolveCase):
    def test_vision_without_tool_use_asks_before_anything_runs(self):
        self.fake(loaded=["maker/seeing-9b", "maker/zed-14b"], roles={"chat": "maker/seeing-9b"})
        result = self.ask(question="", image=IMAGE)
        choice = result["capability_choice"]
        self.assertEqual((choice["model_id"], choice["model"], choice["tools"]), ("maker/seeing-9b", "Seeing 9B", False))
        self.assertEqual((self.phrases, self.searches, self.model.payloads), ([], [], []))

    def test_at_most_three_alternatives_loaded_first(self):
        self.fake(loaded=["maker/seeing-9b", "maker/zed-14b"], roles={"chat": "maker/seeing-9b"})
        alternatives = self.ask(question="", image=IMAGE)["capability_choice"]["alternatives"]
        self.assertEqual([(item["id"], item["loaded"]) for item in alternatives],
                         [("maker/zed-14b", True), ("maker/alpha-27b", False), ("maker/mu-7b", False)])

    def test_no_alternatives_gives_an_empty_list(self):
        self.fake(loaded=["maker/seeing-9b"], roles={"chat": "maker/seeing-9b"}, models=(SEEING, TEXT))
        self.assertEqual(self.ask(question="", image=IMAGE)["capability_choice"]["alternatives"], [])

    def test_unknown_tool_use_is_passed_on_as_unknown(self):
        self.fake(loaded=["maker/vague-6b"])
        self.assertIsNone(self.ask(question="", image=IMAGE)["capability_choice"]["tools"])


class ContinueApproval(SolveCase):
    """Continue sends the server's one-time approval, tied to the question, image, model and capabilities."""

    def card(self, **data):
        """Ask, expect the card, and return its approval."""
        choice = self.ask(**{"question": "Solve this.", "image": IMAGE, **data})["capability_choice"]
        self.assertIsInstance(choice["approval"], str)
        return choice["approval"]

    def asks_again_before_anything_runs(self, **data):
        ran = (list(self.phrases), list(self.searches), len(self.model.payloads))
        result = self.ask(**{"question": "Solve this.", "image": IMAGE, **data})
        self.assertIn("capability_choice", result)
        self.assertEqual((self.phrases, self.searches, len(self.model.payloads)), (ran[0], ran[1], ran[2]),
                         "something ran before the card came back")
        return result["capability_choice"]

    def test_the_approval_answers_with_the_note(self):
        self.fake(loaded=["maker/seeing-9b"], roles={"chat": "maker/seeing-9b"})
        approval = self.card(question="")
        result = self.ask(question="", image=IMAGE, solve_without_tools=approval)
        self.assertEqual(self.phrases, ["maker/seeing-9b:1"])
        self.assertTrue(all("tools" not in payload for payload in self.model.payloads))
        self.assertNotIn("ti84_test", self.system_prompt())
        self.assertTrue(result["answer"].startswith(NOTE))
        self.assertEqual(result["model"], "Seeing 9B")

    def test_a_changed_image_with_the_same_model_asks_again(self):
        self.fake(loaded=["maker/seeing-9b"], roles={"chat": "maker/seeing-9b"})
        approval = self.card()
        choice = self.asks_again_before_anything_runs(image=IMAGE + "AAAA", solve_without_tools=approval)
        self.assertEqual(choice["model_id"], "maker/seeing-9b")
        self.assertNotEqual(choice["approval"], approval)

    def test_a_changed_question_asks_again(self):
        self.fake(loaded=["maker/seeing-9b"], roles={"chat": "maker/seeing-9b"})
        approval = self.card()
        self.asks_again_before_anything_runs(question="Solve the next one.", solve_without_tools=approval)

    def test_a_changed_model_asks_again_for_the_one_in_use(self):
        self.fake(loaded=["maker/seeing-9b", "maker/vague-6b"], roles={"chat": "maker/seeing-9b"})
        approval = self.card()
        self.save({"chat": "maker/vague-6b"})
        choice = self.asks_again_before_anything_runs(solve_without_tools=approval)
        self.assertEqual(choice["model_id"], "maker/vague-6b")

    def test_a_changed_capability_report_asks_again(self):
        fake = self.fake(loaded=["maker/seeing-9b"], roles={"chat": "maker/seeing-9b"})
        approval = self.card()
        fake.find("maker/seeing-9b")["tools"] = None   # now: doesn't say whether it supports tool use
        choice = self.asks_again_before_anything_runs(solve_without_tools=approval)
        self.assertIsNone(choice["tools"])

    def test_a_model_that_now_reports_tool_use_takes_the_calculator_path(self):
        fake = self.fake(loaded=["maker/seeing-9b"], roles={"chat": "maker/seeing-9b"})
        approval = self.card()
        fake.find("maker/seeing-9b")["tools"] = True
        result = self.ask(question="Solve this.", image=IMAGE, solve_without_tools=approval)
        self.assertIn("tools", self.model.payloads[0])
        self.assertIn("call ti84_test", self.system_prompt())
        self.assertFalse(result["answer"].startswith("*This answer"))

    def test_a_used_approval_is_refused(self):
        self.fake(loaded=["maker/seeing-9b"], roles={"chat": "maker/seeing-9b"})
        approval = self.card()
        self.assertIn("answer", self.ask(question="Solve this.", image=IMAGE, solve_without_tools=approval))
        self.asks_again_before_anything_runs(solve_without_tools=approval)

    def test_a_tampered_or_made_up_approval_is_refused(self):
        self.fake(loaded=["maker/seeing-9b"], roles={"chat": "maker/seeing-9b"})
        approval = self.card()
        for value in (approval + "x", approval[:-1], "maker/seeing-9b", True, "yes", 1, None):
            with self.subTest(value=value):
                self.asks_again_before_anything_runs(solve_without_tools=value)
        self.assertIn("answer", self.ask(question="Solve this.", image=IMAGE, solve_without_tools=approval))

    def test_an_expired_approval_is_refused(self):
        self.fake(loaded=["maker/seeing-9b"], roles={"chat": "maker/seeing-9b"})
        approval = self.card()
        later = study_chat.time.monotonic() + study_chat.SOLVE_APPROVAL_SECONDS + 1
        with mock.patch.object(study_chat.time, "monotonic", lambda: later):
            self.asks_again_before_anything_runs(solve_without_tools=approval)

    def test_choosing_a_file_keeps_the_approval_valid_once(self):
        self.fake(loaded=["maker/seeing-9b"], roles={"chat": "maker/seeing-9b"})
        files = ["Made Up/week1/lecture.txt", "Made Up/week2/lecture.txt"]

        def named(question, scope, picks):
            if not picks:
                raise study_chat.FileChoice({"name": "lecture.txt", "files": files, "picked": []})
            return picks[:1]

        with mock.patch.object(study_chat, "named_files", named):
            approval = self.card(question="Solve this using lecture.txt")
            asked = self.ask(question="Solve this using lecture.txt", image=IMAGE, solve_without_tools=approval)
            self.assertEqual(asked["choose"]["files"], files)
            self.assertEqual(self.model.payloads, [])
            result = self.ask(question="Solve this using lecture.txt", image=IMAGE, files=files[:1],
                              solve_without_tools=approval)
            self.assertTrue(result["answer"].startswith(NOTE))
            self.asks_again_before_anything_runs(question="Solve this using lecture.txt", files=files[:1],
                                                 solve_without_tools=approval)


class ImageSolveChoiceGuards(SolveCase):

    def test_a_model_with_both_gets_no_card(self):
        self.fake(loaded=["maker/alpha-27b"])
        result = self.ask(question="Solve this.", image=IMAGE)
        self.assertNotIn("capability_choice", result)
        self.assertIn("tools", self.model.payloads[0])

    def test_explain_with_an_image_gets_no_card(self):
        self.fake(loaded=["maker/seeing-9b"], roles={"chat": "maker/seeing-9b"})
        result = self.ask(mode="explain", question="What is this?", image=IMAGE)
        self.assertNotIn("capability_choice", result)
        self.assertFalse(result["answer"].startswith("*This answer"))


if __name__ == "__main__":
    unittest.main()
