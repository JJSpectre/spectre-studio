"""Planner step 2 (user, 2026-12-14): read mail, read-only, from the user's own accounts. iCloud first.

The mailbox is opened read-only and messages are fetched with BODY.PEEK, so nothing is marked read, moved,
sent or deleted. The app-specific password lives in Windows Credential Manager, never in a file or a reply.
Which address is connected is kept in %LOCALAPPDATA%\\Spectre Studio\\planner\\accounts.json.
Mail text is untrusted: it's only ever shown as text, or later handed to the model as data.
"""
import ctypes
import email
import email.policy
import imaplib
import json
import os
import re
import ssl
from email.utils import parseaddr, parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path

# Only iCloud for now. Gmail and Hotmail come in later steps.
SERVERS = {"icloud": {"name": "iCloud", "host": "imap.mail.me.com", "port": 993,
                      "password": "Use an app-specific password from account.apple.com, not your Apple Account password."}}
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
    return [{"kind": kind, "name": server["name"], "address": saved.get(kind, {}).get("address", ""),
             "connected": kind in saved and VAULT.load(_target(kind)) is not None}
            for kind, server in SERVERS.items()]


def _session(kind, address, password):
    server = _server(kind)
    try:
        session = imaplib.IMAP4_SSL(server["host"], server["port"], ssl_context=ssl.create_default_context(),
                                    timeout=30)
    except (OSError, imaplib.IMAP4.error):
        raise MailProblem(f"Couldn't reach {server['name']} mail. Check the internet connection.") from None
    try:
        session.login(address, password)
    except imaplib.IMAP4.error:
        try:
            session.logout()
        except (OSError, imaplib.IMAP4.error):
            pass
        raise MailProblem(f"{server['name']} didn't accept the sign-in. {server['password']}") from None
    return session


def connect(kind, address, password):
    """Check the address and password by signing in, then keep the password in the vault."""
    server = _server(kind)
    if not isinstance(address, str) or not ADDRESS.fullmatch(address.strip()):
        raise MailProblem(f"Enter your {server['name']} email address.")
    if not isinstance(password, str) or not 1 <= len(password) <= 256 or not password.isprintable():
        raise MailProblem(server["password"])
    address = address.strip()
    _session(kind, address, password).logout()
    VAULT.save(_target(kind), address, password)
    saved = _saved()
    saved[kind] = {"address": address}
    _keep(saved)
    return next(account for account in accounts() if account["kind"] == kind)


def disconnect(kind):
    _server(kind)
    VAULT.delete(_target(kind))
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
    saved = VAULT.load(_target(kind))
    if kind not in _saved() or saved is None:
        raise MailProblem(f"Connect {server['name']} mail first.")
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
