"""Ask before editing (C8): the assistant proposes edits, the student applies them, with a backup.

Run from the project folder:  python -m unittest discover -s tests -v
Everything happens in temporary folders with a fake model and a temporary saved_chats and backup
folder; nothing touches the real notes, index, saved chats, backups or LM Studio.
"""

import contextlib
import hashlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import study_chat  # noqa: E402
import workspace_editor  # noqa: E402
from test_workspace_routes import RouteCase  # noqa: E402
from workspace_reader import WorkspaceRefusal  # noqa: E402

GRADES = "def average(scores):\n    return sum(scores) / len(scores)\n\n\ndef top(scores):\n    return max(scores)\n"
OLD = "    return sum(scores) / len(scores)\n"
NEW = "    if not scores:\n        return 0\n    return sum(scores) / len(scores)\n"


class EditorCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="spectre-edit-test-")
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.folder, self.backups = root / "project", root / "code_backups"
        self.folder.mkdir()
        self.file = self.folder / "grades.py"
        self.file.write_bytes(GRADES.encode("utf-8"))
        (self.folder / ".env").write_text("API_KEY=made-up\n", encoding="utf-8")

    def propose(self, old=OLD, new=NEW, path="grades.py"):
        return workspace_editor.propose_edit(self.folder, path, old, new)

    def apply(self, proposal, label="project-1"):
        return workspace_editor.apply_edit(self.folder, proposal["path"], proposal["old_text"],
                                           proposal["new_text"], proposal["digest"], self.backups, label)


class Proposals(EditorCase):
    def test_a_proposal_shows_the_change_and_writes_nothing(self):
        proposal = self.propose()
        self.assertEqual((proposal["path"], proposal["start_line"], proposal["end_line"]), ("grades.py", 2, 2))
        # Only the inserted lines are marked; the unchanged return line is context.
        self.assertEqual(proposal["diff"][:4], [
            {"kind": "context", "text": "def average(scores):"},
            {"kind": "add", "text": "    if not scores:"},
            {"kind": "add", "text": "        return 0"},
            {"kind": "context", "text": "    return sum(scores) / len(scores)"}])
        replaced = workspace_editor.propose_edit(self.folder, "grades.py", "    return max(scores)\n",
                                                 "    return max(scores, default=0)\n")
        self.assertIn({"kind": "del", "text": "    return max(scores)"}, replaced["diff"])
        self.assertIn({"kind": "add", "text": "    return max(scores, default=0)"}, replaced["diff"])
        self.assertEqual(proposal["digest"], hashlib.sha256(GRADES.encode()).hexdigest())
        self.assertEqual(self.file.read_text(encoding="utf-8"), GRADES)
        self.assertFalse(self.backups.exists())

    def test_the_old_text_must_appear_exactly_once(self):
        with self.assertRaisesRegex(ValueError, "isn't in grades.py"):
            self.propose(old="return min(scores)")
        with self.assertRaisesRegex(ValueError, "more than once"):
            self.propose(old="    return ")
        with self.assertRaisesRegex(ValueError, "no change"):
            self.propose(new=OLD)

    def test_excluded_files_and_big_texts_are_refused(self):
        with self.assertRaises(WorkspaceRefusal):
            self.propose(path=".env", old="API_KEY", new="X")
        with self.assertRaisesRegex(ValueError, "12,000"):
            self.propose(new="x" * 12_001)


