"""Copy a notes file into a course folder: the import workflow shared by Chat and the Document Manager.

No web code here. Every path is checked on this side: a course is a name looked up among the real
folders in notes, never a path from the caller, and the final file must land inside that folder.
"""
import hashlib
import os
import re
import shutil
from datetime import datetime
from pathlib import Path

EXTENSIONS = {".pdf": "PDF", ".txt": "Text", ".md": "Markdown"}   # what ingest.py reads
NO_LIBRARY = "Not in a library"
_BAD_NAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


class ImportProblem(Exception):
    """A plain-language reason the file can't be imported. Nothing was changed."""


def _is_link(path):
    """A symbolic link or an NTFS junction."""
    return path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction())


def course_folders(notes_dir):
    """The real folders directly inside notes, by name. Links, junctions and hidden folders are left out."""
    notes_dir = Path(notes_dir)
    if not notes_dir.is_dir():
        return []
    return sorted((entry.name for entry in notes_dir.iterdir()
                   if entry.is_dir() and not _is_link(entry) and not entry.name.startswith(".")),
                  key=str.casefold)


def import_targets(notes_dir, libraries):
    """The course folders grouped by library. A course in two libraries is listed under both."""
    folders = course_folders(notes_dir)
    groups, listed = [], set()
    for library in sorted(libraries, key=lambda row: row["name"].casefold()):
        found = [course for course in library["courses"] if course in folders]
        listed.update(found)
        if found:
            groups.append({"library": library["name"], "courses": found})
    rest = [course for course in folders if course not in listed]
    if rest:
        groups.append({"library": NO_LIBRARY, "courses": rest})
    return groups


def check_source(path):
    """The picked file: a regular file of a type the indexer reads. Returns facts for the dialog."""
    path = Path(path)
    if _is_link(path) or not path.is_file():
        raise ImportProblem("That isn't a regular file. Choose the file itself, not a shortcut or link.")
    kind = EXTENSIONS.get(path.suffix.lower())
    if kind is None:
        raise ImportProblem("Only PDF, TXT and Markdown (.md) files can be added to a course.")
    size = path.stat().st_size
    if size == 0:
        raise ImportProblem("That file is empty.")
    if kind == "PDF":
        with path.open("rb") as stream:
            if not stream.read(5) == b"%PDF-":
                raise ImportProblem("That file ends in .pdf but isn't a PDF.")
    return {"name": path.name, "size": size, "kind": kind, "from_folder": path.parent.name}


def destination(notes_dir, course, name):
    """The checked final path for name in course. Raises ImportProblem for anything outside the course."""
    if not isinstance(course, str) or course not in course_folders(notes_dir):
        raise ImportProblem("Choose one of the course folders in notes.")
    if (not isinstance(name, str) or not name.strip() or name.strip(". ") == ""
            or _BAD_NAME.search(name) or name != name.strip()):
        raise ImportProblem("That file name can't be used in a course folder. Rename the file and try again.")
    notes_root = Path(notes_dir).resolve(strict=True)
    course_dir = (notes_root / course).resolve(strict=True)
    if course_dir.parent != notes_root:
        raise ImportProblem("Choose one of the course folders in notes.")
    target = course_dir / name
    if target.resolve(strict=False).parent != course_dir:
        raise ImportProblem("That file name can't be used in a course folder. Rename the file and try again.")
    if _is_link(target):
        raise ImportProblem("A link with that name is in the course folder. Remove it or rename the file.")
    return target


def _digest(path):
    hasher = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            hasher.update(block)
    return hasher.digest()


def find_identical(course_dir, source):
    """A file anywhere in the course with exactly the same bytes as source, or None.
    Only files of the same size are read. Links are not followed."""
    size, wanted = Path(source).stat().st_size, None
    for folder, dirs, files in os.walk(course_dir, followlinks=False):
        dirs[:] = sorted(d for d in dirs if not _is_link(Path(folder) / d))
        for name in sorted(files):
            candidate = Path(folder) / name
            try:
                if _is_link(candidate) or candidate.stat().st_size != size:
                    continue
                wanted = wanted or _digest(source)
                if _digest(candidate) == wanted:
                    return candidate
            except OSError:
                continue
    return None


