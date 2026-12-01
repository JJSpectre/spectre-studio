"""Access-control tests for the read-only workspace reader.

Run from the project folder:  python -m unittest discover -s tests -v
Every test builds its own temporary workspace with made-up files. Nothing here reads
the real notes, index or saved chats.
"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from workspace_reader import list_workspace_directory, read_workspace_excerpt  # noqa: E402

FAKE = "made-up test content\n"

# Config and data files whose names mention a secret, plus named folders and exact secret files.
# credentials.py and secrets.py stay hidden by decision (2026-11-30), although they are source files.
BLOCKED = [
    ".env", ".env.local", ".envrc",
    "token.json", "api_tokens.yaml", "client_secret_12345.json", "my-credentials.json",
    "db_password.txt", "Secrets.toml", "settings_secret.ini", "credentials.json",
    "credentials.py", "secrets.py",
    ".docker/config.json", ".kube/config.yaml", ".claude/settings.local.json",
    ".config/gh/hosts.yml", ".ssh/notes.txt", ".git/config.txt", ".aws/config.toml",
]
# Source files a coding assistant needs, even though their names contain the same words.
ALLOWED = [
    "tokenizer.py", "tests/test_tokens.py", "accounts/password_reset.py", "secret_santa.js",
    "README.md", ".config/other/settings.json", "config/app.yaml", "docs/token_usage.md",
]


class WorkspaceCase(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="spectre-ws-test-")
        self.root = Path(self._temp.name).resolve()
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()

    def tearDown(self):
        self._temp.cleanup()

    def make(self, relative, text=FAKE):
        path = self.workspace / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def listed(self, relative="."):
        return {entry["name"] for entry in list_workspace_directory(self.workspace, relative)["entries"]}


class SecretNames(WorkspaceCase):
    def test_blocked_files_cannot_be_read(self):
        for relative in BLOCKED:
            self.make(relative)
            with self.subTest(relative=relative), self.assertRaises(ValueError):
                read_workspace_excerpt(self.workspace, relative)

    def test_blocked_files_and_folders_are_not_listed(self):
        for relative in BLOCKED:
            self.make(relative)
        shown = self.listed()
        for relative in BLOCKED:
            if relative.startswith(".config/"):
                continue   # .config itself is an ordinary folder; only gh inside it is hidden
            with self.subTest(relative=relative):
                self.assertNotIn(relative.split("/")[0], shown)
        self.assertIn(".config", shown)
        self.assertEqual(self.listed(".config"), set())   # gh is hidden; nothing else is in there

    def test_gh_folder_cannot_be_listed(self):
        self.make(".config/gh/hosts.yml")
        with self.assertRaises(ValueError):
            list_workspace_directory(self.workspace, ".config/gh")

    def test_source_files_stay_readable_and_listed(self):
        for relative in ALLOWED:
            self.make(relative)
        for relative in ALLOWED:
            with self.subTest(relative=relative):
                self.assertEqual(read_workspace_excerpt(self.workspace, relative)["text"], FAKE.strip())
        self.assertTrue({"tokenizer.py", "secret_santa.js", "README.md", ".config", "tests"} <= self.listed())
        self.assertIn("other", self.listed(".config"))


class PathEscapes(WorkspaceCase):
    def test_relative_escapes_and_absolute_paths_are_refused(self):
        outside = self.make("../outside.txt")
        self.make("inside.py")
        for relative in ("../outside.txt", "sub/../../outside.txt", str(outside), "C:outside.txt",
                         "\\\\server\\share\\x.txt", "inside.py:hidden", "inside.py.", "inside.py ", "CON.txt"):
            with self.subTest(relative=relative), self.assertRaises(ValueError):
                read_workspace_excerpt(self.workspace, relative)

    @unittest.skipUnless(os.name == "nt", "junctions are Windows-only")
    def test_junction_is_not_followed_or_listed(self):
        target = self.root / "elsewhere"
        target.mkdir()
        (target / "private.txt").write_text(FAKE, encoding="utf-8")
        subprocess.run(["cmd", "/c", "mklink", "/J", str(self.workspace / "link"), str(target)],
                       check=True, capture_output=True)
        self.assertNotIn("link", self.listed())
        with self.assertRaises(ValueError):
            read_workspace_excerpt(self.workspace, "link/private.txt")
        with self.assertRaises(ValueError):
            list_workspace_directory(self.workspace, "link")

    def test_hard_link_is_refused(self):
        outside = self.root / "outside.txt"
        outside.write_text(FAKE, encoding="utf-8")
        os.link(outside, self.workspace / "linked.txt")
        self.assertNotIn("linked.txt", self.listed())
        with self.assertRaises(ValueError):
            read_workspace_excerpt(self.workspace, "linked.txt")


if __name__ == "__main__":
    unittest.main()
