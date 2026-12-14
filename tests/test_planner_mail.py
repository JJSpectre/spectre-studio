"""Planner step 2 (user, 2026-12-14): connect iCloud mail, read-only.

A fake IMAP server object and a fake credential store stand in for iCloud and Windows Credential Manager;
nothing here reaches a real account or the real Credential Manager.
"""
import imaplib
import tempfile
import unittest
from email.message import EmailMessage
from pathlib import Path
from unittest.mock import patch

import mail
import study_chat
from test_workspace_routes import RouteCase

ADDRESS = "someone@icloud.example"
PASSWORD = "abcd-efgh-ijkl-mnop"


def message(subject, sender, body, html=None):
    note = EmailMessage()
    note["From"], note["Subject"], note["Date"] = sender, subject, "Mon, 14 Dec 2026 09:12:00 -0500"
    note["Message-ID"] = f"<{abs(hash(subject))}@example>"
    note.set_content(body)
    if html:
        note.add_alternative(html, subtype="html")
    return note.as_bytes()


class FakeImap:
    """Records every command, so tests can show nothing changes mail."""
    instances = []
    mailbox = {}
    password = PASSWORD

    def __init__(self, host, port, ssl_context=None, timeout=None):
        self.host, self.port, self.commands = host, port, []
        FakeImap.instances.append(self)

    def login(self, user, password):
        self.commands.append(("login", user))
        if password != FakeImap.password:
            raise imaplib.IMAP4.error("[AUTHENTICATIONFAILED] Authentication failed.")
        return "OK", [b"done"]

    def select(self, box="INBOX", readonly=False):
        self.commands.append(("select", box, readonly))
        return "OK", [str(len(self.mailbox)).encode()]

    def uid(self, command, *args):
        self.commands.append(("uid", command, *args))
        if command == "SEARCH":
            return "OK", [b" ".join(str(uid).encode() for uid in sorted(self.mailbox))]
        if command == "FETCH":
            uid = int(args[0])
            return "OK", [(f"{uid} (UID {uid} BODY[]<0> {{9}}".encode(), self.mailbox[uid]), b")"]
        raise AssertionError(f"Unexpected command {command}")

    def logout(self):
        self.commands.append(("logout",))
        return "BYE", [b""]


class FakeVault(dict):
    def save(self, target, user, secret):
        self[target] = (user, secret)

    def load(self, target):
        return self.get(target)

    def delete(self, target):
        self.pop(target, None)


class MailCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.profile = Path(temp.name)
        self.vault = FakeVault()
        FakeImap.instances, FakeImap.password = [], PASSWORD
        FakeImap.mailbox = {
            7: message("STAT-1212: Lab 6 posted", "Prof. Rivera <rivera@college.example>",
                       "Lab 6 is due Friday at 11:59 PM on Canvas."),
            9: message("Moved to Tuesday", "Study group <group@example.org>", "",
                       html="<p>We moved to <b>Tuesday</b> 7 PM.</p><script>alert(1)</script>"),
        }
        for setting in (patch.dict("os.environ", {"LOCALAPPDATA": str(self.profile)}),
                        patch.object(mail, "VAULT", self.vault),
                        patch.object(imaplib, "IMAP4_SSL", FakeImap)):
            setting.start()
            self.addCleanup(setting.stop)


class Connect(MailCase):
    def test_connecting_checks_the_password_then_keeps_it_in_the_vault_not_a_file(self):
        account = mail.connect("icloud", ADDRESS, PASSWORD)
        self.assertEqual(account, {"kind": "icloud", "name": "iCloud", "auth": "password", "address": ADDRESS,
                                   "client_id": "", "connected": True})
        self.assertEqual(FakeImap.instances[0].host, "imap.mail.me.com")
        self.assertEqual(self.vault["Spectre Studio/mail/icloud"], (ADDRESS, PASSWORD))
        for saved in self.profile.rglob("*"):
            if saved.is_file():
                self.assertNotIn(PASSWORD.encode(), saved.read_bytes(), saved)
        self.assertEqual(mail.accounts()[0], account)   # steps 5 + 7 add Gmail and Hotmail after it

    def test_a_wrong_password_is_not_saved_and_says_which_password(self):
        FakeImap.password = "other"
        with self.assertRaisesRegex(mail.MailProblem, "app-specific password"):
            mail.connect("icloud", ADDRESS, PASSWORD)
        self.assertEqual(self.vault, {})
        self.assertEqual([account["connected"] for account in mail.accounts()], [False, False, False])

    def test_bad_input_is_refused_before_connecting(self):
        for kind, address, password in (("yahoo", ADDRESS, PASSWORD), ("icloud", "not an address", PASSWORD),
                                        ("icloud", ADDRESS, ""), ("icloud", ADDRESS, "x" * 300),
                                        ("icloud", ADDRESS + "\r\nX", PASSWORD)):
            with self.subTest(kind=kind, address=address), self.assertRaises(mail.MailProblem):
                mail.connect(kind, address, password)
        self.assertEqual(FakeImap.instances, [])

    def test_disconnecting_forgets_the_password(self):
        mail.connect("icloud", ADDRESS, PASSWORD)
        mail.disconnect("icloud")
        self.assertEqual(self.vault, {})
        self.assertFalse(mail.accounts()[0]["connected"])


