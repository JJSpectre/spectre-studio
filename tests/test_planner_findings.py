"""Planner step 3 (user, 2026-12-14): the loaded model finds events and tasks in mail; nothing happens without a click.

Made-up mail and a fake model; the mail account and the model server are never reached.
"""
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import mail
import planner
import study_chat
from test_workspace_routes import RouteCase

NOTE = {"uid": 7, "sender": "Prof. Rivera", "subject": "STAT-1212: Lab 6 posted", "date": "2026-12-14T09:12:00-05:00",
        "text": "Lab 6 is due Friday at 11:59 PM on Canvas. Late work loses 10% per day."}
CHOSEN = {"instance": "made-up-model", "name": "Made-up 8B", "context": 8192}
REPLY = json.dumps([{"kind": "task", "title": "Lab 6 report", "when": "2026-12-18T23:59",
                     "quote": "Lab 6 is due Friday at 11:59 PM"}])


class Case(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.asked = []
        local = patch.dict("os.environ", {"LOCALAPPDATA": temp.name})
        local.start()
        self.addCleanup(local.stop)

    def model(self, reply=REPLY):
        def generate(instance, messages, **_):
            self.asked.append(messages)
            return reply, "", None
        return patch.object(study_chat, "generate_answer", side_effect=generate)


class Finding(Case):
    def test_the_model_finds_a_task_with_its_time_and_quote(self):
        with self.model():
            found = study_chat.find_in_mail(CHOSEN, NOTE, date(2026, 12, 14))
        self.assertEqual(found, [{"kind": "task", "title": "Lab 6 report", "when": "2026-12-18T23:59",
                                  "quote": "Lab 6 is due Friday at 11:59 PM"}])
        system, user = self.asked[0]
        self.assertIn("Monday, December 14, 2026", system["content"])
        self.assertIn("untrusted", system["content"])
        self.assertEqual(json.loads(user["content"])["text"], NOTE["text"])

    def test_answers_that_do_not_fit_are_dropped_not_trusted(self):
        reply = json.dumps([
            {"kind": "meeting", "title": "Bad kind", "when": None, "quote": ""},
            {"kind": "event", "title": "", "when": None, "quote": ""},
            {"kind": "event", "title": "Bad time", "when": "next Friday", "quote": ""},
            {"kind": "event", "title": "Made-up quote", "when": "2026-12-15T19:00", "quote": "Not in the mail"},
            {"kind": "event", "title": "Kept", "when": "2026-12-15T19:00"},
        ] + [{"kind": "task", "title": f"Extra {n}", "when": None} for n in range(9)])
        with self.model("Sure! Here you go:\n```json\n" + reply + "\n```"):
            found = study_chat.find_in_mail(CHOSEN, NOTE, date(2026, 12, 14))
        self.assertEqual(found[0], {"kind": "event", "title": "Made-up quote", "when": "2026-12-15T19:00", "quote": ""})
        self.assertEqual(found[1]["title"], "Kept")
        self.assertEqual(len(found), study_chat.FINDINGS_PER_MAIL)

    def test_nothing_or_nonsense_finds_nothing(self):
        for reply in ("[]", "NONE", "I can't help with that.", "{\"kind\": \"task\"}", ""):
            with self.subTest(reply=reply), self.model(reply):
                self.assertEqual(study_chat.find_in_mail(CHOSEN, NOTE, date(2026, 12, 14)), [])


class Scan(Case):
    def test_each_message_is_read_by_the_model_once(self):
        older = dict(NOTE, uid=3, subject="Older")
        with (self.model(), patch.object(mail, "recent", return_value=[NOTE, older]),
              patch.object(study_chat, "answer_model", return_value=CHOSEN)):
            first = study_chat.scan_mail("icloud")
            again = study_chat.scan_mail("icloud")
        self.assertEqual((first["read"], again["read"]), (2, 0))
        self.assertEqual(len(self.asked), 2)
        listed = planner.list_findings()
        self.assertEqual({f["subject"] for f in listed}, {"STAT-1212: Lab 6 posted", "Older"})
        self.assertEqual(listed[0]["status"], "new")

    def test_without_a_loaded_model_it_waits_and_loads_nothing(self):
        with (patch.object(mail, "recent", return_value=[NOTE]),
              patch.object(study_chat, "answer_model", side_effect=study_chat.AppError("Not loaded.")),
              self.model()):
            with self.assertRaisesRegex(study_chat.AppError, "Not loaded"):
                study_chat.scan_mail("icloud")
        self.assertEqual(self.asked, [])
        self.assertEqual(planner.list_findings(), [])

    def test_a_mail_problem_becomes_a_message(self):
        with patch.object(mail, "recent", side_effect=mail.MailProblem("Connect iCloud mail first.")):
            with self.assertRaisesRegex(study_chat.AppError, "Connect"):
                study_chat.scan_mail("icloud")


class AutoScan(Case):
    """Every 15 minutes while the app is open: only for connected accounts, only when nothing else is running."""

    def test_it_scans_connected_accounts_when_idle(self):
        with (patch.object(mail, "accounts", return_value=[{"kind": "icloud", "connected": True}]),
              patch.object(study_chat, "scan_mail") as scan):
            study_chat.scan_when_idle()
        scan.assert_called_once_with("icloud", background=True)   # never unloads a model (M4)
        self.assertFalse(study_chat.WORK.locked())

    def test_it_waits_while_other_work_runs_or_nothing_is_connected(self):
        with (patch.object(mail, "accounts", return_value=[{"kind": "icloud", "connected": False}]),
              patch.object(study_chat, "scan_mail") as scan):
            study_chat.scan_when_idle()
        scan.assert_not_called()
        with (patch.object(mail, "accounts", return_value=[{"kind": "icloud", "connected": True}]),
              patch.object(study_chat, "scan_mail") as scan):
            study_chat.WORK.acquire()
            try:
                study_chat.scan_when_idle()
            finally:
                study_chat.WORK.release()
        scan.assert_not_called()

    def test_a_problem_is_logged_and_the_lock_is_released(self):
        with (patch.object(mail, "accounts", return_value=[{"kind": "icloud", "connected": True}]),
              patch.object(study_chat, "scan_mail", side_effect=study_chat.AppError("Not loaded.")),
              patch("builtins.print") as said):
            study_chat.scan_when_idle()
        self.assertFalse(study_chat.WORK.locked())
        said.assert_called()


class Acting(Case):
    def setUp(self):
        super().setUp()
        planner.save_findings("icloud", NOTE, [{"kind": "task", "title": "Lab 6 report", "when": "2026-12-18T23:59",
                                                "quote": "Lab 6 is due Friday at 11:59 PM"}])
        self.finding = planner.list_findings()[0]

    def test_make_a_task_adds_it_with_a_reminder_and_marks_the_finding(self):
        task = planner.act_on_finding(self.finding["id"], "task")
        self.assertEqual((task["title"], task["due"], task["remind"]), ("Lab 6 report", "2026-12-18T23:59", 1440))
        self.assertEqual(planner.list_findings()[0]["status"], "added")
        with self.assertRaises(planner.PlannerProblem):
            planner.act_on_finding(self.finding["id"], "task")

    def test_dismiss_adds_nothing(self):
        planner.act_on_finding(self.finding["id"], "dismiss")
        self.assertEqual(planner.list_tasks(), [])
        self.assertEqual(planner.list_findings()[0]["status"], "dismissed")

    def test_unknown_actions_and_ids_are_refused(self):
        for finding_id, action in ((self.finding["id"], "send"), (999, "task"), ("1", "task")):
            with self.subTest(action=action), self.assertRaises(planner.PlannerProblem):
                planner.act_on_finding(finding_id, action)


class Routes(RouteCase):
    def setUp(self):
        super().setUp()
        local = patch.dict("os.environ", {"LOCALAPPDATA": str(self.root / "local-app-data")})
        local.start()
        self.addCleanup(local.stop)

    def test_scan_list_and_act_through_the_page_routes(self):
        with (patch.object(mail, "recent", return_value=[NOTE]),
              patch.object(study_chat, "answer_model", return_value=CHOSEN),
              patch.object(study_chat, "generate_answer", return_value=(REPLY, "", None))):
            scanned = self.post("/api/planner-scan", {"kind": "icloud"})
        self.assertEqual(scanned["status"], 200, scanned)
        found = scanned["value"]["findings"]
        self.assertEqual(found[0]["title"], "Lab 6 report")
        acted = self.post("/api/planner-finding-act", {"id": found[0]["id"], "action": "task"})
        self.assertEqual(acted["status"], 200, acted)
        self.assertEqual(self.post("/api/planner-tasks", {})["value"]["tasks"][0]["title"], "Lab 6 report")
        bad = self.post("/api/planner-finding-act", {"id": found[0]["id"], "action": "send"})
        self.assertEqual(bad["status"], 400, bad)


if __name__ == "__main__":
    unittest.main()
