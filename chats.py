"""Saved chats: one JSON file per chat in a private folder on this PC. No web code here.

A chat id is 16 hex characters and is checked before it becomes a file name, so an id from
the page can never reach another file. Images are never saved, only that a question had one.
"""
import json
import os
import re
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path

ID = re.compile(r"[0-9a-f]{16}")   # always used with fullmatch
TITLE_LENGTH = 80


class ChatProblem(Exception):
    """A plain-language reason a saved chat can't be read or changed."""


def new_id():
    return secrets.token_hex(8)


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _path(folder, chat_id):
    if not isinstance(chat_id, str) or not ID.fullmatch(chat_id):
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


def save_turn(folder, chat_id, meta, turn):
    """Add one answered question. A missing or unknown chat_id starts a new chat. Returns its summary.

    meta is {"library": {"id","name"}, "scope": {"id","label"}}, plus "page": "code" for a chat from the
    Code page (kept from its first answer); turn holds the question and answer fields (never image bytes).
    """
    path = None
    if chat_id:
        path = _path(folder, chat_id)
    if path is not None and path.exists():
        chat = _read(path)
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


def list_chats(folder, on_damaged=None):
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
    try:
        path.unlink()
    except FileNotFoundError:
        raise ChatProblem("That saved chat was already deleted.") from None