class Read(MailCase):
    def test_recent_mail_is_read_without_changing_anything(self):
        mail.connect("icloud", ADDRESS, PASSWORD)
        found = mail.recent("icloud")
        self.assertEqual([m["subject"] for m in found], ["Moved to Tuesday", "STAT-1212: Lab 6 posted"])
        self.assertEqual(found[1]["sender"], "Prof. Rivera")
        self.assertIn("Lab 6 is due Friday", found[1]["text"])
        self.assertIn("We moved to Tuesday 7 PM.", found[0]["text"])
        self.assertNotIn("alert", found[0]["text"])
        session = FakeImap.instances[-1]
        self.assertIn(("select", "INBOX", True), session.commands)
        fetches = [c for c in session.commands if c[:2] == ("uid", "FETCH")]
        self.assertTrue(fetches and all("BODY.PEEK" in c[3] for c in fetches), fetches)
        self.assertFalse([c for c in session.commands if c[0] == "uid" and c[1] not in ("SEARCH", "FETCH")])
        self.assertEqual(session.commands[-1], ("logout",))

    def test_long_mail_is_cut_and_only_the_newest_are_read(self):
        FakeImap.mailbox = {n: message(f"Note {n}", "A <a@example>", "word " * 5000) for n in range(1, 40)}
        mail.connect("icloud", ADDRESS, PASSWORD)
        found = mail.recent("icloud")
        self.assertEqual(len(found), mail.RECENT)
        self.assertEqual(found[0]["subject"], "Note 39")
        self.assertLessEqual(len(found[0]["text"]), mail.TEXT_KEPT)

    def test_without_a_connection_it_says_so(self):
        with self.assertRaisesRegex(mail.MailProblem, "Connect"):
            mail.recent("icloud")

    def test_a_password_revoked_later_is_reported(self):
        mail.connect("icloud", ADDRESS, PASSWORD)
        FakeImap.password = "changed"
        with self.assertRaisesRegex(mail.MailProblem, "app-specific password"):
            mail.recent("icloud")


class Vault(unittest.TestCase):
    def test_the_windows_vault_is_used_by_default(self):
        self.assertIsInstance(mail.VAULT, mail.WindowsVault)


class Routes(RouteCase):
    def setUp(self):
        super().setUp()
        self.vault = FakeVault()
        FakeImap.instances, FakeImap.password = [], PASSWORD
        FakeImap.mailbox = {3: message("Hello", "A <a@example>", "Made-up text.")}
        for setting in (patch.dict("os.environ", {"LOCALAPPDATA": str(self.root / "local-app-data")}),
                        patch.object(mail, "VAULT", self.vault), patch.object(imaplib, "IMAP4_SSL", FakeImap)):
            setting.start()
            self.addCleanup(setting.stop)

    def test_connect_read_and_disconnect_through_the_page_routes(self):
        listed = self.post("/api/planner-accounts", {})
        self.assertEqual(listed["value"]["accounts"][0]["connected"], False)
        joined = self.post("/api/planner-account-connect", {"kind": "icloud", "address": ADDRESS, "password": PASSWORD})
        self.assertEqual(joined["status"], 200, joined)
        self.assertNotIn(PASSWORD, str(joined))
        read = self.post("/api/planner-mail", {"kind": "icloud"})
        self.assertEqual([m["subject"] for m in read["value"]["mail"]], ["Hello"])
        left = self.post("/api/planner-account-disconnect", {"kind": "icloud"})
        self.assertEqual(left["status"], 200, left)
        self.assertEqual(self.vault, {})

    def test_a_wrong_password_gets_a_message(self):
        sent = self.post("/api/planner-account-connect", {"kind": "icloud", "address": ADDRESS, "password": "nope"})
        self.assertEqual(sent["status"], 400, sent)
        self.assertIn("app-specific password", sent["value"]["error"])


if __name__ == "__main__":
    unittest.main()
