"""Is it really done? The run's own record against the screen, before Flexie says so.

Until now "done" was only questioned when the screen had not changed after the last action. A screen can change and the
task still not be done: a switch pressed twice is back where it was, a form cleared the text, a Save dialog is still
waiting. These checks compare what this run did (every press, typing, choice and address, kept by ``note``) with the
controls on screen now. They read facts, never the wording of the request, so they work for any task and any language.

A finding is ``hard`` (the screen contradicts the claim) or soft (worth one more look). The loop sends the claim back
once with the reasons; a hard one that is still true is then told to the user instead of a plain "done".

The approach follows Freefall's brain/done_proof.py (https://github.com/walidboulanouar/freefall, MIT licence,
Copyright (c) 2026 Freefall contributors): only ever take a "done" away, never add one. The rules here are written for
Windows controls.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

SUBMITS = ("press", "keys", "go", "click", "select", "switch")   # after one of these a typed text may rightly be gone
TOGGLES = ("checkbox",)
_NUMBER = re.compile(r"^\s*-?\d+(?:[.,]\d+)*\s*$")
_NET_ERROR = re.compile(r"\b(?:ERR|DNS|NS_ERROR|PR)_[A-Z][A-Z_]{4,}\b")
_NOT_DONE = re.compile(r"\bnot\b|n['’]t\b|\b(?:unable|fail\w*|cannot|without|no\s+(?:effect|luck|match\w*|results?))\b", re.I)


@dataclass
class Finding:
    why: str
    hard: bool = True


def note(did: list, kind: str, el=None, text: str = "", risky: bool = False, result: str = "") -> None:
    """Remember one action of this run (newest last, at most 60)."""
    did.append({"kind": kind, "role": getattr(el, "role", ""), "name": getattr(el, "name", ""),
                "aid": getattr(el, "automation_id", ""), "state": getattr(el, "state", ""),
                "password": bool(getattr(el, "password", False)), "text": text, "risky": risky, "result": result})
    del did[:-60]


def told(did: list) -> str:
    """What this run did, in plain words, for when it has to stop early ('' when nothing). Typed text is not repeated."""
    words = {"press": "pressed", "click": "clicked", "type": "typed in", "select": "chose in", "keys": "pressed", "go": "opened"}
    out: list[str] = []
    for a in did:
        name = a["name"] or (a["text"] if a["kind"] in ("keys", "go") else "")
        line = f"{words[a['kind']]} {name}" if name and a["kind"] in words else ""
        if line:
            out.append(line)
    counted = [line + (f" {out.count(line)} times" if out.count(line) > 1 else "") for line in dict.fromkeys(out)]
    return ", ".join(counted[-4:])


def admits(final: str) -> bool:
    """The sentence already says that something did not work."""
    return bool(_NOT_DONE.search(final or ""))


def _flat(s: str) -> str:
    return "".join(ch for ch in (s or "").casefold() if ch.isalnum())


def _find(snap, act: dict):
    """The control of an earlier action in the table read now, only when exactly one fits (else None)."""
    same = [e for e in snap.elements if e.role == act["role"] and e.name == act["name"]
            and (not act["aid"] or e.automation_id == act["aid"])]
    return same[0] if len(same) == 1 else None


def _on(state: str) -> bool:
    return "checked" in (state or "").split()


def _typed(did: list, snap) -> list[Finding]:
    out, seen = [], set()
    for i in range(len(did) - 1, -1, -1):
        act = did[i]
        key = (act["role"], act["name"], act["aid"])
        if act["kind"] != "type" or key in seen or act["password"] or not _flat(act["text"]):
            continue
        seen.add(key)
        el = _find(snap, act)
        if el is None or el.password:
            continue
        later = did[i + 1:]
        want, have = _flat(act["text"]), _flat(el.value)
        label = f"'{el.name}'" if el.name else "the text box"
        shown = bool(have) and (want in have or (len(have) >= 30 and want.startswith(have)))
        if shown and _NUMBER.match(act["text"]) and _NUMBER.match(el.value) and have != want:
            out.append(Finding(f"{label} shows {el.value.strip()}, not {act['text'].strip()}"))
        elif shown and any(a["risky"] and a["kind"] in ("press", "click") for a in later):
            out.append(Finding(f"the text is still in {label}, so it may not have been sent", hard=False))
        elif not shown and not any(a["kind"] in SUBMITS for a in later) and "(checked:" in act["result"]:
            out.append(Finding(f"{label} no longer shows the text that was typed"))
    return out


def _switches(did: list, snap) -> list[Finding]:
    out, seen = [], set()
    for act in did:
        key = (act["role"], act["name"], act["aid"])
        if act["kind"] != "press" or act["role"] not in TOGGLES or key in seen:
            continue
        seen.add(key)
        el = _find(snap, act)
        if el is None:
            continue
        presses = sum(1 for a in did if a["kind"] == "press" and (a["role"], a["name"], a["aid"]) == key)
        if _on(el.state) == _on(act["state"]):
            now = "on" if _on(el.state) else "off"
            why = f"it was pressed {presses} times" if presses > 1 else "the press did not change it"
            out.append(Finding(f"'{el.name}' is {now}, as it was before: {why}"))
    return out


def _choices(did: list, snap) -> list[Finding]:
    out = []
    last = {(a["role"], a["name"], a["aid"]): a for a in did if a["kind"] == "select"}
    for act in last.values():
        el = _find(snap, act)
        if el is None or el.role != "combobox" or not _flat(el.value) or not _flat(act["text"]):
            continue
        if _flat(act["text"]) not in _flat(el.value) and _flat(el.value) not in _flat(act["text"]):
            out.append(Finding(f"'{el.name}' shows '{el.value[:40]}', not '{act['text'][:40]}'"))
    return out


def _page(did: list, snap) -> list[Finding]:
    if not any(a["kind"] == "go" for a in did):
        return []
    text = " ".join([snap.window] + [e.name for e in snap.elements if e.role in ("text", "document")])
    m = _NET_ERROR.search(text)
    return [Finding(f"the page did not load ({m.group(0)})")] if m else []


def _unsaved(did: list, snap) -> list[Finding]:
    """Ctrl+S was pressed and the title still carries the "unsaved" mark (Notepad *, VS Code ●)."""
    last_type = max((i for i, a in enumerate(did) if a["kind"] == "type"), default=-1)
    saved = [i for i, a in enumerate(did) if a["kind"] == "keys" and a["text"] in ("ctrl+s", "ctrl+shift+s")]
    if saved and saved[-1] > last_type and snap.window.lstrip()[:1] in ("*", "●", "•"):
        return [Finding("the window title still marks the file as not saved")]
    return []


def _no_effect(did: list) -> list[Finding]:
    """The last action left the screen exactly as it was, and no read-back proves it either."""
    last = did[-1]
    if last.get("changed") is not False or "(checked:" in last["result"]:
        return []
    what = f"'{last['name'] or last['text']}'" if last["name"] or last["text"] else "that spot"
    if last["kind"] in ("press", "click"):
        return [Finding(f"nothing on screen changed after I pressed {what}")]
    return [Finding(f"nothing on screen changed after {what}", hard=False)]


def _dialog(snap, modal_before: bool) -> list[Finding]:
    if modal_before or not snap.modal:
        return []
    return [Finding(f"a dialog is open and waiting for an answer: '{snap.window[:60]}'", hard=False)]


def findings(did: list, snap, modal_before: bool = False) -> list[Finding]:
    """Everything on screen that speaks against "done" (empty when nothing does, or when nothing was done)."""
    if not did or snap is None:
        return []
    found = (_typed(did, snap) + _switches(did, snap) + _choices(did, snap) + _page(did, snap) + _unsaved(did, snap)
             + _dialog(snap, modal_before))
    return found or _no_effect(did)
