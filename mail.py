"""Planner step 2 (user, 2026-12-14): read mail, read-only, from the user's own accounts. iCloud first.

The mailbox is opened read-only and messages are fetched with BODY.PEEK, so nothing is marked read, moved,
sent or deleted. The app-specific password lives in Windows Credential Manager, never in a file or a reply.
Which address is connected is kept in %LOCALAPPDATA%\\Spectre Studio\\planner\\accounts.json.
Mail text is untrusted: it's only ever shown as text, or later handed to the model as data.
"""
import base64
import ctypes
import email
import email.policy
import hashlib
import imaplib
import json
import os
import re
import secrets
import ssl
import threading
import webbrowser
from email.utils import parseaddr, parsedate_to_datetime
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen

# Steps 5 + 7 (2026-12-14): Gmail takes an app password like iCloud. Outlook.com no longer takes any password for
# mail apps, so Hotmail signs in with Microsoft in the browser (OAuth with PKCE) through the user's own free app
# registration; its Client ID is public and kept in accounts.json, the sign-in it gives is kept in the vault.
SERVERS = {"icloud": {"name": "iCloud", "host": "imap.mail.me.com", "port": 993, "auth": "password",
                      "password": "Use an app-specific password from account.apple.com, not your Apple Account password."},
           "gmail": {"name": "Gmail", "host": "imap.gmail.com", "port": 993, "auth": "password",
                     "password": "Use a Gmail app password from myaccount.google.com, under Security › App passwords "
                                 "(it needs 2-Step Verification), not your Google password."},
           "hotmail": {"name": "Hotmail", "host": "outlook.office365.com", "port": 993, "auth": "microsoft",
                       "password": "Connect Hotmail again to sign in with Microsoft."}}
MICROSOFT = {"authorize": "https://login.microsoftonline.com/consumers/oauth2/v2.0/authorize",
             "token": "https://login.microsoftonline.com/consumers/oauth2/v2.0/token",
             "scope": "offline_access https://outlook.office.com/IMAP.AccessAsUser.All"}
CLIENT_ID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
SIGN_IN_WAIT = 300   # seconds to wait for the Microsoft sign-in in the browser
SECRET_PART = 900    # characters per Credential Manager entry; a Microsoft sign-in can be longer than one holds
RECENT = 25          # newest messages read per check
TEXT_KEPT = 4000     # characters of each message kept
FETCH_BYTES = 65536  # bytes of each message downloaded
ADDRESS = re.compile(r"[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{2,63}")


class MailProblem(ValueError):
    """A user-facing mail error."""


class WindowsVault:
    """Generic credentials in Windows Credential Manager, for the current Windows user."""

    class _Credential(ctypes.Structure):
        _fields_ = [("Flags", ctypes.c_uint32), ("Type", ctypes.c_uint32), ("TargetName", ctypes.c_wchar_p),
                    ("Comment", ctypes.c_wchar_p), ("LastWritten", ctypes.c_uint64),
                    ("CredentialBlobSize", ctypes.c_uint32), ("CredentialBlob", ctypes.POINTER(ctypes.c_char)),
                    ("Persist", ctypes.c_uint32), ("AttributeCount", ctypes.c_uint32), ("Attributes", ctypes.c_void_p),
                    ("TargetAlias", ctypes.c_wchar_p), ("UserName", ctypes.c_wchar_p)]

    GENERIC, LOCAL_MACHINE = 1, 2

    def _api(self):
        try:
            return ctypes.WinDLL("advapi32", use_last_error=True)
        except (OSError, AttributeError):
            raise MailProblem("Windows Credential Manager is unavailable, so passwords can't be kept safely.") from None

    def save(self, target, user, secret):
        blob = secret.encode("utf-16-le")
        credential = self._Credential(Type=self.GENERIC, TargetName=target, UserName=user, Persist=self.LOCAL_MACHINE,
                                      CredentialBlobSize=len(blob),
                                      CredentialBlob=ctypes.cast(ctypes.create_string_buffer(blob, len(blob)),
                                                                 ctypes.POINTER(ctypes.c_char)))
        if not self._api().CredWriteW(ctypes.byref(credential), 0):
            raise MailProblem("The password couldn't be saved in Windows Credential Manager.")

    def load(self, target):
        api, found = self._api(), ctypes.POINTER(self._Credential)()
        if not api.CredReadW(target, self.GENERIC, 0, ctypes.byref(found)):
            return None
        try:
            item = found.contents
            secret = ctypes.string_at(item.CredentialBlob, item.CredentialBlobSize).decode("utf-16-le")
            return item.UserName, secret
        finally:
            api.CredFree(found)

    def delete(self, target):
        self._api().CredDeleteW(target, self.GENERIC, 0)


VAULT = WindowsVault()


def _target(kind):
    return f"Spectre Studio/mail/{kind}"


