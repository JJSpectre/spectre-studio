"""The Learn page (user, 2026-12-25): short lessons written from your notes, one step at a time.

Kept in %LOCALAPPDATA%\\Spectre Studio\\lessons, outside the project and Git, like the quizzes. A paragraph is kept
only if the words it quotes really are in a passage the model was given. That shows where it comes from; it doesn't
prove the explanation right.
"""
import json
import os
import re
import sqlite3
import uuid
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path

from quiz import _line, _objects, _quoted, _same

SIZES = (3, 5)
LIMITS = {"text": 1500, "quote": 400, "label": 60, "title": 90, "key": 500, "example": 1000, "mistake": 500}   # characters
FLOW = range(3, 7)                          # labels a diagram can have
NUMBERED = re.compile(r"^(?:step\s*)?\d+\s*[.):\-–]\s*", re.I)   # the page numbers the steps itself


class LessonProblem(ValueError):
    """A user-facing lesson storage or validation error."""


# --- What the model writes -------------------------------------------------------------------------------------

def _cited(quote, passages):
    """The quote in the notes' own words and the passage it's in, or None."""
    for metadata, text in passages:
        if found := _quoted(_line(quote, LIMITS["quote"]), text):
            return {"quote": found, "source": {"name": metadata["source"], **{
                key: metadata[key] for key in ("page_start", "page_end") if key in metadata}}}
    return None


def read_step(reply, passages):
    """One step from a model's reply, with the paragraphs whose quotes check out. None if there are none."""
    for item in _objects(reply):
        parts = []
        for part in item["parts"] if isinstance(item.get("parts"), list) else ():
            text = _line(part.get("text"), LIMITS["text"]) if isinstance(part, dict) else ""
            if text and (cited := _cited(part.get("quote"), passages)):
                parts.append({"text": text, **cited})
        if parts:
            flow = item["flow"] if isinstance(item.get("flow"), list) else []
            flow = [_line(label, LIMITS["label"]) for label in flow]
            return {"parts": parts[:4], "flow": flow if len(flow) in FLOW and all(flow) else [],
                    **{key: _line(item.get(key), LIMITS[key]) for key in ("key", "example", "mistake")}}
    return None


def read_plan(reply, size):
    """The titles of a lesson's steps, or None if there aren't enough different ones."""
    for item in _objects(reply):
        plan = item.get("plan")
        if isinstance(plan, list) and len(plan) >= size:
            titles = [NUMBERED.sub("", _line(title, LIMITS["title"])) for title in plan[:size]]
            if all(titles) and len({_same(title) for title in titles}) == size:
                return titles
    return None


# --- Saved lessons ---------------------------------------------------------------------------------------------

def _file():
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    if not local.is_absolute():
        raise LessonProblem("Windows local app data is unavailable, so lessons can't be saved.")
    return local / "Spectre Studio" / "lessons" / "lessons.sqlite3"


@contextmanager
def _store():
    path = _file()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db, db:
            db.row_factory = sqlite3.Row
            # info: what was asked for and which model wrote it. steps: title, content (null until written) and read.
            db.execute("CREATE TABLE IF NOT EXISTS lessons (id TEXT PRIMARY KEY, info TEXT NOT NULL, "
                       "steps TEXT NOT NULL, created TEXT NOT NULL)")
            yield db
    except (OSError, sqlite3.Error):
        raise LessonProblem("The lesson storage couldn't be accessed.") from None


def _find(db, lesson_id):
    row = db.execute("SELECT * FROM lessons WHERE id = ?", (lesson_id,)).fetchone()
    if row is None:
        raise LessonProblem("That lesson isn't saved on this PC anymore.")
    return json.loads(row["info"]), json.loads(row["steps"])


def _known(lesson_id):
    if not isinstance(lesson_id, str) or not _file().is_file():
        raise LessonProblem("That lesson isn't saved on this PC anymore.")


def _change(lesson_id, change):
    """Change a saved lesson's steps and return it as the page shows it."""
    _known(lesson_id)
    with _store() as db:
        info, steps = _find(db, lesson_id)
        change(steps)
        db.execute("UPDATE lessons SET steps = ? WHERE id = ?", (json.dumps(steps), lesson_id))
        return _view(lesson_id, info, steps)


def _view(lesson_id, info, steps):
    return {"id": lesson_id, **info, "steps": [
        {"title": step["title"], "read": step["read"], "ready": step["content"] is not None, **(step["content"] or {})}
        for step in steps]}


def create(info, plan, first):
    """Save a new lesson with its first step."""
    lesson_id = uuid.uuid4().hex
    steps = [{"title": title, "content": None if number else first, "read": False} for number, title in enumerate(plan)]
    with _store() as db:
        db.execute("INSERT INTO lessons (id, info, steps, created) VALUES (?, ?, ?, ?)",
                   (lesson_id, json.dumps(info), json.dumps(steps), datetime.now().isoformat(timespec="microseconds")))
    return _view(lesson_id, info, steps)


def lessons():
    """Every saved lesson, newest first. Reading never creates the store."""
    if not _file().is_file():
        return []
    with _store() as db:
        listed = []
        for row in db.execute("SELECT * FROM lessons ORDER BY created DESC, rowid DESC"):
            info, steps = json.loads(row["info"]), json.loads(row["steps"])
            listed.append({"id": row["id"], "title": info["title"], "label": info["label"], "steps": len(steps),
                           "read": sum(step["read"] for step in steps)})
        return listed


def lesson(lesson_id):
    _known(lesson_id)
    with _store() as db:
        return _view(lesson_id, *_find(db, lesson_id))


def add_step(lesson_id, number, content):
    """Save a step that was just written."""
    def change(steps):
        steps[number]["content"] = content
    return _change(lesson_id, change)


def delete(ids):
    """Delete the chosen lessons for good. Ones already gone are skipped."""
    if not isinstance(ids, list) or not ids or not all(isinstance(item, str) for item in ids):
        raise LessonProblem("Choose what to delete first.")
    if _file().is_file():
        with _store() as db:
            db.executemany("DELETE FROM lessons WHERE id = ?", [(item,) for item in ids])


def _step(steps, number):
    if type(number) is not int or not 0 <= number < len(steps) or steps[number]["content"] is None:
        raise LessonProblem("That step isn't written yet.")
    return steps[number]


def read(lesson_id, number):
    """Mark a step as read."""
    def change(steps):
        _step(steps, number)["read"] = True
    return _change(lesson_id, change)


def cited(lesson_id, number, part):
    """The saved source of one paragraph."""
    _known(lesson_id)
    with _store() as db:
        parts = _step(_find(db, lesson_id)[1], number)["content"]["parts"]
    if type(part) is not int or not 0 <= part < len(parts):
        raise LessonProblem("That paragraph isn't in this lesson.")
    return parts[part]["source"]