def free_name(target):
    """target itself if it's free, else "name (2).ext", "name (3).ext" and so on."""
    if not target.exists() and not _is_link(target):
        return target
    number = 2
    while True:
        candidate = target.with_name(f"{target.stem} ({number}){target.suffix}")
        if not candidate.exists() and not _is_link(candidate):
            return candidate
        number += 1


def plan_import(notes_dir, course, source):
    """What adding source to course would do, without changing anything."""
    check_source(source)
    target = destination(notes_dir, course, Path(source).name)
    notes_root = Path(notes_dir).resolve()
    same = find_identical(target.parent, source)
    if same is not None:
        return {"identical": same.relative_to(notes_root).as_posix()}
    if target.exists():
        stat = target.stat()
        return {"conflict": {"path": target.relative_to(notes_root).as_posix(), "size": stat.st_size,
                             "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="minutes"),
                             "new_size": Path(source).stat().st_size,
                             "free_name": free_name(target).name}}
    return {"new": target.relative_to(notes_root).as_posix()}


def do_import(notes_dir, course, source, mode, backup_dir):
    """Copy source into course. mode is "new", "keep" (a free name) or "replace" (old file backed up).
    Returns {"saved": path relative to notes, "backup": path or None}. On any error nothing is left behind."""
    if mode not in ("new", "keep", "replace"):
        raise ImportProblem("Choose keep both, replace or cancel.")
    check_source(source)
    target = destination(notes_dir, course, Path(source).name)
    exists = target.exists()
    if mode == "new" and exists:
        raise ImportProblem("A file with that name was just added to the course. Choose keep both or replace.")
    if mode == "keep":
        target = free_name(target)
    size = Path(source).stat().st_size
    if shutil.disk_usage(target.parent).free < size + 50_000_000:
        raise ImportProblem("There isn't enough free disk space for this file.")
    temporary = target.with_name(f".{target.name}.importing")
    backup = None
    try:
        shutil.copyfile(source, temporary)
        if mode == "replace" and exists:
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            backup = Path(backup_dir) / course / f"{target.stem}.{stamp}{target.suffix}"
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(target, backup)          # the old file is safe before anything changes
        elif target.exists() or _is_link(target):
            raise ImportProblem("A file with that name was just added to the course. Try again.")
        os.replace(temporary, target)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    notes_root = Path(notes_dir).resolve()
    return {"saved": target.relative_to(notes_root).as_posix(),
            "backup": str(backup) if backup else None}


def remove_file(notes_dir, relative, backup_dir):
    """Move one notes file out of notes into backup_dir/<course>/<stem>.<date><ext>, where the
    indexer never looks. relative is "course/…/name.ext". Returns {"removed", "backup"}."""
    problem = ImportProblem("That file isn't in a course folder in notes.")
    if not isinstance(relative, str) or not relative or len(relative) > 1000:
        raise problem
    parts = relative.split("/")
    if len(parts) < 2 or any(part in ("", ".", "..") or _BAD_NAME.search(part) for part in parts):
        raise problem
    course = parts[0]
    if course not in course_folders(notes_dir):
        raise problem
    notes_root = Path(notes_dir).resolve(strict=True)
    named = notes_root.joinpath(*parts)
    # No link or junction anywhere between the course folder and the file.
    part = named
    while part != notes_root:
        if _is_link(part):
            raise ImportProblem("That file is behind a link or junction, so it can't be removed from here.")
        part = part.parent
    if not named.is_file() or named.suffix.lower() not in EXTENSIONS:
        raise problem
    if named.resolve(strict=True).parent != named.parent.resolve(strict=True) \
            or (notes_root / course).resolve(strict=True) not in named.resolve(strict=True).parents:
        raise problem
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = Path(backup_dir) / course / f"{named.stem}.{stamp}{named.suffix}"
    number = 2
    while backup.exists():
        backup = backup.with_name(f"{named.stem}.{stamp}-{number}{named.suffix}")
        number += 1
    backup.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.replace(named, backup)
    except OSError:
        # Another drive: copy, then delete the original. If the delete fails, undo the copy.
        shutil.copy2(named, backup)
        try:
            named.unlink()
        except OSError:
            backup.unlink(missing_ok=True)
            raise
    return {"removed": "/".join(parts), "backup": str(backup)}