def _secret(kind):
    """(address, secret) from the vault, joining the parts a long secret was split into, or None."""
    first = VAULT.load(_target(kind))
    if first is None:
        return None
    user, secret, number = first[0], first[1], 2
    while (more := VAULT.load(f"{_target(kind)}/{number}")) is not None:
        secret, number = secret + more[1], number + 1
    return user, secret


def _forget_secret(kind):
    VAULT.delete(_target(kind))
    number = 2
    while VAULT.load(f"{_target(kind)}/{number}") is not None:
        VAULT.delete(f"{_target(kind)}/{number}")
        number += 1


def _keep_secret(kind, user, secret):
    _forget_secret(kind)
    parts = [secret[start:start + SECRET_PART] for start in range(0, len(secret), SECRET_PART)] or [""]
    for number, part in enumerate(parts, 1):
        VAULT.save(_target(kind) if number == 1 else f"{_target(kind)}/{number}", user, part)


def _accounts_file():
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    if not local.is_absolute():
        raise MailProblem("Windows local app data is unavailable. Mail is unavailable.")
    return local / "Spectre Studio" / "planner" / "accounts.json"


def _saved():
    try:
        saved = json.loads(_accounts_file().read_text(encoding="utf-8"))
        return saved if isinstance(saved, dict) else {}
    except (OSError, ValueError):
        return {}


def _keep(saved):
    path = _accounts_file()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(saved, indent=2), encoding="utf-8")
    except OSError:
        raise MailProblem("The Planner's account list couldn't be saved.") from None


def _server(kind):
    if kind not in SERVERS:
        raise MailProblem("Choose a mail account to connect.")
    return SERVERS[kind]


def accounts():
    """Each supported account: its address and whether its password is in the vault. Never the password."""
    saved = _saved()
    return [{"kind": kind, "name": server["name"], "auth": server["auth"],
             "address": saved.get(kind, {}).get("address", ""), "client_id": saved.get(kind, {}).get("client_id", ""),
             "connected": kind in saved and VAULT.load(_target(kind)) is not None}
            for kind, server in SERVERS.items()]


def _open_browser(url):
    if not webbrowser.open(url):
        raise MailProblem("Couldn't open your browser for the Microsoft sign-in.")


