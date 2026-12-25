"""Saved chats: one JSON file per chat in a private folder on this PC. No web code here.

Chat IDs are 16 hex characters, except for the reserved legacy General ID. Both forms are
checked before being used as filenames. Images are never saved, only that a question had one.
"""
import json
import os
import re
import secrets
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

ID = re.compile(r"[0-9a-f]{16}")   # always used with fullmatch
GENERAL_CHAT_ID = "general"  # Reserved outside the random saved-chat ID namespace.
TITLE_LENGTH = 80
_GENERAL_LOCK = threading.Lock()


class ChatProblem(Exception):
    """A plain-language reason a saved chat can't be read or changed."""


def new_id():
    return secrets.token_hex(8)


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _path(folder, chat_id):
    if not isinstance(chat_id, str) or (chat_id != GENERAL_CHAT_ID and not ID.fullmatch(chat_id)):
        raise ChatProblem("That saved chat wasn't found.")
    return Path(folder) / f"{chat_id}.json"


def _write(path, chat):
    """Write through a temp file, so a crash can't leave half a chat."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.saving")
    try:
        temporary.write_text(json.dumps(chat, ensure_ascii=False, indent=1), encoding="utf-8")
        for attempt in range(10):
            try:
                os.replace(temporary, path)
                break
            except PermissionError:
                # Windows refuses while another request is reading the file. Reads are quick.
                if attempt == 9:
                    raise
                time.sleep(0.05)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def _read(path):
    try:
        chat = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ChatProblem("That saved chat wasn't found. It may have been deleted.") from None
    except (OSError, ValueError, UnicodeError):
        raise ChatProblem("That saved chat couldn't be read.") from None
    if not isinstance(chat, dict) or not isinstance(chat.get("turns"), list):
        raise ChatProblem("That saved chat couldn't be read.")
    return chat


def load_general(folder):
    """Read the ordered General transcript, including context boundaries."""
    path = Path(folder) / "transcript.json"
    try:
        transcript = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError, UnicodeError):
        raise ChatProblem("The General conversation couldn't be read.") from None
    if not isinstance(transcript, list):
        raise ChatProblem("The General conversation couldn't be read.")
    for entry in transcript:
        if not isinstance(entry, dict) or entry.get("kind") not in ("turn", "fresh"):
            raise ChatProblem("The General conversation couldn't be read.")
        if not isinstance(entry.get("id"), str) or not ID.fullmatch(entry["id"]):
            raise ChatProblem("The General conversation couldn't be read.")
        if entry["kind"] == "turn" and not all(
            isinstance(entry.get(key), str) for key in ("question", "answer")
        ):
            raise ChatProblem("The General conversation couldn't be read.")
    return transcript


def _append_general(folder, entry):
    with _GENERAL_LOCK:
        transcript = load_general(folder)
        record = {"id": new_id(), "created": _now(), **entry}
        transcript.append(record)
        _write(Path(folder) / "transcript.json", transcript)
        return record


def save_general_turn(folder, question, answer, web=None):
    """Save one completed exchange in the General conversation.

    web is None, or the search behind the answer: {"phrase", "results": [{"title", "url"}], "engines"}.
    """
    entry = {"kind": "turn", "question": question, "answer": answer}
    if web is not None:
        entry["web"] = web
    return _append_general(folder, entry)


def start_general_fresh(folder):
    """Persist a context boundary in the same conversation."""
    return _append_general(folder, {"kind": "fresh"})


def general_context(transcript):
    """Return the turns after the most recent Start fresh marker."""
    for index in range(len(transcript) - 1, -1, -1):
        if transcript[index]["kind"] == "fresh":
            return transcript[index + 1:]
    return transcript[:]


def load_shared_chat(folder, legacy_folder, chat_id):
    """Get a saved chat or present the legacy General transcript without writing to it."""
    if chat_id != GENERAL_CHAT_ID or _path(folder, chat_id).exists():
        return load_chat(folder, chat_id)
    transcript = load_general(legacy_folder)
    if not transcript:
        raise ChatProblem("That saved chat wasn't found. It may have been deleted.")
    chat = {"id": GENERAL_CHAT_ID, "title": "General", "created": transcript[0]["created"],
            "updated": transcript[-1]["created"], "turns": [], "boundaries": []}
    for entry in transcript:
        if entry["kind"] == "fresh":
            chat["boundaries"].append({"id": entry["id"], "created": entry["created"], "turn": len(chat["turns"])})
        else:
            chat["turns"].append({**entry, "mode": "general", "asked": entry["created"]})
    return chat


def shared_context(chat):
    """Return the turns after the latest saved boundary, without changing citation indexes."""
    boundaries = chat.get("boundaries") or []
    return chat["turns"][boundaries[-1]["turn"]:] if boundaries else chat["turns"]


def start_chat_fresh(folder, chat):
    """Add a context boundary without adding a numbered answer to the chat."""
    created = _now()
    entry = {"id": new_id(), "kind": "fresh", "created": created, "turn": len(chat["turns"])}
    chat.setdefault("boundaries", []).append(entry)
    chat["updated"] = created
    _write(_path(folder, chat["id"]), chat)
    return entry


def title_for(question, phrase=None):
    """The first question, shortened, or "Image: <phrase>" for an image-only question."""
    text = " ".join((question or "").split()) or (f"Image: {phrase}" if phrase else "Image question")
    return text if len(text) <= TITLE_LENGTH else text[:TITLE_LENGTH - 1].rstrip() + "…"


def summary(chat):
    turns = chat["turns"]
    return {"id": chat["id"], "title": chat["title"], "library": chat.get("library", {}),
            "scope": chat.get("scope", {}), "mode": turns[-1]["mode"] if turns else chat.get("mode", ""),
            "questions": len(turns), "images": sum(1 for turn in turns if turn.get("had_image")),
            "created": chat["created"], "updated": chat["updated"],
            **({"page": chat["page"]} if "page" in chat else {}),
            # The latest folder a Code chat used (its name only), for the Code page's recent chats.
            **next(({"folder": turn["folder"]} for turn in reversed(turns) if turn.get("folder")), {})}


def save_turn(folder, chat_id, meta, turn, *, initial=None):
    """Add one answered question. A missing or unknown chat_id starts a new chat. Returns its summary.

    meta is {"library": {"id","name"}, "scope": {"id","label"}}, plus "page": "code" for a chat from the
    Code page (kept from its first answer); turn holds the question and answer fields (never image bytes).
    """
    if chat_id == GENERAL_CHAT_ID and meta.get("page") == "code":
        raise ChatProblem("Choose a Code conversation before saving this answer.")
    path = None
    if chat_id:
        path = _path(folder, chat_id)
    if path is not None and path.exists():
        chat = _read(path)
    elif initial is not None:
        chat = initial
    else:
        chat_id = new_id()
        path = _path(folder, chat_id)
        chat = {"id": chat_id, "title": title_for(turn.get("question"), (turn.get("searched") or {}).get("query")),
                "created": _now(), "turns": []}
        if meta.get("page") == "code":
            chat["page"] = "code"
    chat["library"], chat["scope"] = meta.get("library", {}), meta.get("scope", {})
    chat["updated"] = _now()
    chat["turns"].append({**turn, "asked": chat["updated"]})
    _write(path, chat)
    return summary(chat)


def list_chats(folder, on_damaged=None, *, legacy_general=None):
    """Every saved chat's summary, newest first. A damaged file is skipped (and reported)."""
    found = []
    for path in Path(folder).glob("*.json") if Path(folder).is_dir() else []:
        if not ID.fullmatch(path.stem):
            continue
        try:
            found.append(summary(_read(path)))
        except (ChatProblem, KeyError, TypeError, IndexError) as error:
            if on_damaged is not None:
                on_damaged(path.name, str(error))
    if legacy_general is not None and (
        _path(folder, GENERAL_CHAT_ID).exists() or (Path(legacy_general) / "transcript.json").exists()
    ):
        try:
            found.append(summary(load_shared_chat(folder, legacy_general, GENERAL_CHAT_ID)))
        except (ChatProblem, KeyError, TypeError, IndexError) as error:
            if on_damaged is not None:
                on_damaged(GENERAL_CHAT_ID, str(error))
    return sorted(found, key=lambda chat: chat["updated"], reverse=True)


