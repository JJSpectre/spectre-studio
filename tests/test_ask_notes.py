"""ask_notes.py asks before loading a model (Engine phase 1, E3g).

Run from the project folder:  python -m unittest discover -s tests -v
A fake backend with made-up models (rule 10) and made-up answers at the y/N prompt. Nothing here
talks to LM Studio, reads the real notes or index, or writes last_course.txt.
"""

import io
import re
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ask_notes  # noqa: E402
import study_chat  # noqa: E402
from model_backends import BackendError  # noqa: E402
from test_chat_models import ChatFake  # noqa: E402
from test_chat_switch import SwitchCase  # noqa: E402
from test_engine import model  # noqa: E402

BIG = {**model("maker/big-27b", "Big 27B", vision=True, tools=True), "size": 17_700_000_000}
OTHER = {**model("maker/other-12b", "Other 12B"), "size": 7_400_000_000}
THIRD = {**model("maker/third-8b", "Third 8B"), "size": 5_100_000_000}
KEEPER = {**model("maker/keeper-1b", "Keeper 1B"), "size": 1_600_000_000}
PROMPT = "Load it? [y/N] "


class Answers:
    """Stands in for input(). Each reply is a string, or a function run when the prompt appears."""

    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []

    def __call__(self, prompt):
        self.prompts.append(prompt)
        if not self.replies:
            raise EOFError
        reply = self.replies.pop(0)
        return reply() if callable(reply) else reply


class AskNotesCase(SwitchCase):
    def fake(self, loaded=(), roles=None, keep=("maker/keeper-1b",), states=None):
        self.save(roles, keep)
        fake = ChatFake(models=(BIG, OTHER, THIRD, KEEPER))
        fake.set_states({**{key: "loaded" for key in loaded}, **(states or {})})
        for patch in (mock.patch.object(study_chat, "BACKEND", fake), mock.patch.object(ask_notes, "BACKEND", fake),
                      mock.patch.object(ask_notes, "ensure_lm", lambda: None)):
            patch.start()
            self.addCleanup(patch.stop)
        return fake

    def ready(self, answers):
        """(result, error, what was printed)."""
        printed = io.StringIO()
        with redirect_stdout(printed):
            try:
                return ask_notes.ready_model(answers), None, printed.getvalue()
            except study_chat.AppError as error:
                return None, str(error), printed.getvalue()


class AskBeforeLoading(AskNotesCase):
    def test_a_loaded_chat_model_answers_without_asking(self):
        fake = self.fake(loaded=["maker/big-27b", "maker/keeper-1b"], roles={"chat": "maker/big-27b"})
        answers = Answers()
        result, error, _ = self.ready(answers)
        self.assertEqual((result, error), (("maker/big-27b:1", "Big 27B"), None))
        self.assertEqual((answers.prompts, fake.changes()), ([], []))

    def test_anything_but_yes_loads_nothing(self):
        for reply in ("n", "", "maybe", None):
            with self.subTest(reply=reply):
                fake = self.fake(loaded=["maker/other-12b", "maker/keeper-1b"], roles={"chat": "maker/big-27b"})
                answers = Answers() if reply is None else Answers(reply)   # None: end of input
                result, error, printed = self.ready(answers)
                self.assertEqual((result, error), (None, "Nothing was loaded."))
                self.assertEqual((answers.prompts, fake.changes()), ([PROMPT], []))
                self.assertIn("Big 27B (17.7 GB) isn't loaded in Fake Runtime. Loading it first unloads:", printed)
                self.assertIn("  Other 12B (7.4 GB)", printed)
                self.assertIn("Keeper 1B stays loaded, because it's set to Keep loaded.", printed)

    def test_yes_unloads_only_what_was_listed_then_loads(self):
        for reply in ("y", "Yes "):
            with self.subTest(reply=reply):
                fake = self.fake(loaded=["maker/other-12b", "maker/keeper-1b"], roles={"chat": "maker/big-27b"})
                result, error, _ = self.ready(Answers(reply))
                self.assertEqual((result, error), (("maker/big-27b:1", "Big 27B"), None))
                self.assertEqual(fake.changes(), [("eject", "maker/other-12b"), ("load", "maker/big-27b")])
                self.assertEqual(fake.find("maker/keeper-1b")["state"], "loaded")

    def test_with_nothing_to_unload_it_says_so_and_still_asks(self):
        fake = self.fake(loaded=["maker/keeper-1b"], roles={"chat": "maker/big-27b"})
        answers = Answers("n")
        _, error, printed = self.ready(answers)
        self.assertIn("Big 27B (17.7 GB) isn't loaded in Fake Runtime. Nothing else needs to be unloaded.", printed)
        self.assertEqual((error, answers.prompts, fake.changes()), ("Nothing was loaded.", [PROMPT], []))

    def test_a_changed_list_unloads_nothing_and_asks_again(self):
        fake = self.fake(loaded=["maker/other-12b", "maker/keeper-1b"], roles={"chat": "maker/big-27b"})

        def third_loads_then_yes():
            fake.find("maker/third-8b")["state"] = "loaded"
            return "y"
        answers = Answers(third_loads_then_yes, "n")
        result, error, printed = self.ready(answers)
        self.assertIn("What's loaded changed since that question, so nothing was unloaded.", printed)
        self.assertIn("  Third 8B (5.1 GB)", printed)
        self.assertEqual((result, error, len(answers.prompts)), (None, "Nothing was loaded.", 2))
        self.assertEqual(fake.changes(), [])

    def test_a_failed_load_says_what_was_unloaded_and_does_not_retry(self):
        fake = self.fake(loaded=["maker/other-12b", "maker/keeper-1b"], roles={"chat": "maker/big-27b"})
        fake.load_error = BackendError("Fake Runtime ran out of memory.")
        result, error, _ = self.ready(Answers("y", "y"))
        self.assertIsNone(result)
        self.assertIn("Big 27B didn't load. Fake Runtime ran out of memory.", error)
        self.assertIn("Other 12B was unloaded first.", error)
        self.assertEqual(fake.changes(), [("eject", "maker/other-12b"), ("load", "maker/big-27b")])

    def test_a_model_still_loading_is_not_offered(self):
        fake = self.fake(loaded=["maker/keeper-1b"], roles={"chat": "maker/big-27b"},
                         states={"maker/big-27b": "loading"})
        answers = Answers("y")
        _, error, _ = self.ready(answers)
        self.assertIn("Big 27B is still loading", error)
        self.assertEqual((answers.prompts, fake.changes()), ([], []))

    def test_no_chat_model_and_two_loaded_asks_for_a_choice(self):
        fake = self.fake(loaded=["maker/big-27b", "maker/other-12b"])
        answers = Answers("y")
        _, error, _ = self.ready(answers)
        self.assertIn("No Chat model is chosen", error)
        self.assertIn("Fake Runtime", error)
        self.assertEqual((answers.prompts, fake.changes()), ([], []))

