"""The file preview follows the same access rules as the tree and the assistant (Code page, C1).

Run from the project folder:  python -m unittest discover -s tests -v
Every test builds its own temporary workspace with made-up files. The blocked and allowed names
are the same lists the assistant's access tests use, so the three surfaces can't drift apart.
Nothing here reads the real notes, index or saved chats.
"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import workspace_reader  # noqa: E402
from test_workspace_access import ALLOWED, BLOCKED, FAKE  # noqa: E402
from workspace_reader import (  # noqa: E402
    PREVIEW_LINES, estimate_tokens, list_workspace_directory, preview_workspace_file, read_workspace_excerpt,
)


def blocked_message(name):
    return (f"This file can't be shown. {name} is excluded from workspace access to protect secrets. "
            "It isn't previewed or read by the assistant.")


class PreviewCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="spectre-preview-test-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()

    def write(self, relative, content=FAKE):
        path = self.workspace / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8", newline="\n")
        return path

    def listed(self, relative):
        parent = str(Path(relative).parent).replace("\\", "/")
        try:
            entries = list_workspace_directory(self.workspace, parent)["entries"]
        except ValueError:
            return False   # the folder itself is excluded, so nothing in it is listed
        return Path(relative).name in {entry["name"] for entry in entries}


class OnePolicyForTreeAssistantAndPreview(PreviewCase):
    def test_every_blocked_name_is_refused_by_the_tree_the_assistant_and_the_preview(self):
        for relative in BLOCKED:
            with self.subTest(path=relative):
                self.write(relative)
                self.assertFalse(self.listed(relative), "the tree lists it")
                with self.assertRaises(ValueError):
                    read_workspace_excerpt(self.workspace, relative)
                result = preview_workspace_file(self.workspace, relative)
                self.assertEqual(result["kind"], "blocked")
                self.assertEqual(result["message"], blocked_message(Path(relative).name))
                self.assertNotIn("made-up test content", repr(result))

    def test_every_allowed_name_is_listed_read_and_previewed(self):
        for relative in ALLOWED:
            with self.subTest(path=relative):
                self.write(relative)
                self.assertTrue(self.listed(relative))
                self.assertEqual(read_workspace_excerpt(self.workspace, relative)["text"], FAKE.strip())
                result = preview_workspace_file(self.workspace, relative)
                self.assertEqual((result["kind"], result["lines"]), ("text", [FAKE.strip()]))

    @unittest.skipUnless(os.name == "nt", "junctions are Windows-only")
    def test_a_junction_is_blocked(self):
        target = self.root / "outside"
        target.mkdir()
        (target / "a.txt").write_text("outside secret\n", encoding="utf-8")
        subprocess.run(["cmd", "/c", "mklink", "/J", str(self.workspace / "link"), str(target)],
                       check=True, capture_output=True)
        result = preview_workspace_file(self.workspace, "link/a.txt")
        self.assertEqual(result["kind"], "blocked")
        self.assertNotIn("outside secret", repr(result))

    def test_a_hard_link_is_blocked(self):
        outside = self.root / "outside.txt"
        outside.write_text("outside secret\n", encoding="utf-8")
        os.link(outside, self.workspace / "linked.txt")
        with self.assertRaises(ValueError):
            read_workspace_excerpt(self.workspace, "linked.txt")
        result = preview_workspace_file(self.workspace, "linked.txt")
        self.assertEqual(result["kind"], "blocked")
        self.assertNotIn("outside secret", repr(result))


class WhatCantBePreviewed(PreviewCase):
    def test_binary_content_is_not_a_text_file(self):
        for relative, content in (("data.json", b"{\x00\x01}"), ("notes.txt", b"\xff\xfe\xfa not utf-8")):
            with self.subTest(path=relative):
                self.write(relative, content)
                with self.assertRaises(ValueError):
                    read_workspace_excerpt(self.workspace, relative)
                result = preview_workspace_file(self.workspace, relative)
                self.assertEqual(result["kind"], "binary")
                self.assertEqual(result["message"], f"Not a text file. {relative} is binary, so there's nothing "
                                                    "to preview. The assistant can't read it either.")

    def test_a_non_text_file_type_is_not_a_text_file_and_isnt_listed(self):
        self.write("logo.ico", b"\x00\x00\x01\x00")
        self.assertFalse(self.listed("logo.ico"))
        self.assertEqual(preview_workspace_file(self.workspace, "logo.ico")["kind"], "binary")

    def test_over_the_read_limit_is_too_large(self):
        self.write("big.txt", "x" * (300 * 1024))
        with self.assertRaises(ValueError):
            read_workspace_excerpt(self.workspace, "big.txt")
        result = preview_workspace_file(self.workspace, "big.txt")
        self.assertEqual(result["kind"], "too_large")
        self.assertEqual(result["message"], "Too large to preview. big.txt is 0.3 MB. Files over 256 KiB "
                                            "aren't previewed or read by the assistant.")
        self.assertNotIn("xxxx", repr(result))

    def test_a_missing_file_inside_the_workspace_is_missing_not_an_error(self):
        for relative in ("gone.py", "no_such_folder/gone.py"):
            with self.subTest(path=relative):
                result = preview_workspace_file(self.workspace, relative)
                self.assertEqual(result, {"kind": "missing", "path": relative,
                                          "message": "This file is no longer in the folder."})

    def test_a_file_that_changed_while_being_read(self):
        self.write("moving.py", "print('made up')\n")
        with mock.patch.object(workspace_reader.os.path, "samestat", lambda first, second: False):
            with self.assertRaises(ValueError):
                read_workspace_excerpt(self.workspace, "moving.py")
            result = preview_workspace_file(self.workspace, "moving.py")
        self.assertEqual(result, {"kind": "changed", "path": "moving.py",
                                  "message": "This file changed while it was being read. Try again."})

    def test_a_blocked_attachment_uses_the_preview_message(self):
        self.write(".env")
        preview = preview_workspace_file(self.workspace, ".env")

        with self.assertRaises(workspace_reader.WorkspaceRefusal) as caught:
            workspace_reader.read_workspace_attachment(self.workspace, ".env", 1, 1)

        self.assertEqual(caught.exception.kind, preview["kind"])
        self.assertEqual(str(caught.exception), preview["message"])

    def test_a_hard_link_is_never_reported_as_changed(self):
        outside = self.root / "outside.txt"
        outside.write_text("outside secret\n", encoding="utf-8")
        os.link(outside, self.workspace / "linked.txt")
        with mock.patch.object(workspace_reader.os.path, "samestat", lambda first, second: False):
            result = preview_workspace_file(self.workspace, "linked.txt")
        self.assertEqual(result["kind"], "blocked")
        self.assertNotIn("outside secret", repr(result))

    def test_paths_outside_the_workspace_are_refused(self):
        for relative in ("../outside.txt", "C:/Windows/win.ini", "", "/etc/passwd.txt"):
            with self.subTest(path=relative), self.assertRaises(ValueError):
                preview_workspace_file(self.workspace, relative)


class Paging(PreviewCase):
    def setUp(self):
        super().setUp()
        self.write("long.py", "".join(f"line {number}\n" for number in range(1, 1001)))

    def page(self, start):
        result = preview_workspace_file(self.workspace, "long.py", start)
        return result["start_line"], result["end_line"], result["total_lines"], len(result["lines"])

    def test_an_attachment_reads_the_requested_range_across_preview_pages(self):
        result = workspace_reader.read_workspace_attachment(self.workspace, "long.py", 400, 402)

        self.assertEqual(result, {
            "path": "long.py",
            "start_line": 400,
            "end_line": 402,
            "text": "line 400\nline 401\nline 402",
        })

    def test_pages_of_400_lines(self):
        self.assertEqual(PREVIEW_LINES, 400)
        self.assertEqual(self.page(1), (1, 400, 1000, 400))
        self.assertEqual(self.page(401), (401, 800, 1000, 400))
        self.assertEqual(self.page(950), (950, 1000, 1000, 51))

    def test_go_to_line_starts_the_page_there(self):
        result = preview_workspace_file(self.workspace, "long.py", 523)
        self.assertEqual((result["start_line"], result["lines"][0]), (523, "line 523"))

    def test_lines_outside_the_file_are_refused(self):
        for start in (0, 1001, -5, "3", None):
            with self.subTest(start=start), self.assertRaises(ValueError):
                preview_workspace_file(self.workspace, "long.py", start)


class TokenEstimate(PreviewCase):
    def test_the_estimate_rounds_up_from_characters_over_three(self):
        self.assertEqual([estimate_tokens(text) for text in ("", "a", "abc", "abcd", "x" * 300)], [0, 1, 1, 2, 100])

    def test_the_preview_estimates_the_whole_file_and_the_lines_shown(self):
        text = "".join(f"line {number}\n" for number in range(1, 1001))
        self.write("long.py", text)
        result = preview_workspace_file(self.workspace, "long.py")
        self.assertEqual(result["file_tokens"], estimate_tokens(text.rstrip("\n")))
        self.assertEqual(result["shown_tokens"], estimate_tokens("\n".join(result["lines"])))
        self.assertGreater(result["file_tokens"], len(text) / 4, "the estimate errs high, never low")


if __name__ == "__main__":
    unittest.main()
