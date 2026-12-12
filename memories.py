"""Explicit memories for the current Windows user, independent of chat history."""
import json
import os
import tempfile
import threading
from contextlib import suppress
from pathlib import Path

from chats import ID, new_id

MAX_TEXT = 500
_LOCK = threading.RLock()


class MemoryProblem(Exception):
    """A plain-language reason a memory could not be read or changed."""


def profile_folder():
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    if not local.is_absolute():
        raise MemoryProblem("Windows local app data is unavailable. Memory is unavailable.")
    return local / "Spectre Studio" / "memory"


def _validate_text(text):
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= MAX_TEXT:
        raise MemoryProblem(f"Enter a memory of up to {MAX_TEXT} characters.")
    value = text.strip()
    try:
        value.encode("utf-8")
    except UnicodeError:
        raise MemoryProblem("The memory contains an invalid character.") from None
    return value


def load_memories(folder):
    path = Path(folder) / "memories.json"
    with _LOCK:
        try:
            entries = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(entries, list):
                raise ValueError
            seen = set()
            for entry in entries:
                if not isinstance(entry, dict) or set(entry) != {"id", "text"}:
                    raise ValueError
                memory_id = entry["id"]
                if not isinstance(memory_id, str) or not ID.fullmatch(memory_id) or memory_id in seen:
                    raise ValueError
                if _validate_text(entry["text"]) != entry["text"]:
                    raise ValueError
                seen.add(memory_id)
        except FileNotFoundError:
            return []
        except (OSError, ValueError, MemoryProblem):
            raise MemoryProblem("Saved memories couldn't be read.") from None
    return entries


def _save(folder, entries):
    path = Path(folder) / "memories.json"
    temporary = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", prefix=".memories-", suffix=".saving",
            dir=path.parent, delete=False,
        ) as output:
            temporary = Path(output.name)
            json.dump(entries, output, ensure_ascii=False, indent=1)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    except OSError:
        raise MemoryProblem("Saved memories couldn't be updated.") from None
    finally:
        if temporary is not None:
            with suppress(OSError):
                temporary.unlink(missing_ok=True)


def _find(entries, memory_id):
    if isinstance(memory_id, str) and ID.fullmatch(memory_id):
        for index, entry in enumerate(entries):
            if entry["id"] == memory_id:
                return index
    raise MemoryProblem("That saved memory wasn't found.")


def add_memory(folder, text):
    text = _validate_text(text)
    with _LOCK:
        entries = load_memories(folder)
        existing_ids = {entry["id"] for entry in entries}
        memory_id = new_id()
        while memory_id in existing_ids:
            memory_id = new_id()
        entry = {"id": memory_id, "text": text}
        entries.append(entry)
        _save(folder, entries)
        return entry


def edit_memory(folder, memory_id, text):
    entry = {"id": memory_id, "text": _validate_text(text)}
    with _LOCK:
        entries = load_memories(folder)
        entries[_find(entries, memory_id)] = entry
        _save(folder, entries)
        return entry


def delete_memory(folder, memory_id):
    with _LOCK:
        entries = load_memories(folder)
        del entries[_find(entries, memory_id)]
        _save(folder, entries)