class PickWhenNothingIsLoaded(AskNotesCase):
    PICK = "Pick a model by number [Enter to cancel]: "

    def test_the_installed_models_are_listed_and_a_pick_is_confirmed_then_remembered(self):
        fake = self.fake(loaded=[])
        answers = Answers("1", "y")
        result, error, printed = self.ready(answers)
        self.assertIn("No Chat model is chosen, and none is loaded. Installed in Fake Runtime:", printed)
        self.assertIn("  1. Big 27B (17.7 GB) · vision · tool use", printed)
        self.assertIn("  2. Other 12B (7.4 GB) · no vision · no tool use", printed)
        self.assertIn("  4. Keeper 1B (1.6 GB) · no vision · no tool use", printed)
        self.assertIn("Big 27B (17.7 GB) isn't loaded in Fake Runtime. Nothing else needs to be unloaded.", printed)
        self.assertEqual((result, error, answers.prompts), (("maker/big-27b:1", "Big 27B"), None, [self.PICK, PROMPT]))
        self.assertEqual(fake.changes(), [("load", "maker/big-27b")])
        again = Answers()
        self.assertEqual(self.ready(again)[0], ("maker/big-27b:1", "Big 27B"))
        self.assertEqual(again.prompts, [])

    def test_a_wrong_number_asks_again_and_no_loads_nothing(self):
        fake = self.fake(loaded=[])
        answers = Answers("9", "two", "2", "n")
        result, error, printed = self.ready(answers)
        self.assertEqual(printed.count("That isn't one of the numbers listed."), 2)
        self.assertIn("Other 12B (7.4 GB) isn't loaded in Fake Runtime.", printed)
        self.assertEqual((result, error), (None, "Nothing was loaded."))
        self.assertEqual((answers.prompts, fake.changes()), ([self.PICK] * 3 + [PROMPT], []))

    def test_enter_or_end_of_input_cancels_without_a_load_prompt(self):
        for answers in (Answers(""), Answers(), Answers("quit")):
            with self.subTest(replies=answers.replies[:]):
                fake = self.fake(loaded=[])
                result, error, _ = self.ready(answers)
                self.assertEqual((result, error), (None, "Nothing was loaded."))
                self.assertEqual((answers.prompts, fake.changes()), ([self.PICK], []))

    def test_only_keep_loaded_models_count_as_nothing_loaded(self):
        fake = self.fake(loaded=["maker/keeper-1b"])
        answers = Answers("4")
        result, error, _ = self.ready(answers)
        self.assertEqual((result, error), (("maker/keeper-1b:1", "Keeper 1B"), None))
        self.assertEqual((answers.prompts, fake.changes()), ([self.PICK], []))   # loaded: no y/N
        self.assertEqual(self.ready(Answers())[0], ("maker/keeper-1b:1", "Keeper 1B"))


class ScriptText(unittest.TestCase):
    def test_no_model_names_or_old_load_path_in_the_script(self):
        text = (Path(__file__).resolve().parent.parent / "ask_notes.py").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"qwen|flint|activate_selected_model|LM Studio", text, re.I))


if __name__ == "__main__":
    unittest.main()
