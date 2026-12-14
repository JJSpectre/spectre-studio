"""Learning from your ratings (user, 2026-12-14): thumbs up and down on answers, for the current Windows user.

Kept in %LOCALAPPDATA%\\Spectre Studio\\feedback, outside the project and Git, like the Planner. Each rating keeps
the question, the answer, which model gave it and for which role, so the Engine page can show what you liked and a
later step can export the examples for training. Nothing here reorders models: the Engine page only suggests.
"""
import json
import os
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timedelta
from pathlib import Path

ROLES = ("chat", "image", "code", "hard")           # the roles that answer questions (not the Planner)
PAGES = ("chat", "general", "projects", "code")
REASONS = ("Wrong", "Not from my notes", "Too long", "Missed the question")
MAX_TEXT = 200_000                                   # characters of a question or an answer
WINDOW = timedelta(days=30)                          # the Engine page's scores count the last 30 days
MIN_RATINGS = 10                                     # ratings for a role before anything is suggested
MIN_PER_MODEL = 5                                    # ratings each of the two models needs to be compared
MARGIN = 20                                          # points better (of 100) that "clearly better" means
AGAIN_AFTER = 10                                     # "Not now" hides a suggestion until this many more ratings


class FeedbackProblem(ValueError):
    """A user-facing ratings storage or validation error."""


def _file():
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    if not local.is_absolute():
        raise FeedbackProblem("Windows local app data is unavailable, so ratings can't be saved.")
    return local / "Spectre Studio" / "feedback" / "ratings.sqlite3"


def _saved():
    """Whether any rating was ever saved. Reading never creates the store."""
    return _file().is_file()


@contextmanager
def _store():
    path = _file()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db, db:
            db.row_factory = sqlite3.Row
            # key: the page's id for one answer, so rating it again replaces the rating.
            db.execute("CREATE TABLE IF NOT EXISTS ratings (key TEXT PRIMARY KEY, model TEXT NOT NULL, "
                       "name TEXT NOT NULL, role TEXT NOT NULL, page TEXT NOT NULL, question TEXT NOT NULL, "
                       "answer TEXT NOT NULL, good INTEGER NOT NULL, reason TEXT, created TEXT NOT NULL)")
            # "Not now": the role's rating count when it was pressed.
            db.execute("CREATE TABLE IF NOT EXISTS not_now (role TEXT PRIMARY KEY, at_count INTEGER NOT NULL)")
            yield db
    except (OSError, sqlite3.Error):
        raise FeedbackProblem("The ratings storage couldn't be accessed.") from None


def _text(value, what, limit=MAX_TEXT, empty=True):
    if not isinstance(value, str) or len(value) > limit or (not empty and not value.strip()):
        raise FeedbackProblem(f"This answer can't be rated: its {what} is missing or too long.")
    return value


def rate(data, now=None):
    """Save, replace or (rating None) take back the rating of one answer. Returns what is saved now."""
    key = data.get("key")
    _text(key, "id", 100, empty=False)
    choice = data.get("rating")
    if choice not in ("good", "bad", None):
        raise FeedbackProblem("Rate an answer good or bad.")
    if choice is None:
        with _store() as db:
            db.execute("DELETE FROM ratings WHERE key = ?", (key,))
        return {"rating": None, "reason": None}
    role, page, reason = data.get("role"), data.get("page"), data.get("reason")
    if role not in ROLES:
        raise FeedbackProblem("This answer can't be rated: it doesn't say which role answered.")
    if page not in PAGES:
        raise FeedbackProblem("This answer can't be rated: it doesn't say which page it's on.")
    model = _text(data.get("model"), "model", 300, empty=False)
    name = _text(data.get("name") or model, "model name", 300, empty=False)
    question, answer = _text(data.get("question"), "question"), _text(data.get("answer"), "answer")
    if reason is not None and reason not in REASONS:
        raise FeedbackProblem("Pick one of the reasons shown.")
    if choice == "good":
        reason = None   # a reason only explains a thumbs down
    created = (now or datetime.now()).isoformat(timespec="seconds")
    with _store() as db:
        db.execute("INSERT INTO ratings (key, model, name, role, page, question, answer, good, reason, created) "
                   "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(key) DO UPDATE SET good = excluded.good, "
                   "reason = excluded.reason, created = excluded.created",
                   (key, model, name, role, page, question, answer, int(choice == "good"), reason, created))
    return {"rating": choice, "reason": reason}


