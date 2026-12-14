"""Planner step 1 (user, 2026-12-14): tasks and reminders, stored in the Windows profile, outside Git.

Made-up tasks in a temporary profile folder; nothing touches the real notes, index, chats or planner.
"""
import base64
import re
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import planner
import study_chat
from test_workspace_routes import RouteCase


class PlannerCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.profile = Path(temp.name)
        local = patch.dict("os.environ", {"LOCALAPPDATA": str(self.profile)})
        local.start()
        self.addCleanup(local.stop)


class Tasks(PlannerCase):
    def test_a_task_is_saved_in_the_profile(self):
        task = planner.add_task("Lab 6 report", due="2026-12-18T23:59", remind=1440)
        self.assertEqual((task["title"], task["due"], task["remind"], task["done"]),
                         ("Lab 6 report", "2026-12-18T23:59", 1440, False))
        self.assertTrue((self.profile / "Spectre Studio" / "planner" / "planner.sqlite3").is_file())
        self.assertEqual([t["id"] for t in planner.list_tasks()], [task["id"]])

    def test_open_tasks_come_first_soonest_due_first_then_done_ones(self):
        later = planner.add_task("Later", due="2026-12-20T09:00")
        undated = planner.add_task("Someday")
        soon = planner.add_task("Soon", due="2026-12-15T09:00")
        done = planner.add_task("Finished", due="2026-12-01T09:00")
        planner.set_task(done["id"], done=True)
        self.assertEqual([t["title"] for t in planner.list_tasks()], ["Soon", "Later", "Someday", "Finished"])
        self.assertTrue(planner.list_tasks()[-1]["done"])
        del later, undated, soon

    def test_changing_and_deleting(self):
        task = planner.add_task("Quiz", due="2026-12-15T14:00", remind=60)
        changed = planner.set_task(task["id"], title="Quiz 5", due=None, remind=None)
        self.assertEqual((changed["title"], changed["due"], changed["remind"]), ("Quiz 5", None, None))
        planner.delete_task(task["id"])
        self.assertEqual(planner.list_tasks(), [])
        with self.assertRaises(planner.PlannerProblem):
            planner.delete_task(task["id"])

    def test_bad_input_is_refused(self):
        for title, due, remind in (("", None, None), (" ", None, None), ("x" * 201, None, None), (7, None, None),
                                   ("Ok", "tomorrow", None), ("Ok", "2026-13-01T10:00", None),
                                   ("Ok", "2026-12-15T10:00", 7), ("Ok", None, 60), ("Ok", "2026-12-15T10:00", True)):
            with self.subTest(title=title, due=due, remind=remind), self.assertRaises(planner.PlannerProblem):
                planner.add_task(title, due=due, remind=remind)
        self.assertEqual(planner.list_tasks(), [])

    def test_done_tasks_kept_are_limited(self):
        for n in range(planner.DONE_SHOWN + 5):
            planner.set_task(planner.add_task(f"Done {n}")["id"], done=True)
        self.assertEqual(len(planner.list_tasks()), planner.DONE_SHOWN)


class Reminders(PlannerCase):
    def test_a_reminder_fires_once_when_its_time_comes(self):
        task = planner.add_task("Quiz", due="2026-12-15T15:00", remind=60)
        planner.add_task("No reminder", due="2026-12-15T13:00")
        self.assertEqual(planner.due_reminders(datetime(2026, 12, 15, 13, 59)), [])
        fired = planner.due_reminders(datetime(2026, 12, 15, 14, 0))
        self.assertEqual([t["id"] for t in fired], [task["id"]])
        self.assertEqual(planner.due_reminders(datetime(2026, 12, 15, 14, 30)), [])

    def test_done_tasks_never_remind_and_a_new_time_reminds_again(self):
        done = planner.add_task("Done one", due="2026-12-15T15:00", remind=0)
        planner.set_task(done["id"], done=True)
        moved = planner.add_task("Moved", due="2026-12-15T15:00", remind=0)
        self.assertEqual([t["id"] for t in planner.due_reminders(datetime(2026, 12, 15, 15, 0))], [moved["id"]])
        planner.set_task(moved["id"], due="2026-12-16T15:00", remind=0)
        self.assertEqual(planner.due_reminders(datetime(2026, 12, 15, 16, 0)), [])
        self.assertEqual([t["id"] for t in planner.due_reminders(datetime(2026, 12, 16, 15, 0))], [moved["id"]])

    def test_a_reminder_missed_while_the_app_was_closed_fires_on_the_next_check(self):
        task = planner.add_task("Missed", due="2026-12-10T09:00", remind=15)
        self.assertEqual([t["id"] for t in planner.due_reminders(datetime(2026, 12, 15, 8, 0))], [task["id"]])


