"""Preview and apply file exports a user approves in Projects."""
import hashlib
import os
import re
import secrets
import stat
import tempfile
import time
from contextlib import suppress
from pathlib import Path

from workspace_reader import _is_link, _relative_path, broad_workspace_reason, read_workspace_bytes

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _.-]{0,95}\.(?:md|txt)", re.IGNORECASE)
_MAX_BYTES = 64 * 1024
_PREVIEW_SECONDS = 15 * 60
_PREVIEW_LIMIT = 32
_previews = {}


class ProjectFileProblem(ValueError):
    """A project export cannot be previewed or written."""


def _folder(path):
    if not path:
        raise ProjectFileProblem("Choose an output folder in Files and notes first.")
    folder = Path(path)
    if not folder.is_absolute() or folder.resolve(strict=True) != folder:
        raise ProjectFileProblem("Choose the output folder again before saving.")
    metadata = folder.lstat()
    if broad_workspace_reason(folder) or _is_link(metadata) or not stat.S_ISDIR(metadata.st_mode):
        raise ProjectFileProblem("Choose a valid project output folder.")
    return folder, metadata


def _existing(folder, name):
    target = folder / name
    try:
        before = target.lstat()
    except FileNotFoundError:
        return None
    raw = read_workspace_bytes(folder, name)
    if not os.path.samestat(before, target.lstat()):
        raise ProjectFileProblem("The destination changed. Open a new preview.")
    try:
        raw.decode("utf-8")
    except UnicodeError:
        raise ProjectFileProblem("Only an existing UTF-8 text file can be replaced.") from None
    return before, raw


def _digest(existing):
    return None if existing is None else hashlib.sha256(existing[1]).digest()


def preview(owner, path, name, text):
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise ProjectFileProblem("Enter a .md or .txt filename using letters, numbers, spaces, dots, dashes or underscores.")
    _relative_path(name)
    try:
        raw = text.encode("utf-8")
    except UnicodeError:
        raise ProjectFileProblem("The reply contains text that cannot be saved as UTF-8.") from None
    if not raw or b"\0" in raw or len(raw) > _MAX_BYTES:
        raise ProjectFileProblem("Choose a nonempty reply of up to 64 KiB of plain text.")

    folder, identity = _folder(path)
    existing = _existing(folder, name)
    expires = time.monotonic() + _PREVIEW_SECONDS
    token = secrets.token_urlsafe(24)
    while len(_previews) >= _PREVIEW_LIMIT:
        _previews.pop(next(iter(_previews)))
    _previews[token] = (owner, folder, identity, name, raw, _digest(existing), expires)
    return {"preview_id": token, "destination": str(folder / name), "text": text,
            "mode": "replace" if existing is not None else "create"}


def _check_destination(path, folder, identity, name, digest):
    current, metadata = _folder(path)
    if current != folder or not os.path.samestat(identity, metadata):
        raise ProjectFileProblem("The output folder changed. Open a new preview.")
    existing = _existing(folder, name)
    if _digest(existing) != digest:
        raise ProjectFileProblem("The destination changed. Open a new preview.")
    return existing


def apply(owner, path, token, mode, backup_root):
    proposal = _previews.get(token) if isinstance(token, str) else None
    if proposal is None or proposal[0] != owner or proposal[-1] < time.monotonic():
        raise ProjectFileProblem("That file preview is unavailable. Open a new preview.")
    _, folder, identity, name, raw, digest, _ = proposal
    if mode != ("replace" if digest is not None else "create"):
        raise ProjectFileProblem("Confirm the operation shown in the file preview.")

    _check_destination(path, folder, identity, name, digest)
    target = folder / name
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=folder, prefix=".spectre-", suffix=".tmp", delete=False) as output:
            temporary = Path(output.name)
            output.write(raw)
            output.flush()
            os.fsync(output.fileno())

        existing = _check_destination(path, folder, identity, name, digest)
        if existing is None:
            # On Windows rename fails if the name is already taken. On POSIX, link has that property.
            if os.name == "nt":
                os.rename(temporary, target)
            else:
                os.link(temporary, target)
        else:
            backup = backup_root / token / name
            backup.parent.mkdir(parents=True, exist_ok=True)
            # A backup with this token may already exist if the replacement itself failed.
            if not backup.exists():
                with backup.open("xb") as stream:
                    stream.write(existing[1])
                    stream.flush()
                    os.fsync(stream.fileno())
            elif backup.read_bytes() != existing[1]:
                raise ProjectFileProblem("The original file could not be backed up.")
            _check_destination(path, folder, identity, name, digest)
            os.replace(temporary, target)
    except FileExistsError:
        raise ProjectFileProblem("The destination changed. Open a new preview.") from None
    finally:
        if temporary is not None:
            with suppress(OSError):
                temporary.unlink(missing_ok=True)

    _previews.pop(token, None)
    return {"destination": str(target), "mode": mode}
