"""Automatic models M8 (user, 2026-12-14): Think harder, and Retry with the stronger model.

A question sent with harder: true is answered by the Hard questions role instead of Chat's model, on Chat,
General and Projects. Hard questions without a choice of its own uses Chat's model, sidebar pick included.
A fake backend.
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import study_chat  # noqa: E402
from test_auto_load import AutoCase  # noqa: E402


class HardRole(AutoCase):
    def test_a_saved_hard_model_wins_over_the_sidebar_pick(self):
        self.fake(loaded=["maker/inkling", "maker/gemma"], roles={"hard": "maker/gemma"})
        with mock.patch.object(study_chat, "CHAT_CHOICE", "maker/inkling"):
            self.assertEqual(study_chat.question_model({"harder": True})["id"], "maker/gemma")
            self.assertEqual(study_chat.question_model({})["id"], "maker/inkling")

    def test_no_hard_choice_uses_chats_model_and_the_sidebar_pick(self):
        self.fake(loaded=["maker/inkling", "maker/gemma"], roles={"chat": "maker/gemma"})
        self.assertEqual(study_chat.question_model({"harder": True})["id"], "maker/gemma")
        with mock.patch.object(study_chat, "CHAT_CHOICE", "maker/inkling"):
            self.assertEqual(study_chat.question_model({"harder": True})["id"], "maker/inkling")

    def test_an_automatic_hard_role_loads_its_model(self):
        fake = self.fake(loaded=["maker/gemma"], roles={"chat": "maker/gemma", "hard": "auto"},
                         preferred={"hard": ["maker/inkling"]})
        found = study_chat.question_model({"harder": True})
        self.assertEqual((found["id"], found["role"]), ("maker/inkling", "hard"))
        self.assertEqual(fake.changes(), [("load", "maker/inkling")])

    def test_only_true_means_harder(self):
        self.fake(loaded=["maker/inkling", "maker/gemma"], roles={"chat": "maker/inkling", "hard": "maker/gemma"})
        for value in ("yes", 1, None, False):
            self.assertEqual(study_chat.question_model({"harder": value})["id"], "maker/inkling")

    def test_an_image_question_that_thinks_harder_needs_vision(self):
        fake = self.fake(loaded=["maker/flint"], roles={"hard": "auto"},
                         preferred={"hard": ["maker/flint", "maker/gemma"]})
        self.assertEqual(study_chat.question_model({"harder": True}, need_vision=True)["id"], "maker/gemma")
        self.assertEqual(fake.changes(), [("load", "maker/gemma")])


class EveryPageUsesIt(unittest.TestCase):
    """Chat, General and Projects pick their model through question_model."""

    def picked(self, answer, data, *patches):
        stop = study_chat.AppError("stopped after picking the model")
        with mock.patch.object(study_chat, "question_model", side_effect=stop) as pick, \
                mock.patch.object(study_chat, "web_search_settings_for", return_value=None):
            for patch in patches:
                patch.start()
            try:
                with self.assertRaisesRegex(study_chat.AppError, "stopped after"):
                    answer(data)
            finally:
                for patch in patches:
                    patch.stop()
        return pick.call_args

    def test_chat(self):
        data = {"question": "Why?", "harder": True}
        call = self.picked(study_chat.answer_question, data,
                           mock.patch.object(study_chat, "scope_files", return_value=([], [])))
        self.assertEqual(call, mock.call(data, need_vision=False))

    def test_general(self):
        data = {"question": "Why?", "harder": True}
        call = self.picked(study_chat.answer_general_question, data,
                           mock.patch.object(study_chat, "general_history", return_value=[]),
                           mock.patch("chats.general_context", return_value=[]))
        self.assertEqual(call, mock.call(data))

    def test_projects(self):
        data = {"question": "Why?", "harder": True, "id": "p1"}
        call = self.picked(study_chat.answer_project_question, data,
                           mock.patch.object(study_chat.projects, "load_conversation", return_value=[]))
        self.assertEqual(call, mock.call(data))


if __name__ == "__main__":
    unittest.main()