def _token_request(form):
    """One call to Microsoft's token endpoint. Returns its JSON. Tokens are never printed or logged."""
    request = Request(MICROSOFT["token"], data=urlencode(form).encode("ascii"), method="POST",
                      headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urlopen(request, timeout=30) as answer:
            value = json.loads(answer.read(200_000))
    except HTTPError:
        raise MailProblem("Microsoft didn't accept the sign-in. Connect Hotmail again, and check the Client ID "
                          "from your app registration.") from None
    except (URLError, OSError, ValueError):
        raise MailProblem("Couldn't reach the Microsoft sign-in. Check the internet connection.") from None
    if not isinstance(value, dict) or not isinstance(value.get("access_token"), str):
        raise MailProblem("Microsoft didn't give Spectre Studio access to your mail. Connect Hotmail again.")
    return value


def _sign_in(client_id, address):
    """Microsoft's sign-in in the user's own browser, answered on this PC only. PKCE: only a hash of the secret
    verifier goes through the browser. Returns Microsoft's tokens."""
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode()
    state, back, done = secrets.token_urlsafe(24), {}, threading.Event()

    class Back(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            query = {key: values[0] for key, values in parse_qs(urlsplit(self.path).query).items()}
            if query.get("state") == state and not done.is_set():
                back.update(query)
                done.set()
                text = ("Signed in. You can close this tab and go back to Spectre Studio." if "code" in query
                        else "The sign-in didn't finish. You can close this tab.")
            else:
                text = "Spectre Studio isn't waiting for this sign-in."
            data = text.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    server = HTTPServer(("127.0.0.1", 0), Back)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    redirect = f"http://localhost:{server.server_address[1]}/"
    try:
        _open_browser(MICROSOFT["authorize"] + "?" + urlencode({
            "client_id": client_id, "response_type": "code", "redirect_uri": redirect, "response_mode": "query",
            "scope": MICROSOFT["scope"], "state": state, "code_challenge": challenge,
            "code_challenge_method": "S256", "login_hint": address, "prompt": "select_account"}))
        if not done.wait(SIGN_IN_WAIT):
            raise MailProblem("The Microsoft sign-in didn't finish in time. Click Connect to try again.")
    finally:
        server.shutdown()
        server.server_close()
    if "code" not in back:
        raise MailProblem("The Microsoft sign-in was cancelled, so Hotmail isn't connected.")
    return _token_request({"client_id": client_id, "grant_type": "authorization_code", "code": back["code"],
                           "redirect_uri": redirect, "code_verifier": verifier, "scope": MICROSOFT["scope"]})


def _access(kind, address, refresh):
    """A fresh access token from the kept sign-in, keeping the new sign-in Microsoft gives back."""
    tokens = _token_request({"client_id": _saved().get(kind, {}).get("client_id", ""), "grant_type": "refresh_token",
                             "refresh_token": refresh, "scope": MICROSOFT["scope"]})
    if isinstance(tokens.get("refresh_token"), str) and tokens["refresh_token"] != refresh:
        _keep_secret(kind, address, tokens["refresh_token"])
    return tokens["access_token"]


def _session(kind, address, password=None, token=None):
    """A signed-in IMAP session: with the password, or with a Microsoft access token (XOAUTH2)."""
    server = _server(kind)
    try:
        session = imaplib.IMAP4_SSL(server["host"], server["port"], ssl_context=ssl.create_default_context(),
                                    timeout=30)
    except (OSError, imaplib.IMAP4.error):
        raise MailProblem(f"Couldn't reach {server['name']} mail. Check the internet connection.") from None
    try:
        if token is not None:
            session.authenticate("XOAUTH2", lambda _: f"user={address}\x01auth=Bearer {token}\x01\x01".encode())
        else:
            session.login(address, password)
    except imaplib.IMAP4.error:
        try:
            session.logout()
        except (OSError, imaplib.IMAP4.error):
            pass
        raise MailProblem(f"{server['name']} didn't accept the sign-in. {server['password']}") from None
    return session


def connect(kind, address, password=None, client_id=None):
    """Check the address and password (or Microsoft sign-in) by signing in, then keep it in the vault."""
    server = _server(kind)
    if not isinstance(address, str) or not ADDRESS.fullmatch(address.strip()):
        raise MailProblem(f"Enter your {server['name']} email address.")
    address, saved = address.strip(), _saved()
    if server["auth"] == "microsoft":
        if not isinstance(client_id, str) or not CLIENT_ID.fullmatch(client_id.strip()):
            raise MailProblem("Paste the Client ID (Application ID) from your Microsoft app registration.")
        client_id = client_id.strip()
        tokens = _sign_in(client_id, address)
        if not isinstance(tokens.get("refresh_token"), str):
            raise MailProblem("Microsoft didn't let Spectre Studio stay signed in. Connect Hotmail again.")
        _session(kind, address, token=tokens["access_token"]).logout()
        _keep_secret(kind, address, tokens["refresh_token"])
        saved[kind] = {"address": address, "client_id": client_id}
    else:
        if not isinstance(password, str) or not 1 <= len(password) <= 256 or not password.isprintable():
            raise MailProblem(server["password"])
        _session(kind, address, password).logout()
        _keep_secret(kind, address, password)
        saved[kind] = {"address": address}
    _keep(saved)
    return next(account for account in accounts() if account["kind"] == kind)


def disconnect(kind):
    _server(kind)
    _forget_secret(kind)
    saved = _saved()
    saved.pop(kind, None)
    _keep(saved)


class _Text(HTMLParser):
    """The visible text of an HTML message, without scripts or styles."""

    def __init__(self):
        super().__init__()
        self.parts, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        self.skip += tag in ("script", "style")
        if tag in ("p", "br", "div", "li", "tr"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        self.skip -= tag in ("script", "style") and self.skip > 0

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def _body(note):
    """The message's plain text, or its HTML's visible text when the plain part is missing or empty."""
    for kind in ("plain", "html"):
        part = note.get_body(preferencelist=(kind,))
        if part is None:
            continue
        try:
            text = part.get_content()
        except (LookupError, ValueError):
            continue
        if kind == "html":
            parser = _Text()
            parser.feed(text)
            text = "".join(parser.parts)
        text = re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n\n", text)).strip()
        if text:
            return text[:TEXT_KEPT]
    return ""


def recent(kind):
    """The newest messages in the inbox, newest first: who, subject, when and the start of the text."""
    server = _server(kind)
    saved = _secret(kind)
    if kind not in _saved() or saved is None:
        raise MailProblem(f"Connect {server['name']} mail first.")
    if server["auth"] == "microsoft":
        session = _session(kind, saved[0], token=_access(kind, *saved))
    else:
        session = _session(kind, *saved)
    found = []
    try:
        session.select("INBOX", readonly=True)
        status, data = session.uid("SEARCH", None, "ALL")
        uids = data[0].split()[-RECENT:] if status == "OK" and data and data[0] else []
        for uid in reversed(uids):
            status, data = session.uid("FETCH", uid.decode(), f"(BODY.PEEK[]<0.{FETCH_BYTES}>)")
            raw = next((item[1] for item in data or () if isinstance(item, tuple)), None)
            if status != "OK" or raw is None:
                continue
            note = email.message_from_bytes(raw, policy=email.policy.default)
            name, address = parseaddr(str(note.get("From", "")))
            try:
                when = parsedate_to_datetime(str(note.get("Date"))).isoformat()
            except (TypeError, ValueError):
                when = ""
            found.append({"uid": int(uid), "sender": name or address, "subject": str(note.get("Subject", "")),
                          "date": when, "text": _body(note)})
    except (OSError, imaplib.IMAP4.error):
        raise MailProblem(f"Reading {server['name']} mail stopped part-way. Try again.") from None
    finally:
        try:
            session.logout()
        except (OSError, imaplib.IMAP4.error):
            pass
    return found
