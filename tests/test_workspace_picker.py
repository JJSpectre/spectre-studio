"""Which folders can be approved as the agent's workspace.

Run from the project folder:  python -m unittest discover -s tests -v
The folder dialog and the user-profile folder are both faked with temporary folders.
Nothing here reads the real notes, index or saved chats.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import study_chat  # noqa: E402


class WorkspacePicker(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="spectre-pick-test-")
        self.root = Path(self._temp.name).resolve()
        self.users = self.root / "Users"
        self.profile = self.users / "student"
        self.project = self.profile / "projects" / "app"
        self.other = self.users / "someone-else"
        self.onedrive = self.profile / "OneDrive"
        self.personal = [self.profile / name for name in
                         ("Desktop", "Documents", "Downloads", "Pictures", "Videos", "Music")]
        self.personal += [self.onedrive, self.onedrive / "Documents"]
        self.inside = [self.profile / "Documents" / "rag-study", self.profile / "Downloads" / "some-repo",
                       self.onedrive / "Documents" / "project"]
        for folder in (self.project, self.other, *self.personal, *self.inside):
            folder.mkdir(parents=True, exist_ok=True)
        fake = {"USERPROFILE": str(self.profile), "HOME": str(self.profile), "OneDrive": str(self.onedrive),
                "OneDriveConsumer": str(self.onedrive), "OneDriveCommercial": str(self.onedrive)}
        patches = [
            mock.patch.dict(os.environ, fake),
            mock.patch.object(study_chat, "ACTIVE_WORKSPACE", None),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def tearDown(self):
        self._temp.cleanup()

    def pick(self, folder):
        with mock.patch.object(study_chat, "PICK_WORKSPACE", lambda: str(folder)):
            return study_chat.pick_workspace()

    def test_project_folder_is_approved(self):
        result = self.pick(self.project)
        self.assertEqual(result["name"], "app")
        self.assertEqual(study_chat.ACTIVE_WORKSPACE[1], self.project)

    def test_folder_beside_the_profile_is_approved(self):
        self.assertEqual(self.pick(self.other)["name"], "someone-else")

    def test_broad_folders_are_refused(self):
        anchor = Path(self.root.anchor)
        for folder in (anchor, self.profile, self.users, self.root):
            with self.subTest(folder=str(folder)):
                with self.assertRaises(study_chat.AppError):
                    self.pick(folder)
                self.assertIsNone(study_chat.ACTIVE_WORKSPACE)

    def test_personal_folders_are_refused(self):
        for folder in self.personal:
            with self.subTest(folder=folder.relative_to(self.profile).as_posix()):
                with self.assertRaises(study_chat.AppError):
                    self.pick(folder)
                self.assertIsNone(study_chat.ACTIVE_WORKSPACE)

    def test_project_folders_inside_personal_folders_are_approved(self):
        for folder in self.inside:
            with self.subTest(folder=folder.relative_to(self.profile).as_posix()):
                self.assertEqual(self.pick(folder)["name"], folder.name)

    def test_refusal_keeps_the_previous_workspace(self):
        self.pick(self.project)
        approved = study_chat.ACTIVE_WORKSPACE
        with self.assertRaises(study_chat.AppError):
            self.pick(self.profile)
        self.assertIs(study_chat.ACTIVE_WORKSPACE, approved)

    def test_cancel_changes_nothing(self):
        with mock.patch.object(study_chat, "PICK_WORKSPACE", lambda: None):
            self.assertEqual(study_chat.pick_workspace(), {"cancelled": True})
        self.assertIsNone(study_chat.ACTIVE_WORKSPACE)


class BroadFolderRule(unittest.TestCase):
    def test_share_root_is_too_broad(self):
        from workspace_reader import broad_workspace_reason
        self.assertIsNotNone(broad_workspace_reason(Path(r"\\server\share\\"), Path(r"C:\Users\student")))
        self.assertIsNone(broad_workspace_reason(Path(r"\\server\share\project"), Path(r"C:\Users\student")))

    def test_case_differences_do_not_matter(self):
        from workspace_reader import broad_workspace_reason
        self.assertIsNotNone(broad_workspace_reason(Path(r"c:\users"), Path(r"C:\Users\Student")))
        self.assertIsNotNone(broad_workspace_reason(Path(r"c:\users\student\documents"), Path(r"C:\Users\Student")))

    def test_moved_personal_folder_is_refused(self):
        from workspace_reader import broad_workspace_reason
        moved = {Path(r"D:\Data\Documents")}
        profile = Path(r"C:\Users\student")
        self.assertIsNotNone(broad_workspace_reason(Path(r"D:\Data\Documents"), profile, moved))
        self.assertIsNone(broad_workspace_reason(Path(r"D:\Data\Documents\project"), profile, moved))

    @unittest.skipUnless(os.name == "nt", "known folders are Windows-only")
    def test_windows_known_folders_are_found_and_refused(self):
        # Only compares paths that Windows reports; nothing in these folders is opened or read.
        from workspace_reader import _known_folders, broad_workspace_reason
        found = _known_folders()
        self.assertTrue(any(folder.name.casefold() == "documents" for folder in found))
        for folder in found:
            with self.subTest(folder=folder.name):
                self.assertIsNotNone(broad_workspace_reason(folder.resolve()))


class BrowserModeFlag(unittest.TestCase):
    """The Code page hides its folder controls unless the server says the desktop folder dialog exists.
    (Chat's Agent mode, which used to be removed the same way, left Chat in C7f.)"""

    def page(self, picker):
        handler = study_chat.Handler.__new__(study_chat.Handler)
        handler.path = "/"
        handler.headers = {"Host": f"{study_chat.HOST}:{study_chat.PORT}"}
        sent = {}
        handler.reply = lambda status, value, as_html=False: sent.update(status=status, page=value)
        with mock.patch.object(study_chat, "PICK_WORKSPACE", picker):
            handler.do_GET()
        self.assertEqual(sent["status"], 200)
        return sent["page"]

    def test_browser_mode_says_no_workspace_dialog(self):
        page = self.page(None)
        self.assertNotIn("__WORKSPACE_DESKTOP__", page)
        self.assertIn("$('codeWorkspaceControls').hidden='0'!=='1';", page)

    def test_desktop_app_says_workspace_dialog(self):
        self.assertIn("$('codeWorkspaceControls').hidden='1'!=='1';", self.page(lambda: None))


if __name__ == "__main__":
    unittest.main()
