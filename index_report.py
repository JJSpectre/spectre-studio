"""What the last Update index did with each file: when it was read in full, which images were skipped,
and which files couldn't be read. One JSON file on this PC, written only after a successful update.
No web code here.
"""
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

INDEXED_TYPES = (".pdf", ".txt", ".md")   # what ingest.load_chunks reads


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def notes_files(notes_dir):
    """Every file the indexer reads, as paths relative to notes, walked the same way as ingest.load_chunks."""
    notes_dir = Path(notes_dir)
    found = {}
    if not notes_dir.is_dir():
        return found
    for course_dir in sorted(notes_dir.iterdir()):
        if not course_dir.is_dir():
            continue
        for path in sorted(course_dir.rglob("*")):
            if path.is_file() and path.suffix.lower() in INDEXED_TYPES:
                found[path.relative_to(notes_dir).as_posix()] = path
    return found


def fingerprint(path):
    stat = Path(path).stat()
    return stat.st_size, stat.st_mtime_ns


def load_report(path):
    """The saved report, or an empty one. A damaged file counts as empty (the next update rewrites it)."""
    try:
        report = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(report, dict) and isinstance(report.get("files"), dict):
            return report
    except (OSError, ValueError, UnicodeError):
        pass
    return {"files": {}}


def build_report(previous, notes_dir, skips, now=None):
    """The new report after an update. skips are (source, page, image, reason) as rebuild() collects them:
    page 0 means the whole file couldn't be read, so its older entry (and passages) are kept."""
    now = now or _now()
    old = previous.get("files", {})
    unread = {source: reason for source, page, _, reason in skips if not page}
    skipped = {}
    for source, page, image, reason in skips:
        if page:
            skipped.setdefault(source, []).append({"page": page, "image": image, "reason": reason})
    files = {}
    for relative, path in notes_files(notes_dir).items():
        try:
            size, mtime = fingerprint(path)
        except OSError:
            continue
        if relative in unread:
            entry = dict(old.get(relative) or {"read": None, "size": None, "mtime": None, "skipped": []})
            entry["unreadable"] = {"when": now, "reason": unread[relative]}
        else:
            entry = {"read": now, "size": size, "mtime": mtime, "skipped": skipped.get(relative, []), "unreadable": None}
            prior = old.get(relative) or {}
            if (size, mtime) == (prior.get("size"), prior.get("mtime")) and prior.get("recovery"):
                skipped_pages = {item["page"] for item in entry["skipped"]}
                recovery = [item for item in prior["recovery"] if item["page"] in skipped_pages]
                if recovery:
                    entry["recovery"] = recovery
        files[relative] = entry
    return {"updated": now, "files": files}


def write_report(path, report):
    """Write through a temp file. Retries briefly while Windows says the file is being read."""
    path = Path(path)
    temporary = path.with_name(f".{path.name}.saving")
    try:
        temporary.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        for attempt in range(10):
            try:
                os.replace(temporary, path)
                break
            except PermissionError:
                if attempt == 9:
                    raise
                time.sleep(0.05)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def file_status(entry, passages, size, mtime):
    """One of: indexed, partial, previous, unreadable, new, changed (see the Documents page)."""
    if entry is None:
        return "indexed" if passages else "new"
    if entry.get("unreadable"):
        return "previous" if passages else "unreadable"
    if (size, mtime) != (entry.get("size"), entry.get("mtime")):
        return "changed"
    if entry.get("skipped"):
        return "partial"
    return "indexed"
