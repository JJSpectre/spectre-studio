"""Web search through SearXNG running on this PC.

Only the search phrase is sent, and only to SearXNG on 127.0.0.1. SearXNG then asks the
public search engines. Settings live in the current Windows user's local app data.
"""
import json
import os
import socket
import tempfile
import threading
from contextlib import suppress
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import ProxyHandler, build_opener

SEARXNG_URL = "http://127.0.0.1:8888"
MAX_PHRASE = 200
MAX_RESULTS = 5
MAX_TITLE = 200
MAX_SNIPPET = 600
MAX_REPLY = 2 * 1024 * 1024
STATUS_TIMEOUT = 2
SEARCH_TIMEOUT = 15
# Always on (user, 2026-12-14): the model decides when a question needs the web, and nothing asks first.
DEFAULTS = {"allowed": True, "ask_first": False}
# A damaged settings file may have said "off", so it never turns web search on.
DAMAGED = {"allowed": False, "ask_first": True}

_LOCK = threading.RLock()
# An empty ProxyHandler: a system proxy must never see the phrase or relay it.
_OPENER = build_opener(ProxyHandler({}))


class WebSearchProblem(Exception):
    """A plain-language reason web search can't run."""


def profile_folder():
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    if not local.is_absolute():
        raise WebSearchProblem("Windows local app data is unavailable. Web search settings are unavailable.")
    return local / "Spectre Studio" / "web-search"


def load_settings(folder):
    """Saved settings; the defaults (on, no asking) when none are saved; off when the file is damaged."""
    path = Path(folder) / "settings.json"
    with _LOCK:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return _validate_settings(data)
        except FileNotFoundError:
            return dict(DEFAULTS)
        except (OSError, ValueError, WebSearchProblem):
            return dict(DAMAGED)


def _validate_settings(data):
    if not isinstance(data, dict) or set(data) != set(DEFAULTS) or not all(
            isinstance(data[key], bool) for key in DEFAULTS):
        raise WebSearchProblem("Web search settings must say whether search is allowed and whether to ask first.")
    return {key: data[key] for key in DEFAULTS}


def save_settings(folder, data):
    settings = _validate_settings(data)
    folder = Path(folder)
    with _LOCK:
        temporary = None
        try:
            folder.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=folder, prefix=".settings-",
                                             suffix=".tmp", delete=False) as output:
                temporary = Path(output.name)
                json.dump(settings, output)
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, folder / "settings.json")
            temporary = None
        except OSError:
            raise WebSearchProblem("Web search settings couldn't be saved.") from None
        finally:
            if temporary is not None:
                with suppress(OSError):
                    temporary.unlink()
    return settings


def _local_base(base):
    """Accept only http://127.0.0.1:<port> with no path, so nothing else is ever contacted."""
    parts = urlsplit(base) if isinstance(base, str) else None
    try:
        port = parts.port if parts else None
    except ValueError:
        port = None
    if (parts is None or parts.scheme != "http" or parts.hostname != "127.0.0.1" or port is None
            or parts.path not in ("", "/") or parts.query or parts.fragment or parts.username):
        raise WebSearchProblem("Web search only talks to SearXNG on this PC (127.0.0.1).")
    return f"http://127.0.0.1:{port}"


def _get(url, timeout):
    try:
        with _OPENER.open(url, timeout=timeout) as response:
            return response.read(MAX_REPLY + 1)
    except HTTPError as error:
        if error.code == 403:
            raise WebSearchProblem("SearXNG refused to send JSON results. "
                                   "Turn on the json format in its settings.") from None
        raise WebSearchProblem(f"SearXNG answered with an error ({error.code}).") from None
    except (TimeoutError, socket.timeout):
        raise WebSearchProblem("SearXNG didn’t answer in time.") from None
    except URLError as error:
        if isinstance(error.reason, (TimeoutError, socket.timeout)):
            raise WebSearchProblem("SearXNG didn’t answer in time.") from None
        raise WebSearchProblem("SearXNG isn’t running.") from None
    except (ConnectionError, OSError):
        raise WebSearchProblem("SearXNG isn’t running.") from None


def status(base=SEARXNG_URL):
    """'running' when SearXNG answers its health check, else 'stopped'."""
    base = _local_base(base)
    try:
        _get(base + "/healthz", STATUS_TIMEOUT)
    except WebSearchProblem:
        return "stopped"
    return "running"


def clean_phrase(phrase):
    if not isinstance(phrase, str):
        raise WebSearchProblem("Enter a search phrase.")
    if any(ord(character) < 32 or ord(character) == 127 for character in phrase):
        raise WebSearchProblem("A search phrase must be one line of text.")
    phrase = " ".join(phrase.split())
    if not 1 <= len(phrase) <= MAX_PHRASE:
        raise WebSearchProblem(f"Enter a search phrase of up to {MAX_PHRASE} characters.")
    return phrase


def _text(value, limit):
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


def search(phrase, base=SEARXNG_URL):
    """Search the web through SearXNG. Returns the phrase, up to MAX_RESULTS results and the engines."""
    base = _local_base(base)
    phrase = clean_phrase(phrase)
    raw = _get(base + "/search?" + urlencode({"q": phrase, "format": "json"}), SEARCH_TIMEOUT)
    try:
        if len(raw) > MAX_REPLY:
            raise ValueError
        data = json.loads(raw.decode("utf-8"))
        rows = data["results"]
        if not isinstance(rows, list):
            raise ValueError
    except (UnicodeError, ValueError, TypeError, KeyError):
        raise WebSearchProblem("SearXNG sent a reply that couldn’t be read.") from None

    results, seen, engines = [], set(), set()
    for row in rows:
        if len(results) >= MAX_RESULTS:
            break
        if not isinstance(row, dict) or not isinstance(row.get("url"), str):
            continue
        url = row["url"].strip()
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.netloc or len(url) > 2000 or url in seen:
            continue
        seen.add(url)
        results.append({"title": _text(row.get("title"), MAX_TITLE) or url[:MAX_TITLE], "url": url,
                        "snippet": _text(row.get("content"), MAX_SNIPPET)})
        found_by = row.get("engines")
        if isinstance(found_by, list):
            engines.update(name for name in found_by if isinstance(name, str))

    unresponsive = []
    for entry in data.get("unresponsive_engines") or []:
        name = entry[0] if isinstance(entry, list) and entry else entry
        if isinstance(name, str) and name not in unresponsive:
            unresponsive.append(name)
    return {"phrase": phrase, "results": results, "engines": sorted(engines), "unresponsive": unresponsive}
