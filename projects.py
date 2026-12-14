"""Local projects and their conversations for the current Windows user."""
import json
import os
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from chats import ID, new_id

MAX_NAME = 80


class ProjectProblem(ValueError):
    """A user-facing project storage or validation error."""


class ProjectNotFound(ProjectProblem):
    """The requested project is absent from this profile."""


@contextmanager
def _catalog():
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    if not local.is_absolute():
        raise ProjectProblem("Windows local app data is unavailable. Projects are unavailable.")

    folder = local / "Spectre Studio" / "projects"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(folder / "projects.sqlite3")) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            db.execute("CREATE TABLE IF NOT EXISTS projects "
                       "(id TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS project_turns (id INTEGER PRIMARY KEY, "
                       "project_id TEXT NOT NULL REFERENCES projects(id), "
                       "question TEXT NOT NULL, answer TEXT NOT NULL)")
            db.execute("CREATE INDEX IF NOT EXISTS project_turns_by_project "
                       "ON project_turns (project_id, id)")
            db.execute("CREATE TABLE IF NOT EXISTS project_resources ("
                       "project_id TEXT NOT NULL REFERENCES projects(id), "
                       "kind TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY (project_id, kind))")
            db.execute("CREATE TABLE IF NOT EXISTS project_turn_sources ("
                       "turn_id INTEGER PRIMARY KEY REFERENCES project_turns(id), sources TEXT NOT NULL)")
            # Web search (2026-12-14): a reply's search phrase, engines and result titles and addresses.
            db.execute("CREATE TABLE IF NOT EXISTS project_turn_web ("
                       "turn_id INTEGER PRIMARY KEY REFERENCES project_turns(id), web TEXT NOT NULL)")
            yield db
    except (OSError, sqlite3.Error):
        raise ProjectProblem("Local project storage couldn't be accessed.") from None


def create_project(name):
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= MAX_NAME:
        raise ProjectProblem(f"Enter a project name of up to {MAX_NAME} characters.")
    name = name.strip()
    try:
        name.encode("utf-8")
    except UnicodeError:
        raise ProjectProblem("The project name contains an invalid character.") from None

    with _catalog() as db:
        while True:
            project_id = new_id()
            inserted = db.execute(
                "INSERT INTO projects (id, name) VALUES (?, ?) ON CONFLICT(id) DO NOTHING",
                (project_id, name),
            )
            if inserted.rowcount:
                return {"id": project_id, "name": name}


def list_projects():
    with _catalog() as db:
        return [dict(row) for row in db.execute("SELECT id, name FROM projects ORDER BY rowid")]


def _project_row(db, project_id):
    if isinstance(project_id, str) and ID.fullmatch(project_id):
        row = db.execute("SELECT id, name FROM projects WHERE id = ?", (project_id,)).fetchone()
        if row is not None:
            return row
    raise ProjectNotFound("That project wasn't found.")


def open_project(project_id):
    with _catalog() as db:
        return dict(_project_row(db, project_id))


def load_conversation(project_id):
    with _catalog() as db:
        _project_row(db, project_id)
        rows = db.execute(
            "SELECT turn.id, turn.question, turn.answer, ref.sources, found.web FROM project_turns AS turn "
            "LEFT JOIN project_turn_sources AS ref ON ref.turn_id = turn.id "
            "LEFT JOIN project_turn_web AS found ON found.turn_id = turn.id "
            "WHERE turn.project_id = ? ORDER BY turn.id", (project_id,),
        )
        transcript = []
        for row in rows:
            entry = dict(row)
            sources = entry.pop("sources")
            if sources is not None:
                entry["sources"] = json.loads(sources)
            web = entry.pop("web")
            if web is not None:
                entry["web"] = json.loads(web)
            transcript.append(entry)
        return transcript


def load_turn(project_id, turn_id):
    with _catalog() as db:
        _project_row(db, project_id)
        if type(turn_id) is int and 0 < turn_id < 2**63:
            row = db.execute(
                "SELECT id, question, answer FROM project_turns WHERE project_id = ? AND id = ?",
                (project_id, turn_id),
            ).fetchone()
            if row is not None:
                return dict(row)
    raise ProjectNotFound("That project reply wasn't found.")


def save_turn(project_id, question, answer, *, sources=(), web=None):
    with _catalog() as db:
        _project_row(db, project_id)
        inserted = db.execute(
            "INSERT INTO project_turns (project_id, question, answer) VALUES (?, ?, ?)",
            (project_id, question, answer),
        )
        entry = {"id": inserted.lastrowid, "question": question, "answer": answer}
        if sources:
            db.execute("INSERT INTO project_turn_sources (turn_id, sources) VALUES (?, ?)",
                       (entry["id"], json.dumps(sources, ensure_ascii=False)))
            entry["sources"] = sources
        if web is not None:
            db.execute("INSERT INTO project_turn_web (turn_id, web) VALUES (?, ?)",
                       (entry["id"], json.dumps(web, ensure_ascii=False)))
            entry["web"] = web
        return entry


def load_resources(project_id):
    with _catalog() as db:
        _project_row(db, project_id)
        rows = db.execute("SELECT kind, value FROM project_resources WHERE project_id = ?", (project_id,))
        return {row["kind"]: row["value"] for row in rows}


def save_resource(project_id, kind, value, identity=None):
    with _catalog() as db:
        _project_row(db, project_id)
        changes = [(kind, value)]
        if kind == "read_folder":
            changes.append(("read_folder_identity", identity))
        for key, setting in changes:
            if setting is None:
                db.execute("DELETE FROM project_resources WHERE project_id = ? AND kind = ?", (project_id, key))
            else:
                db.execute(
                    "INSERT INTO project_resources (project_id, kind, value) VALUES (?, ?, ?) "
                    "ON CONFLICT(project_id, kind) DO UPDATE SET value = excluded.value",
                    (project_id, key, setting),
                )