class Notification(unittest.TestCase):
    def test_the_toast_text_cannot_break_out_of_the_script(self):
        task = {"title": "Quiz '); Remove-Item C:\\ -Recurse; ('<b>&", "due": "2026-12-15T15:00"}
        with patch("subprocess.run") as run:
            study_chat.notify_task(task)
        args = run.call_args.args[0]
        self.assertEqual(args[:4], ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand"])
        script = base64.b64decode(args[4]).decode("utf-16-le")
        self.assertNotIn("Remove-Item", script)
        xml = base64.b64decode(re.search(r"FromBase64String\('([A-Za-z0-9+/=]+)'\)", script)[1]).decode("utf-8")
        self.assertIn("Quiz &apos;); Remove-Item C:\\ -Recurse; (&apos;&lt;b&gt;&amp;", xml)
        self.assertIn("Tue, Dec 15 · 3:00 PM", xml)
        self.assertTrue(run.call_args.kwargs.get("creationflags") or run.call_args.kwargs.get("capture_output"))

    def test_a_failed_toast_is_logged_not_raised(self):
        with patch("subprocess.run", side_effect=OSError("made-up")), patch("traceback.print_exc") as logged:
            study_chat.notify_task({"title": "Quiz", "due": None})
        logged.assert_called_once()

    def test_the_reminder_check_notifies_each_due_task(self):
        tasks = [{"title": "A", "due": None}, {"title": "B", "due": None}]
        with (patch.object(planner, "due_reminders", return_value=tasks),
              patch.object(study_chat, "notify_task") as notify):
            study_chat.check_reminders()
        self.assertEqual([call.args[0]["title"] for call in notify.call_args_list], ["A", "B"])


class Routes(RouteCase):
    def setUp(self):
        super().setUp()
        local = patch.dict("os.environ", {"LOCALAPPDATA": str(self.root / "local-app-data")})
        local.start()
        self.addCleanup(local.stop)

    def test_tasks_through_the_page_routes(self):
        added = self.post("/api/planner-task-add", {"title": "Quiz 5", "due": "2026-12-15T15:00", "remind": 60})
        self.assertEqual(added["status"], 200, added)
        task = added["value"]["task"]
        listed = self.post("/api/planner-tasks", {})
        self.assertEqual([t["id"] for t in listed["value"]["tasks"]], [task["id"]])
        ticked = self.post("/api/planner-task-set", {"id": task["id"], "done": True})
        self.assertTrue(ticked["value"]["task"]["done"])
        gone = self.post("/api/planner-task-delete", {"id": task["id"]})
        self.assertEqual(gone["status"], 200, gone)
        self.assertEqual(self.post("/api/planner-tasks", {})["value"]["tasks"], [])

    def test_bad_requests_get_a_message(self):
        for path, body in (("/api/planner-task-add", {"title": ""}),
                           ("/api/planner-task-set", {"id": "x", "done": True}),
                           ("/api/planner-task-set", {"id": 999, "done": "yes"}),
                           ("/api/planner-task-delete", {"id": 999})):
            with self.subTest(path=path, body=body):
                sent = self.post(path, body)
                self.assertEqual(sent["status"], 400, sent)
                self.assertTrue(sent["value"]["error"])


if __name__ == "__main__":
    unittest.main()
