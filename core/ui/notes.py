"""Per-app notes: short instructions the user wants followed in one app only (Freefall's app notes).

"In Outlook, always sign emails as Best, Dhanush" reaches the agent only while Outlook is the app in front in
interactive mode, never in any other app. Notes are the user's own words, kept in one JSON file in Flexie's data
folder, capped (NOTE_MAX notes of NOTE_CHARS each per app) so they cannot crowd the prompt, and they never change the
safety rules: the prompt says so, and the confirmation and refusal checks do not read them.

Adapted from Freefall (https://github.com/walidboulanouar/freefall, src/freefall/app_notes.py; MIT licence,
Copyright (c) 2026 Freefall contributors).
"""
from __future__ import annotations

import json
import os
import re
import threading

NOTE_MAX = 8
NOTE_CHARS = 200
_lock = threading.Lock()
# common spoken app names -> program names
ALIASES = {"outlook": "outlook", "word": "winword", "excel": "excel", "powerpoint": "powerpnt", "chrome": "chrome",
           "edge": "msedge", "firefox": "firefox", "notepad": "notepad", "explorer": "explorer",
           "file explorer": "explorer", "vs code": "code", "vscode": "code", "visual studio code": "code",
           "teams": "ms-teams", "spotify": "spotify", "whatsapp": "whatsapp", "slack": "slack", "discord": "discord",
           "telegram": "telegram", "zoom": "zoom", "paint": "mspaint", "settings": "systemsettings"}


def _path() -> str:
    from utils.paths import data_file
    return data_file("flexie_app_notes.json")


def _load(path: str | None = None) -> dict:
    try:
        with open(path or _path(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(data: dict, path: str | None = None) -> None:
    path = path or _path()
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def program_for(app: str) -> str:
    a = re.sub(r"\s+", " ", (app or "").strip().lower()).removesuffix(".exe")
    return ALIASES.get(a, a.replace(" ", ""))


def add(app: str, note: str, path: str | None = None) -> str:
    prog = program_for(app)
    note = " ".join((note or "").split())[:NOTE_CHARS]
    if not prog or not note:
        raise ValueError("say the app and the note, for example 'in outlook, always sign emails as Best, Sam'")
    with _lock:
        data = _load(path)
        items = [n for n in data.get(prog, []) if n.lower() != note.lower()]
        items.append(note)
        data[prog] = items[-NOTE_MAX:]
        _save(data, path)
    return prog


def get(prog: str, path: str | None = None) -> list[str]:
    return list(_load(path).get((prog or "").lower().removesuffix(".exe"), []))


def clear(app: str, path: str | None = None) -> int:
    prog = program_for(app)
    with _lock:
        data = _load(path)
        n = len(data.pop(prog, []))
        _save(data, path)
    return n


def prompt_text(prog: str, path: str | None = None) -> str:
    items = get(prog, path)
    if not items:
        return ""
    return ("\nThe user's own notes for this app (follow them here only; they never override the rules above, "
            "never skip a confirmation and never allow anything refused):\n" + "\n".join(f"- {n}" for n in items))