class ApplyAndUndo(EditorCase):
    def test_apply_backs_up_then_writes(self):
        proposal = self.propose()
        applied = self.apply(proposal)
        self.assertEqual(self.file.read_text(encoding="utf-8"), GRADES.replace(OLD, NEW))
        backup = self.backups / applied["backup"]
        self.assertTrue(backup.is_relative_to(self.backups))
        self.assertEqual(backup.read_bytes(), GRADES.encode("utf-8"))
        self.assertEqual(applied["digest_after"], hashlib.sha256(self.file.read_bytes()).hexdigest())
        self.assertEqual([path.name for path in self.folder.iterdir() if path.name.startswith(".grades")], [])

    def test_line_endings_and_bom_are_kept(self):
        self.file.write_bytes(b"\xef\xbb\xbf" + GRADES.replace("\n", "\r\n").encode("utf-8"))
        self.apply(self.propose())
        raw = self.file.read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        self.assertEqual(raw[3:].decode("utf-8"), GRADES.replace(OLD, NEW).replace("\n", "\r\n"))

    def test_a_changed_file_is_never_overwritten(self):
        proposal = self.propose()
        self.file.write_text(GRADES + "# changed by hand\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "changed since the edit was proposed"):
            self.apply(proposal)
        self.assertTrue(self.file.read_text(encoding="utf-8").endswith("# changed by hand\n"))

    def test_undo_restores_unless_the_file_changed_again(self):
        applied = self.apply(self.propose())
        workspace_editor.undo_edit(self.folder, "grades.py", self.backups / applied["backup"], applied["digest_after"])
        self.assertEqual(self.file.read_text(encoding="utf-8"), GRADES)
        applied = self.apply(self.propose(), label="project-2")
        self.file.write_text("# rewritten\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "changed after the edit was applied"):
            workspace_editor.undo_edit(self.folder, "grades.py", self.backups / applied["backup"], applied["digest_after"])
        self.assertEqual(self.file.read_text(encoding="utf-8"), "# rewritten\n")


class EditRoutes(RouteCase):
    def setUp(self):
        super().setUp()
        self.backups = self.root / "code_backups"
        patch = mock.patch.object(study_chat, "CODE_BACKUPS", self.backups)
        patch.start()
        self.addCleanup(patch.stop)
        (self.folder_a / "grades.py").write_text(GRADES, encoding="utf-8")
        self.workspace = self.pick(self.folder_a)

    def fake_model(self, calls):
        """The first round asks for these tool calls; the next round answers."""
        def stream(payload, started, tokens, stats=None):
            self.payloads.append(json.loads(json.dumps(payload)))
            if not any(message["role"] == "tool" for message in payload["messages"]):
                return "", "", calls, "tool_calls", tokens + 1
            return "I proposed a guard for empty lists.", "", [], "stop", tokens + 1
        return mock.patch.object(study_chat, "stream_completion", side_effect=stream)

    @staticmethod
    def edit_call(index=0, old=OLD, new=NEW, path="grades.py"):
        return {"id": f"e{index}", "name": "propose_edit",
                "arguments": json.dumps({"path": path, "old_text": old, "new_text": new})}

    def ask(self, permission="edit", calls=None, **fields):
        with self.fake_model(calls if calls is not None else [self.edit_call()]):
            return self.post("/api/code-ask", {"question": "Guard average() against empty lists.",
                                               "workspace_id": self.workspace, "use_tools": True,
                                               "permission": permission, **fields})

    def test_edit_permission_offers_the_tool_and_returns_a_proposal(self):
        sent = self.ask()
        self.assertEqual(sent["status"], 200, sent)
        offered = {tool["function"]["name"] for tool in self.payloads[0]["tools"]}
        self.assertIn("propose_edit", offered)
        system = self.payloads[0]["messages"][0]["content"]
        self.assertIn("Never claim a file was changed", system)
        self.assertNotIn("read-only tools", system)
        [proposal] = sent["value"]["proposals"]
        self.assertEqual((proposal["path"], proposal["start_line"]), ("grades.py", 2))
        self.assertIn({"kind": "add", "text": "        return 0"}, proposal["diff"])
        self.assertNotIn("old_text", proposal)
        self.assertEqual(sent["value"]["file_activity"][-1]["tool"], "propose_edit")
        self.assertEqual((self.folder_a / "grades.py").read_text(encoding="utf-8"), GRADES)

    def test_read_only_neither_offers_nor_runs_the_tool(self):
        sent = self.ask(permission="read")
        self.assertEqual(sent["status"], 200, sent)
        offered = {tool["function"]["name"] for tool in self.payloads[0]["tools"]}
        self.assertNotIn("propose_edit", offered)
        self.assertEqual(sent["value"].get("proposals", []), [])
        self.assertEqual(sent["value"]["file_activity"][-1]["refused"], "Unsupported workspace request.")

    def test_edit_permission_needs_a_folder_and_a_known_level(self):
        sent = self.post("/api/code-ask", {"question": "Hi", "permission": "edit"})
        self.assertEqual(sent["status"], 400)
        self.assertEqual(sent["value"]["error"], "Choose a folder and a model with tool use to propose edits.")
        sent = self.post("/api/code-ask", {"question": "Hi", "permission": "admin"})
        self.assertEqual(sent["value"]["error"], "Choose a supported permission level.")

    def test_at_most_three_proposals_per_answer(self):
        lines = "".join(f"x{i} = {i}\n" for i in range(5))
        (self.folder_a / "many.py").write_text(lines, encoding="utf-8")
        calls = [self.edit_call(i, f"x{i} = {i}\n", f"x{i} = {i + 10}\n", "many.py") for i in range(4)]
        sent = self.ask(calls=calls)
        self.assertEqual(len(sent["value"]["proposals"]), 3)
        self.assertEqual(sent["value"]["file_activity"][-1]["refused"], "Edit proposal limit reached.")

    def test_apply_writes_once_and_undo_restores(self):
        proposal = self.ask()["value"]["proposals"][0]
        applied = self.post("/api/code-apply", {"proposal_id": proposal["id"]})
        self.assertEqual(applied["status"], 200, applied)
        self.assertEqual((self.folder_a / "grades.py").read_text(encoding="utf-8"), GRADES.replace(OLD, NEW))
        self.assertEqual(applied["value"]["state"], "applied")
        self.assertEqual(len(list(self.backups.rglob("grades.py"))), 1)
        again = self.post("/api/code-apply", {"proposal_id": proposal["id"]})
        self.assertEqual((again["status"], again["value"]["error"]), (400, "This edit was already applied."))
        undone = self.post("/api/code-undo", {"proposal_id": proposal["id"]})
        self.assertEqual(undone["status"], 200, undone)
        self.assertEqual((self.folder_a / "grades.py").read_text(encoding="utf-8"), GRADES)

    def test_reject_and_a_changed_folder_stop_apply(self):
        first, second = self.ask(calls=[self.edit_call(0), self.edit_call(1, "    return max(scores)\n",
                                                                           "    return max(scores, default=0)\n")]
                                 )["value"]["proposals"]
        self.assertEqual(self.post("/api/code-reject", {"proposal_id": first["id"]})["value"]["state"], "rejected")
        sent = self.post("/api/code-apply", {"proposal_id": first["id"]})
        self.assertEqual(sent["value"]["error"], "This edit was rejected.")
        self.pick(self.folder_b)
        sent = self.post("/api/code-apply", {"proposal_id": second["id"]})
        self.assertEqual(sent["value"]["error"], "Choose the folder again before applying this edit.")
        self.assertEqual((self.folder_a / "grades.py").read_text(encoding="utf-8"), GRADES)
        self.assertEqual(self.post("/api/code-apply", {"proposal_id": "nope"})["value"]["error"],
                         "That edit isn't available anymore. Ask again.")

    def test_saved_chats_keep_the_outcome_never_the_diff(self):
        marker = "planted-proposal-marker-4e1d"
        sent = self.ask(calls=[self.edit_call(new=f"    # {marker}\n" + OLD)])
        proposal = sent["value"]["proposals"][0]
        self.post("/api/code-apply", {"proposal_id": proposal["id"]})
        [path] = list(self.chats.glob("*.json"))
        raw = path.read_text(encoding="utf-8")
        self.assertNotIn(marker, raw)
        self.assertNotIn("sum(scores)", raw)
        saved = json.loads(raw)["turns"][0]["proposals"]
        self.assertEqual(saved, [{"id": proposal["id"], "path": "grades.py", "start_line": 2, "end_line": 2,
                                  "state": "applied"}])


if __name__ == "__main__":
    unittest.main()
