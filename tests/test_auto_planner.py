"""Automatic models M4 (user, 2026-12-14): the Planner and Hard questions use their own roles.

The automatic mail check is background work: it loads a Planner model only if it fits next to what's
loaded, and never unloads anything. A mail check the user starts may make room. A fake backend.
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import study_chat  # noqa: E402
from test_auto_load import AutoCase  # noqa: E402


class PlannerRole(AutoCase):
    def test_an_automatic_planner_loads_its_model_beside_chat(self):
        fake = self.fake(loaded=["maker/inkling"], roles={"chat": "auto", "planner": "auto"},
                         preferred={"chat": ["maker/inkling"], "planner": ["maker/gemma"]})
        found = study_chat.answer_model("planner", background=True)
        self.assertEqual((found["id"], found["role"]), ("maker/gemma", "planner"))
        self.assertEqual(fake.changes(), [("load", "maker/gemma")])

    def test_background_work_without_room_waits_and_changes_nothing(self):
        fake = self.fake(loaded=["maker/inkling", "maker/flint"], roles={"planner": "auto"},
                         preferred={"planner": ["maker/gemma"]})
        with self.assertRaisesRegex(study_chat.AppError, "no room"):
            study_chat.answer_model("planner", background=True)
        self.assertEqual(fake.changes(), [])

    def test_a_check_the_user_starts_may_make_room(self):
        fake = self.fake(loaded=["maker/inkling", "maker/flint"], roles={"planner": "auto"},
                         preferred={"planner": ["maker/gemma"]})
        self.assertEqual(study_chat.answer_model("planner")["id"], "maker/gemma")
        self.assertEqual(fake.changes(), [("eject", "maker/flint"), ("load", "maker/gemma")])

    def test_no_planner_choice_uses_chat_as_before(self):
        fake = self.fake(loaded=["maker/inkling"], roles={"chat": "maker/inkling"})
        self.assertEqual(study_chat.answer_model("planner", background=True)["id"], "maker/inkling")
        self.assertEqual(fake.changes(), [])

    def test_a_specific_planner_model_still_asks_first(self):
        for chat in (None, "auto"):   # an Automatic Chat doesn't change a specific Planner choice
            with self.subTest(chat=chat):
                fake = self.fake(loaded=["maker/inkling"], roles={"chat": chat, "planner": "maker/gemma"},
                                 preferred={"chat": ["maker/flint"]})
                with self.assertRaises(study_chat.ModelNotLoaded):
                    study_chat.answer_model("planner", background=True)
                self.assertEqual(fake.changes(), [])

    def test_hard_questions_use_their_own_list(self):
        fake = self.fake(loaded=["maker/gemma"], roles={"chat": "auto", "hard": "auto"},
                         preferred={"chat": ["maker/gemma"], "hard": ["maker/flint"]})
        self.assertEqual(study_chat.answer_model("hard")["id"], "maker/flint")
        self.assertEqual(fake.changes(), [("load", "maker/flint")])


class MailCheck(unittest.TestCase):
    def test_the_mail_scan_uses_the_planner_role(self):
        with mock.patch.object(study_chat.mail, "recent", return_value=[{"uid": "1"}]), \
                mock.patch.object(study_chat.planner, "scanned", return_value=False), \
                mock.patch.object(study_chat.planner, "save_findings"), \
                mock.patch.object(study_chat.planner, "list_findings", return_value=[]), \
                mock.patch.object(study_chat, "find_in_mail", return_value=[]), \
                mock.patch.object(study_chat, "answer_model", return_value={"id": "m"}) as chosen:
            study_chat.scan_mail("icloud")
            study_chat.scan_mail("icloud", background=True)
        self.assertEqual(chosen.call_args_list, [mock.call("planner", background=False),
                                                 mock.call("planner", background=True)])

    def test_the_automatic_check_is_background_work(self):
        with mock.patch.object(study_chat.mail, "accounts", return_value=[{"kind": "icloud", "connected": True}]), \
                mock.patch.object(study_chat, "scan_mail") as scan:
            study_chat.scan_when_idle()
        scan.assert_called_once_with("icloud", background=True)


if __name__ == "__main__":
    unittest.main()
