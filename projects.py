"""Local project metadata for the current Windows user."""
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
            db.execute("CREATE TABLE IF NOT EXISTS projects "
                       "(id TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL)")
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


def open_project(project_id):
    if isinstance(project_id, str) and ID.fullmatch(project_id):
        with _catalog() as db:
            row = db.execute("SELECT id, name FROM projects WHERE id = ?", (project_id,)).fetchone()
            if row is not None:
                return dict(row)
    raise ProjectNotFound("That project wasn't found.")
