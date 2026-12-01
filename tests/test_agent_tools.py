"""What the workspace tools tell the model when a request can't be served.

Run from the project folder:  python -m unittest discover -s tests -v
Calls run_agent_tool directly on a temporary workspace with made-up files. Nothing here
reads the real notes, index or saved chats, or talks to LM Studio.
"""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import study_chat  # noqa: E402


class AgentToolErrors(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="spectre-tools-test-")
        workspace = Path(self._temp.name).resolve() / "workspace"
        workspace.mkdir()
        (workspace / "app.py").write_text("".join(f"line {n}\n" for n in range(1, 201)), encoding="utf-8")
        (workspace / "big.txt").write_text("x" * (300 * 1024), encoding="utf-8")
        (workspace / ".env").write_text("API_KEY=made-up", encoding="utf-8")
        patch = mock.patch.object(study_chat, "ACTIVE_WORKSPACE", ("test-id", workspace, workspace.lstat()))
        patch.start()
        self.addCleanup(patch.stop)

    def tearDown(self):
        self._temp.cleanup()

    def tool(self, name, **args):
        tools = {"workspace_id": "test-id", "calls": 0, "output_chars": 0, "references": [], "file_activity": []}
        return study_chat.run_agent_tool(name, args, tools)

    def test_line_limit_is_explained(self):
        self.assertEqual(self.tool("read_workspace", path="app.py", start_line=1, end_line=100),
                         "Error: Choose a range of up to 80 lines.")

    def test_size_limit_is_explained(self):
        self.assertEqual(self.tool("read_workspace", path="big.txt"),
                         "Error: This file exceeds the 256 KiB workspace read limit.")

    def test_missing_file_is_named_as_missing(self):
        self.assertEqual(self.tool("read_workspace", path="nothing-here.py"),
                         "Error: no such file or folder in the workspace.")
        self.assertEqual(self.tool("list_workspace", path="no-folder"),
                         "Error: no such file or folder in the workspace.")

    def test_excluded_file_says_excluded_without_contents(self):
        output = self.tool("read_workspace", path=".env")
        self.assertEqual(output, "Error: This file is excluded from workspace access.")
        self.assertNotIn("made-up", output)
        # The same answer whether or not the file exists, so it reveals nothing about the folder.
        self.assertEqual(self.tool("read_workspace", path="sub/.env.local"), output)

    def test_system_errors_stay_generic_without_paths(self):
        error = PermissionError(13, "Access is denied", r"C:\private\made-up\secret-folder")
        for failure in (error, RuntimeError(r"Symlink loop from C:\private\made-up")):
            with self.subTest(failure=type(failure).__name__):
                with mock.patch("workspace_reader.list_workspace_directory", side_effect=failure):
                    output = self.tool("list_workspace", path=".")
                self.assertEqual(output, "Error: the requested workspace path or range could not be accessed.")
                self.assertNotIn("private", output)

    def test_unsupported_arguments_keep_their_message(self):
        self.assertEqual(self.tool("read_workspace", path="app.py", mode="write"),
                         "Error: unsupported workspace tool or arguments.")

    def test_a_good_read_still_works(self):
        self.assertIn('"start_line": 1', self.tool("read_workspace", path="app.py", start_line=1, end_line=3))


if __name__ == "__main__":
    unittest.main()