def load_chat(folder, chat_id):
    return _read(_path(folder, chat_id))


def rename_chat(folder, chat_id, title):
    if not isinstance(title, str) or not 1 <= len(" ".join(title.split())) <= 120:
        raise ChatProblem("Enter a title between 1 and 120 characters.")
    path = _path(folder, chat_id)
    chat = _read(path)
    chat["title"] = " ".join(title.split())
    _write(path, chat)
    return summary(chat)


def set_proposal_state(folder, chat_id, proposal_id, state):
    """Record what happened to a proposed Code edit: applied, rejected or undone (C8)."""
    path = _path(folder, chat_id)
    chat = _read(path)
    for turn in chat["turns"]:
        for proposal in turn.get("proposals") or []:
            if proposal.get("id") == proposal_id:
                proposal["state"] = state
                _write(path, chat)
                return


def set_command_outcome(folder, chat_id, command_id, outcome):
    """Record what happened to a proposed command: its state, exit code and seconds, never output (C9)."""
    path = _path(folder, chat_id)
    chat = _read(path)
    for turn in chat["turns"]:
        for command in turn.get("commands") or []:
            if command.get("id") == command_id:
                command.update({key: outcome[key] for key in ("state", "exit_code", "seconds") if key in outcome})
                _write(path, chat)
                return


def delete_chat(folder, chat_id):
    path = _path(folder, chat_id)
    if chat_id == GENERAL_CHAT_ID:
        raise ChatProblem("The shared General conversation cannot be deleted here.")
    try:
        path.unlink()
    except FileNotFoundError:
        raise ChatProblem("That saved chat was already deleted.") from None
