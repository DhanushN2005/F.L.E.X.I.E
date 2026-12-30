"""Ask before the first picture of the screen leaves this PC (Freefall's first-run sharing consent).

Interactive mode works from the window's list of controls. When that is not enough, a screenshot goes to a vision AI
on the internet. The first time that is about to happen the user is asked. A yes is remembered for that provider; a no
(or no answer) holds until interactive mode is started again, and the work goes on without pictures.
"""
from __future__ import annotations

import json
import os
import threading
import time

_lock = threading.Lock()


def _path() -> str:
    from utils.paths import data_file
    return data_file("flexie_screen_consent.json")


def _load() -> dict:
    try:
        with open(_path(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(data: dict) -> None:
    tmp = _path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, _path())


def given(provider: str) -> bool:
    return bool(_load().get(provider))


def give(provider: str) -> None:
    with _lock:
        data = _load()
        data[provider] = time.strftime("%Y-%m-%d %H:%M")
        _save(data)


def withdraw() -> bool:
    """Forget every yes. True when there was one."""
    with _lock:
        had = bool(_load())
        if had:
            _save({})
    return had


def allowed(orch, state: dict, provider: str = "Gemini", confirm=None) -> bool:
    """May a screenshot go to ``provider`` now? Asks once; ``state`` (orch.ui_mode) keeps a no for this session."""
    if given(provider):
        return True
    if state.get("no_share"):
        return False
    if getattr(orch, "ui_step_source", "user") == "macro":      # a routine runs unattended: never ask, never send
        return False
    confirm = confirm or getattr(getattr(orch, "voice", None), "confirm", None)
    whole = "the app in front" if state.get("private") else "your whole screen"
    ok = bool(confirm and confirm(f"To see this window I need to send a picture of {whole} to {provider}, an online AI. "
                                  "Is that okay from now on?"))
    if ok:
        give(provider)
    else:
        state["no_share"] = True
    return ok
