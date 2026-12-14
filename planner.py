"""The Planner's tasks and reminders (user, 2026-12-14), for the current Windows user.

Kept in %LOCALAPPDATA%\\Spectre Studio\\planner, outside the project and Git. Mail and calendars come in later steps.
Times are local, to the minute, as "YYYY-MM-DDTHH:MM", the way the page's date and time box gives them.
"""
import os
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timedelta
from pathlib import Path

MAX_TITLE = 200
# Minutes before the due time: at the time, 15 minutes, 1 hour, 1 day.
REMINDERS = (0, 15, 60, 1440)
DONE_SHOWN = 20  # the newest finished tasks the page lists; older ones stay saved


class PlannerProblem(ValueError):
    """A user-facing planner storage or validation error."""


@contextmanager
def _store():
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    if not local.is_absolute():
        raise PlannerProblem("Windows local app data is unavailable. The Planner is unavailable.")
    folder = local / "Spectre Studio" / "planner"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(folder / "planner.sqlite3")) as db, db:
            db.row_factory = sqlite3.Row
            # reminded: the reminder for this due time was shown. Changing the time or reminder clears it.
            db.execute("CREATE TABLE IF NOT EXISTS tasks (id INTEGER PRIMARY KEY, title TEXT NOT NULL, "
                       "due TEXT, remind INTEGER, done INTEGER NOT NULL DEFAULT 0, "
                       "reminded INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL, finished TEXT)")
            # Step 3: what the model found in mail, and which messages it has read (each is read once).
            db.execute("CREATE TABLE IF NOT EXISTS findings (id INTEGER PRIMARY KEY, account TEXT NOT NULL, "
                       "uid INTEGER NOT NULL, sender TEXT NOT NULL, subject TEXT NOT NULL, received TEXT NOT NULL, "
                       "kind TEXT NOT NULL, title TEXT NOT NULL, due TEXT, quote TEXT NOT NULL, "
                       "status TEXT NOT NULL DEFAULT 'new', created TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS scanned (account TEXT NOT NULL, uid INTEGER NOT NULL, "
                       "PRIMARY KEY (account, uid))")
            yield db
    except (OSError, sqlite3.Error):
        raise PlannerProblem("The Planner's storage couldn't be accessed.") from None


def _task(row):
    return {"id": row["id"], "title": row["title"], "due": row["due"], "remind": row["remind"],
            "done": bool(row["done"])}


def _title(title):
    if not isinstance(title, str) or not 1 <= len(title.strip()) <= MAX_TITLE or not title.strip().isprintable():
        raise PlannerProblem(f"Enter a task of up to {MAX_TITLE} characters.")
    return title.strip()


def _due(due):
    if due is None:
        return None
    try:
        if not isinstance(due, str) or len(due) != 16:
            raise ValueError
        return datetime.strptime(due, "%Y-%m-%dT%H:%M").strftime("%Y-%m-%dT%H:%M")
    except ValueError:
        raise PlannerProblem("Choose a date and time for the task.") from None


def _remind(remind, due):
    if remind is None:
        return None
    if isinstance(remind, bool) or remind not in REMINDERS:
        raise PlannerProblem("Choose when to be reminded.")
    if due is None:
        raise PlannerProblem("Give the task a date and time to be reminded.")
    return remind


def _row(db, task_id):
    if isinstance(task_id, bool) or not isinstance(task_id, int):
        raise PlannerProblem("That task isn't in the Planner.")
    row = db.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if row is None:
        raise PlannerProblem("That task isn't in the Planner. Reload the page.")
    return row


def list_tasks():
    """Open tasks, soonest due first and undated ones last, then the newest finished ones."""
    with _store() as db:
        open_ = db.execute("SELECT * FROM tasks WHERE done = 0 ORDER BY due IS NULL, due, id").fetchall()
        done = db.execute("SELECT * FROM tasks WHERE done = 1 ORDER BY finished DESC, id DESC LIMIT ?",
                          (DONE_SHOWN,)).fetchall()
    return [_task(row) for row in [*open_, *done]]


def add_task(title, *, due=None, remind=None):
    title, due = _title(title), _due(due)
    remind = _remind(remind, due)
    with _store() as db:
        cursor = db.execute("INSERT INTO tasks (title, due, remind, created) VALUES (?, ?, ?, ?)",
                            (title, due, remind, datetime.now().isoformat(timespec="seconds")))
        return _task(_row(db, cursor.lastrowid))


KEEP = object()


