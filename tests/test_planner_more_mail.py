"""Planner steps 5 + 7 (user, 2026-12-14: "do gmail and hotmail in one step"): Gmail with an app password, and
Hotmail with a Microsoft sign-in in the browser (OAuth with PKCE), because Outlook.com no longer accepts passwords.

Read-only like iCloud. A fake Microsoft token server on 127.0.0.1 and a fake browser play the sign-in; FakeImap
plays the mail servers. Nothing here reaches Google or Microsoft.
"""
import base64
import hashlib
import imaplib
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

import mail
from test_planner_mail import PASSWORD, FakeImap, MailCase, message
from test_workspace_routes import RouteCase

GMAIL = "someone@gmail.example"
HOTMAIL = "someone@hotmail.example"
CLIENT = "0f1e2d3c-4b5a-6978-8a9b-0c1d2e3f4a5b"
LONG_REFRESH = "M.C5_BAY." + "r" * 3000   # longer than one Credential Manager entry holds


class FakeMicrosoft(BaseHTTPRequestHandler):
    """The token endpoint: swaps the code for tokens once it checks the PKCE verifier, and refreshes."""
    forms, challenge, refresh = [], None, LONG_REFRESH

    def log_message(self, *args):
        pass

    def answer(self, status, value):
        data = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        form = {key: values[0] for key, values in
                parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode()).items()}
        FakeMicrosoft.forms.append(form)
        if form.get("client_id") != CLIENT:
            return self.answer(400, {"error": "unauthorized_client"})
        if form.get("grant_type") == "authorization_code":
            verified = base64.urlsafe_b64encode(hashlib.sha256(form.get("code_verifier", "").encode()).digest())
            if form.get("code") != "good-code" or verified.rstrip(b"=").decode() != FakeMicrosoft.challenge:
                return self.answer(400, {"error": "invalid_grant"})
            return self.answer(200, {"access_token": "access-1", "refresh_token": FakeMicrosoft.refresh,
                                     "expires_in": 3600})
        if form.get("grant_type") == "refresh_token" and form.get("refresh_token") == FakeMicrosoft.refresh:
            FakeMicrosoft.refresh = "M.C5_BAY.rotated"
            return self.answer(200, {"access_token": "access-2", "refresh_token": FakeMicrosoft.refresh})
        return self.answer(400, {"error": "invalid_grant"})


class OAuthImap(FakeImap):
    """FakeImap that also takes XOAUTH2 with the access tokens the fake Microsoft gave out."""
    tokens = {"access-1", "access-2"}

    def authenticate(self, mechanism, reply):
        text = reply(b"").decode()
        self.commands.append(("authenticate", mechanism, text.split("\x01")[0]))
        user, bearer = text.split("\x01")[:2]
        if mechanism != "XOAUTH2" or bearer.removeprefix("auth=Bearer ") not in self.tokens:
            raise imaplib.IMAP4.error("AUTHENTICATE failed.")
        return "OK", [b"done"]


class Browser:
    """Plays the user signing in: Microsoft sends the browser back to the app with a code, or with an error."""

    def __init__(self, back=None):
        self.opened, self.back = [], back if back is not None else {"code": "good-code"}

    def __call__(self, url):
        self.opened.append(url)
        query = {key: values[0] for key, values in parse_qs(urlsplit(url).query).items()}
        FakeMicrosoft.challenge = query.get("code_challenge")
        if self.back == "nothing":
            return
        back = {"state": query["state"], **self.back}
        target = query["redirect_uri"] + "?" + "&".join(f"{key}={value}" for key, value in back.items())
        threading.Thread(target=lambda: urlopen(target, timeout=10).read(), daemon=True).start()


class MoreMailCase(MailCase):
    def setUp(self):
        super().setUp()
        FakeMicrosoft.forms, FakeMicrosoft.refresh = [], LONG_REFRESH
        server = ThreadingHTTPServer(("127.0.0.1", 0), FakeMicrosoft)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.browser = Browser()
        for setting in (patch.object(imaplib, "IMAP4_SSL", OAuthImap),
                        patch.dict(mail.MICROSOFT, {"token": f"http://127.0.0.1:{server.server_address[1]}/token"}),
                        patch.object(mail, "_open_browser", lambda url: self.browser(url)),
                        patch.object(mail, "SIGN_IN_WAIT", 5)):
            setting.start()
            self.addCleanup(setting.stop)
        OAuthImap.mailbox = FakeImap.mailbox

    def files(self):
        return b"".join(path.read_bytes() for path in self.profile.rglob("*") if path.is_file())


class Gmail(MoreMailCase):
    def test_gmail_connects_with_an_app_password_to_gmails_server(self):
        account = mail.connect("gmail", GMAIL, PASSWORD)
        self.assertEqual((account["name"], account["address"], account["connected"]), ("Gmail", GMAIL, True))
        self.assertEqual(OAuthImap.instances[-1].host, "imap.gmail.com")
        self.assertNotIn(PASSWORD.encode(), self.files())
        self.assertEqual([found["kind"] for found in mail.accounts()], ["icloud", "gmail", "hotmail"])

    def test_a_wrong_gmail_password_says_which_password(self):
        FakeImap.password = "other"
        with self.assertRaisesRegex(mail.MailProblem, "Gmail.*app password.*2-Step Verification"):
            mail.connect("gmail", GMAIL, PASSWORD)
        self.assertFalse(next(found for found in mail.accounts() if found["kind"] == "gmail")["connected"])