def _score(good, total):
    return round(100 * good / total) if total else 0


def summary(preferred, now=None):
    """Totals, and for each rated role the last 30 days by model and any model worth moving to first.

    preferred is the Engine's preferred order for each role. A suggestion needs MIN_RATINGS for the role, at
    least MIN_PER_MODEL each for the role's first model and another model in its preferred order, and a score
    MARGIN points better. "Not now" hides it until AGAIN_AFTER more ratings for the role.
    """
    since = ((now or datetime.now()) - WINDOW).isoformat(timespec="seconds")
    if not _saved():
        return {"totals": {"count": 0, "good": 0, "bad": 0}, "roles": {}}
    with _store() as db:
        totals = db.execute("SELECT COUNT(*) AS count, COALESCE(SUM(good), 0) AS good FROM ratings").fetchone()
        rows = db.execute("SELECT role, model, MAX(name) AS name, SUM(good) AS good, COUNT(*) AS count "
                          "FROM ratings WHERE created >= ? GROUP BY role, model", (since,)).fetchall()
        all_time = dict(db.execute("SELECT role, COUNT(*) FROM ratings GROUP BY role").fetchall())
        hidden = dict(db.execute("SELECT role, at_count FROM not_now").fetchall())
    roles = {}
    for row in rows:
        entry = roles.setdefault(row["role"], {"count": 0, "models": [], "suggest": None})
        entry["count"] += row["count"]
        entry["models"].append({"model": row["model"], "name": row["name"], "good": row["good"],
                                "bad": row["count"] - row["good"], "score": _score(row["good"], row["count"])})
    for role, entry in roles.items():
        entry["models"].sort(key=lambda model: (-(model["good"] + model["bad"]), -model["score"], model["name"]))
        order = list((preferred or {}).get(role) or [])
        by_model = {model["model"]: model for model in entry["models"]}
        first = by_model.get(order[0]) if order else None
        if entry["count"] < MIN_RATINGS or first is None or first["good"] + first["bad"] < MIN_PER_MODEL:
            continue
        if role in hidden and all_time.get(role, 0) < hidden[role] + AGAIN_AFTER:
            continue
        rivals = [by_model[key] for key in order[1:]
                  if key in by_model and by_model[key]["good"] + by_model[key]["bad"] >= MIN_PER_MODEL]
        best = max(rivals, key=lambda model: model["score"], default=None)
        if best and best["score"] - first["score"] >= MARGIN:
            answers = sum(model["good"] + model["bad"] for model in (first, best))
            entry["suggest"] = {"model": best["model"], "name": best["name"], "answers": answers}
    count = totals["count"]
    return {"totals": {"count": count, "good": totals["good"], "bad": count - totals["good"]}, "roles": roles}


def not_now(role):
    """Hide a role's suggestion until AGAIN_AFTER more ratings come in."""
    if role not in ROLES:
        raise FeedbackProblem("Choose Chat, Image questions, Code assistant or Hard questions.")
    with _store() as db:
        count = db.execute("SELECT COUNT(*) FROM ratings WHERE role = ?", (role,)).fetchone()[0]
        db.execute("INSERT INTO not_now (role, at_count) VALUES (?, ?) "
                   "ON CONFLICT(role) DO UPDATE SET at_count = excluded.at_count", (role, count))


def export():
    """Every rating as JSON Lines, oldest first: one {question, answer, rating, reason, ...} per line."""
    if not _saved():
        return ""
    with _store() as db:
        rows = db.execute("SELECT * FROM ratings ORDER BY created, key").fetchall()
    return "".join(json.dumps({"question": row["question"], "answer": row["answer"],
                               "rating": "good" if row["good"] else "bad", "reason": row["reason"],
                               "model": row["model"], "role": row["role"], "page": row["page"],
                               "created": row["created"]}, ensure_ascii=False) + "\n" for row in rows)


def clear():
    """Delete every rating and every "Not now". Returns the totals, now zero."""
    with _store() as db:
        db.execute("DELETE FROM ratings")
        db.execute("DELETE FROM not_now")
    return {"count": 0, "good": 0, "bad": 0}
