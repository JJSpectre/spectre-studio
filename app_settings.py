"""The Settings page's choices (user, 2026-12-25).

Kept in %LOCALAPPDATA%\\Spectre Studio\\settings, outside the project and Git, because the desktop window runs in
private mode and forgets browser storage. A missing or invalid choice falls back to the usual one.
"""
import json
import os
import re
import threading
from pathlib import Path

PAGES = ("dashboardPage", "librariesPage", "learnPage", "quizPage", "progressPage", "projectsPage", "plannerPage",
         "chatPage", "codePage", "chatsPage", "documentsPage", "enginePage", "settingsPage")
CHOICES = {"start": ("dashboard", "chat", "last"), "last_page": PAGES, "text": ("small", "normal", "large"),
           "calm": (False, True), "lesson_size": (3, 5), "quiz_size": (5, 10, 20),
           "quiz_level": ("easy", "medium", "hard"), "quiz_reveal": ("each", "end")}
DEFAULTS = {"start": "dashboard", "last_page": "dashboardPage", "scope": "", "text": "normal", "calm": False,
            "lesson_size": 5, "quiz_size": 10, "quiz_level": "medium", "quiz_reveal": "each"}
SCOPE = re.compile(r"(course|library):.{1,290}")   # empty means the one used last
LOCK = threading.Lock()   # held for each read-change-save


class SettingsProblem(ValueError):
    """A user-facing settings error."""


def _file():
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    if not local.is_absolute():
        raise SettingsProblem("Windows local app data is unavailable, so settings can't be saved.")
    return local / "Spectre Studio" / "settings" / "settings.json"


def _allowed(key, value):
    if key == "scope":
        return isinstance(value, str) and (not value or SCOPE.fullmatch(value) is not None)
    return any(value == choice and type(value) is type(choice) for choice in CHOICES.get(key, ()))


def load():
    """Every choice. damaged is True when the file is there but can't be read, so the page can say so."""
    try:
        saved = json.loads(_file().read_text(encoding="utf-8"))
    except (FileNotFoundError, SettingsProblem):
        return {**DEFAULTS, "damaged": False}
    except (OSError, ValueError):
        saved = None
    if not isinstance(saved, dict):
        return {**DEFAULTS, "damaged": True}
    return {**DEFAULTS, **{key: value for key, value in saved.items() if key in DEFAULTS and _allowed(key, value)},
            "damaged": False}


def save(changes):
    """Save some choices and return all of them. One that isn't offered is refused, and then nothing is saved."""
    if not all(key in DEFAULTS and _allowed(key, value) for key, value in changes.items()):
        raise SettingsProblem("That setting isn't one of the choices. Nothing was changed.")
    with LOCK:
        settings = {**load(), **changes}
        del settings["damaged"]
        path = _file()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            draft = path.with_suffix(".tmp")
            draft.write_text(json.dumps(settings, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(draft, path)
        except OSError:
            raise SettingsProblem("The setting couldn't be saved.") from None
    return load()
