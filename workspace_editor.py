"""Edits the student approves (C8, "Ask before editing").

The assistant only proposes: propose_edit checks the change and describes it, and writes nothing.
apply_edit runs when the student clicks Apply. It reads the file again through the same checks as
every read, refuses a file that changed since the proposal, saves a backup outside the project, then
writes the new text to a temporary file beside the original and swaps it in. undo_edit puts the
backup back only while the file is still exactly what Apply wrote.
"""

import difflib
import hashlib
import os
import secrets
from pathlib import Path, PureWindowsPath

from workspace_reader import _MAX_FILE_BYTES, read_workspace_bytes, validate_workspace_file

MAX_EDIT_CHARS = 12_000
CONTEXT_LINES = 2


class EditProblem(ValueError):
    """A proposal, Apply or Undo that can't go ahead. The message is safe to show and has no full path."""


def _decoded(raw):
    """(text with \\n line endings, has a BOM, used CRLF)."""
    bom = raw.startswith(b"\xef\xbb\xbf")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise EditProblem("Choose a UTF-8 text or source file.") from error
    return text.replace("\r\n", "\n"), bom, "\r\n" in text


def _encoded(text, bom, crlf):
    if crlf:
        text = text.replace("\n", "\r\n")
    return (b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8")


def _checked_texts(old_text, new_text):
    for value in (old_text, new_text):
        if not isinstance(value, str) or "\0" in value:
            raise EditProblem("An edit needs old_text and new_text as plain text.")
        if len(value) > MAX_EDIT_CHARS:
            raise EditProblem("An edit can replace at most 12,000 characters at a time.")
    old, new = old_text.replace("\r\n", "\n"), new_text.replace("\r\n", "\n")
    if not old:
        raise EditProblem("old_text must be the exact text to replace.")
    if old == new:
        raise EditProblem("This edit makes no change.")
    return old, new


def _replaced(raw, relative, old_text, new_text):
    """The edited file's bytes, and where old_text started (a 1-based line)."""
    old, new = _checked_texts(old_text, new_text)
    text, bom, crlf = _decoded(raw)
    name = PureWindowsPath(relative).name
    count = text.count(old)
    if count == 0:
        raise EditProblem(f"That text isn't in {name}. Read the file again and copy the exact lines.")
    if count > 1:
        raise EditProblem(f"That text appears more than once in {name}. Include more surrounding lines.")
    start = text.index(old)
    edited = _encoded(text[:start] + new + text[start + len(old):], bom, crlf)
    if len(edited) > _MAX_FILE_BYTES:
        raise EditProblem("The edited file would exceed the 256 KiB workspace limit.")
    return edited, text.count("\n", 0, start) + 1, text, start


def _diff(text, start, old, new):
    """The changed lines with a little context, as [{"kind": "context"|"del"|"add", "text"}]."""
    before = text.split("\n")
    after = (text[:start] + new + text[start + len(old):]).split("\n")
    rows = []
    for group in difflib.SequenceMatcher(None, before, after).get_grouped_opcodes(CONTEXT_LINES):
        for tag, first, last, other_first, other_last in group:
            if tag == "equal":
                rows += [{"kind": "context", "text": line} for line in before[first:last]]
            else:
                rows += [{"kind": "del", "text": line} for line in before[first:last]]
                rows += [{"kind": "add", "text": line} for line in after[other_first:other_last]]
    return rows


def propose_edit(workspace, relative, old_text, new_text):
    """Check one replacement and describe it. Writes nothing."""
    raw = read_workspace_bytes(workspace, relative)
    _, start_line, text, start = _replaced(raw, relative, old_text, new_text)
    old, new = _checked_texts(old_text, new_text)
    shown = str(PureWindowsPath(relative)).replace("\\", "/")
    return {"path": shown, "start_line": start_line,
            "end_line": start_line + old.rstrip("\n").count("\n"),
            "diff": _diff(text, start, old, new), "digest": hashlib.sha256(raw).hexdigest(),
            "old_text": old_text, "new_text": new_text}


def _swap_in(candidate, data):
    """Write data beside candidate, then replace candidate with it in one step."""
    temporary = candidate.with_name(f".{candidate.name}.spectre-{secrets.token_hex(4)}.tmp")
    try:
        with open(temporary, "xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, candidate)
    finally:
        if temporary.exists():
            temporary.unlink()


def apply_edit(workspace, relative, old_text, new_text, digest, backup_root, label):
    """Back up the file, then write the edit. Refuses a file that changed since it was proposed."""
    raw = read_workspace_bytes(workspace, relative)
    if hashlib.sha256(raw).hexdigest() != digest:
        raise EditProblem("This file changed since the edit was proposed. Ask again.")
    edited, *_ = _replaced(raw, relative, old_text, new_text)
    backup_root = Path(backup_root)
    folder = backup_root / label
    backup = folder.joinpath(*PureWindowsPath(relative).parts)
    backup.parent.mkdir(parents=True, exist_ok=True)
    with open(backup, "xb") as stream:   # never replaces an earlier backup
        stream.write(raw)
    candidate = validate_workspace_file(workspace, relative)   # the same checks, right before writing
    if hashlib.sha256(candidate.read_bytes()).hexdigest() != digest:
        raise EditProblem("This file changed since the edit was proposed. Ask again.")
    _swap_in(candidate, edited)
    return {"backup": backup.relative_to(backup_root).as_posix(), "digest_after": hashlib.sha256(edited).hexdigest()}


def undo_edit(workspace, relative, backup, digest_after):
    """Put the backup back, only while the file is still exactly what Apply wrote."""
    raw = read_workspace_bytes(workspace, relative)
    if hashlib.sha256(raw).hexdigest() != digest_after:
        raise EditProblem("This file changed after the edit was applied, so Undo won't overwrite it. "
                          "The original is still in code_backups.")
    _swap_in(validate_workspace_file(workspace, relative), Path(backup).read_bytes())