def set_task(task_id, *, title=KEEP, due=KEEP, remind=KEEP, done=KEEP):
    """Change what's given. A new due time or reminder clears "reminded", so it reminds again."""
    with _store() as db:
        row = _row(db, task_id)
        title = row["title"] if title is KEEP else _title(title)
        new_due = row["due"] if due is KEEP else _due(due)
        new_remind = row["remind"] if remind is KEEP else remind
        new_remind = _remind(new_remind, new_due) if new_remind is not None else None
        if done is not KEEP and not isinstance(done, bool):
            raise PlannerProblem("Tick or untick the task.")
        is_done = bool(row["done"]) if done is KEEP else done
        reminded = row["reminded"] if (new_due, new_remind) == (row["due"], row["remind"]) else 0
        finished = row["finished"] if is_done == bool(row["done"]) else (
            datetime.now().isoformat(timespec="seconds") if is_done else None)
        db.execute("UPDATE tasks SET title = ?, due = ?, remind = ?, done = ?, reminded = ?, finished = ? "
                   "WHERE id = ?", (title, new_due, new_remind, int(is_done), reminded, finished, task_id))
        return _task(_row(db, task_id))


def delete_task(task_id):
    with _store() as db:
        _row(db, task_id)
        db.execute("DELETE FROM tasks WHERE id = ?", (task_id,))


FINDINGS_SHOWN = 30
# Make a task from a finding: an event reminds an hour before, a deadline a day before.
FINDING_REMINDER = {"event": 60, "task": 1440}


def _finding(row):
    return {key: row[key] for key in ("id", "account", "sender", "subject", "received", "kind", "title", "due",
                                      "quote", "status")}


def scanned(account, uid):
    with _store() as db:
        return db.execute("SELECT 1 FROM scanned WHERE account = ? AND uid = ?", (account, uid)).fetchone() is not None


def save_findings(account, note, items):
    """Keep what the model found in one message, and mark the message as read by the model."""
    now = datetime.now().isoformat(timespec="seconds")
    with _store() as db:
        for item in items:
            db.execute("INSERT INTO findings (account, uid, sender, subject, received, kind, title, due, quote, "
                       "created) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                       (account, note["uid"], note["sender"][:200], note["subject"][:300], note["date"],
                        item["kind"], item["title"], item["when"], item["quote"], now))
        db.execute("INSERT OR IGNORE INTO scanned (account, uid) VALUES (?, ?)", (account, note["uid"]))


def list_findings():
    """New findings first, newest mail first, then the latest ones acted on."""
    with _store() as db:
        rows = db.execute("SELECT * FROM findings ORDER BY status != 'new', received DESC, id LIMIT ?",
                          (FINDINGS_SHOWN,)).fetchall()
    return [_finding(row) for row in rows]


FINDING_STATUS = {"task": "added", "dismiss": "dismissed", "calendar": "calendar", "move": "moved"}


def act_on_finding(finding_id, action, calendar=None):
    """"task" makes a task from it, "dismiss" hides it. Step 4b: "calendar" and "move" hand it to `calendar`, which
    writes to the user's calendar; it's marked only if that worked. Returns the new task, or None."""
    if action not in FINDING_STATUS:
        raise PlannerProblem("Choose what to do with it.")
    if isinstance(finding_id, bool) or not isinstance(finding_id, int):
        raise PlannerProblem("That suggestion isn't in the Planner.")
    with _store() as db:
        row = db.execute("SELECT * FROM findings WHERE id = ?", (finding_id,)).fetchone()
    if row is None or row["status"] != "new":
        raise PlannerProblem("That suggestion was already handled. Reload the page.")
    if action in ("calendar", "move"):
        if not row["due"] or calendar is None:
            raise PlannerProblem("This suggestion has no date, so it can't go on a calendar. Make a task instead.")
        calendar(row)   # a problem here leaves the suggestion as it was
    with _store() as db:
        if not db.execute("UPDATE findings SET status = ? WHERE id = ? AND status = 'new'",
                          (FINDING_STATUS[action], finding_id)).rowcount:
            raise PlannerProblem("That suggestion was already handled. Reload the page.")
    if action != "task":
        return None
    return add_task(row["title"], due=row["due"], remind=FINDING_REMINDER[row["kind"]] if row["due"] else None)


def due_reminders(now):
    """Open tasks whose reminder time has come and wasn't shown yet. They're marked as shown, so each
    reminds once. One missed while the app was closed comes on the next check."""
    found = []
    with _store() as db:
        rows = db.execute("SELECT * FROM tasks WHERE done = 0 AND reminded = 0 "
                          "AND due IS NOT NULL AND remind IS NOT NULL").fetchall()
        for row in rows:
            if datetime.strptime(row["due"], "%Y-%m-%dT%H:%M") - timedelta(minutes=row["remind"]) <= now:
                db.execute("UPDATE tasks SET reminded = 1 WHERE id = ?", (row["id"],))
                found.append(_task(row))
    return found