class HotmailSignIn(MoreMailCase):
    def test_signing_in_uses_the_browser_and_pkce_and_keeps_only_the_refresh_token(self):
        account = mail.connect("hotmail", HOTMAIL, client_id=CLIENT)
        self.assertEqual((account["name"], account["address"], account["connected"]), ("Hotmail", HOTMAIL, True))
        [url] = self.browser.opened
        query = {key: values[0] for key, values in parse_qs(urlsplit(url).query).items()}
        self.assertTrue(url.startswith("https://login.microsoftonline.com/consumers/oauth2/v2.0/authorize?"), url)
        self.assertEqual((query["client_id"], query["response_type"], query["code_challenge_method"], query["login_hint"]),
                         (CLIENT, "code", "S256", HOTMAIL))
        self.assertEqual(set(query["scope"].split()), {"offline_access", "https://outlook.office.com/IMAP.AccessAsUser.All"})
        self.assertRegex(query["redirect_uri"], r"^http://localhost:\d+/$")
        self.assertNotIn("code_verifier", url)                      # only its hash goes through the browser
        self.assertEqual(FakeMicrosoft.forms[0]["redirect_uri"], query["redirect_uri"])
        imap = OAuthImap.instances[-1]
        self.assertEqual((imap.host, imap.commands[0]), ("outlook.office365.com",
                                                         ("authenticate", "XOAUTH2", f"user={HOTMAIL}")))
        self.assertNotIn(b"M.C5_BAY", self.files())                 # the sign-in is in the vault, never a file
        self.assertIn(CLIENT.encode(), self.files())                # the app's public ID is a plain setting
        self.assertEqual(mail._secret("hotmail"), (HOTMAIL, LONG_REFRESH))

    def test_reading_refreshes_the_sign_in_and_keeps_microsofts_new_one(self):
        mail.connect("hotmail", HOTMAIL, client_id=CLIENT)
        found = mail.recent("hotmail")
        self.assertEqual([note["subject"] for note in found], ["Moved to Tuesday", "STAT-1212: Lab 6 posted"])
        self.assertEqual(FakeMicrosoft.forms[-1]["grant_type"], "refresh_token")
        self.assertEqual(mail._secret("hotmail"), (HOTMAIL, "M.C5_BAY.rotated"))
        self.assertFalse([name for name in self.vault if name.startswith("Spectre Studio/mail/hotmail/")])  # old parts gone
        commands = [command[0] for command in OAuthImap.instances[-1].commands]
        self.assertNotIn("login", commands)
        self.assertEqual(OAuthImap.instances[-1].commands[1], ("select", "INBOX", True))   # read-only

    def test_a_cancelled_or_forged_sign_in_saves_nothing(self):
        for back, words in (({"error": "access_denied"}, "cancelled"), ({"code": "stolen-code"}, "didn't accept")):
            with self.subTest(back=back):
                self.browser.back = back
                with self.assertRaisesRegex(mail.MailProblem, words):
                    mail.connect("hotmail", HOTMAIL, client_id=CLIENT)
                self.assertIsNone(mail._secret("hotmail"))
                self.assertFalse(next(found for found in mail.accounts() if found["kind"] == "hotmail")["connected"])

    def test_a_sign_in_that_never_finishes_stops(self):
        self.browser.back = "nothing"
        with patch.object(mail, "SIGN_IN_WAIT", 0.3), self.assertRaisesRegex(mail.MailProblem, "didn't finish"):
            mail.connect("hotmail", HOTMAIL, client_id=CLIENT)

    def test_the_client_id_is_checked_before_the_browser_opens(self):
        for client in (None, "", "not-an-id", CLIENT + "x"):
            with self.subTest(client=client), self.assertRaisesRegex(mail.MailProblem, "Client ID"):
                mail.connect("hotmail", HOTMAIL, client_id=client)
        self.assertEqual(self.browser.opened, [])

    def test_disconnecting_removes_every_part_of_the_sign_in(self):
        mail.connect("hotmail", HOTMAIL, client_id=CLIENT)
        mail.disconnect("hotmail")
        self.assertFalse([name for name in self.vault if "hotmail" in name])
        self.assertIsNone(mail._secret("hotmail"))


class Routes(RouteCase):
    def test_connect_passes_the_client_id(self):
        with patch.object(mail, "connect") as connect, patch.object(mail, "accounts", return_value=[]):
            sent = self.post("/api/planner-account-connect", {"kind": "hotmail", "address": HOTMAIL, "client_id": CLIENT})
        self.assertEqual(sent["status"], 200)
        connect.assert_called_once_with("hotmail", HOTMAIL, None, client_id=CLIENT)


if __name__ == "__main__":
    unittest.main()
