"""Change events that are already on the calendar: move, rename, delete. Every change is read back first and only
happens after "confirm change" (the guests of a Google event are told about it).

    "move my meeting with ravi to 6 pm"          "reschedule the standup to tomorrow at 10"
    "push my 5 pm meeting to 5:30"               "rename my 5 pm meeting to design review"
    "delete my meeting with ravi tomorrow"       "cancel the dentist appointment on friday"
    "confirm change"  /  "keep it" (drop the change)

Which event: the words of the request (title, person) and, when given, its day / time pick from the events of the
next 30 days. Two equally good matches: Flexie asks which one instead of guessing.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import replace
from datetime import datetime, timedelta

from core.connectors import when
from core.feature_registry import register
from core.features.calendar import _now, describe_event, get_backend

logger = logging.getLogger("Flexie.Calendar")

PENDING_TTL = 180.0
_lock = threading.Lock()
_PENDING: dict = {}

_MOVE = re.compile(r"^\s*(?:please\s+)?(?:move|reschedule|push|shift|change|postpone|bring\s+forward|prepone)\s+"
                   r"(?P<what>.+?)\s+(?:to|till|until)\s+(?P<to>.+?)\W*$", re.I)
_RENAME = re.compile(r"^\s*(?:please\s+)?(?:rename|retitle|call)\s+(?P<what>.+?)\s+(?:to|as)\s+[\"']?(?P<to>.+?)[\"']?\W*$", re.I)
_DELETE = re.compile(r"^\s*(?:please\s+)?(?:delete|remove|cancel|drop|clear)\s+(?P<what>(?:my|the|that|our)\s+.+?)\W*$", re.I)
_NOISE = set("my the a an our that this meeting event appointment call with on at in for from to tomorrow today tonight "
             "next pm am".split())


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]+", (text or "").lower()) if w not in _NOISE and len(w) > 1}


def find_events(what: str, now: datetime | None = None, backend=None):
    """Events matching ``what``, best first, as (score, event). Empty when nothing matches."""
    now = now or _now()
    backend = backend or get_backend()
    events = backend.list_events(now - timedelta(hours=12), now + timedelta(days=30))
    words = _words(what)
    start, _end = when.parse_span(what, now)
    scored = []
    for ev in events:
        if ev.all_day:
            continue
        hay = _words(ev.title + " " + " ".join(str(a) for a in ev.attendees))
        score = len(words & hay) * 2.0
        if start is not None:
            gap = abs((ev.start - start).total_seconds())
            if gap <= 30 * 60:
                score += 3
            elif ev.start.date() == start.date():
                score += 1
            else:
                score -= 2
        if score > 0:
            scored.append((score, ev))
    return sorted(scored, key=lambda x: (-x[0], x[1].start))


def _pick(orch, what: str):
    found = find_events(what)
    if not found:
        orch.speak(f"I couldn't find '{what}' on your calendar in the next 30 days.")
        return None
    if len(found) > 1 and found[0][0] == found[1][0]:
        a, b = found[0][1], found[1][1]
        orch.speak(f"Do you mean {describe_event(a)} or {describe_event(b)}? Say it again with the day or time.")
        return None
    return found[0][1]


def _stage(orch, kind: str, old, new=None) -> None:
    with _lock:
        _PENDING.clear()
        _PENDING.update({"kind": kind, "old": old, "new": new, "since": time.monotonic()})
    guests = " Its guests will be told." if old.attendees and getattr(get_backend(), "kind", "") == "google" else ""
    if kind == "delete":
        orch.speak(f"I'll delete {describe_event(old)}.{guests} Say 'confirm change' to do it, or 'keep it'.")
    elif kind == "rename":
        orch.speak(f"I'll rename {describe_event(old)} to {new.title}.{guests} Say 'confirm change', or 'keep it'.")
    else:
        orch.speak(f"I'll move {old.title} to {describe_event(new)}.{guests} Say 'confirm change', or 'keep it'.")


def handle_change(orch, command: str) -> bool:
    text = (command or "").strip()
    now = _now()
    if (m := _RENAME.match(text)):
        ev = _pick(orch, m.group("what"))
        if ev:
            title = m.group("to").strip()
            _stage(orch, "rename", ev, replace(ev, title=title[:1].upper() + title[1:120]))
        return True
    if (m := _MOVE.match(text)):
        ev = _pick(orch, m.group("what"))
        if not ev:
            return True
        target = m.group("to")
        start, end = when.parse_span(target, now)
        if start is None:
            orch.speak("To what time? For example 'move my meeting with Ravi to 6 pm'.")
            return True
        if not re.search(r"\b(?:today|tomorrow|tonight|monday|tuesday|wednesday|thursday|friday|saturday|sunday|next|"
                         r"\d{1,2}(?:st|nd|rd|th)|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)", target, re.I):
            start = start.replace(year=ev.start.year, month=ev.start.month, day=ev.start.day)   # "to 6 pm": same day
        if start < now - timedelta(minutes=1):
            orch.speak("That time has already passed. Please give a time in the future.")
            return True
        length = ev.end - ev.start
        _stage(orch, "move", ev, replace(ev, start=start, end=end if end and end > start else start + length))
        return True
    if (m := _DELETE.match(text)):
        ev = _pick(orch, m.group("what"))
        if ev:
            _stage(orch, "delete", ev)
        return True
    orch.speak("Say for example 'move my meeting with Ravi to 6 pm', 'rename my 5 pm meeting to review' or "
               "'delete my meeting with Ravi'.")
    return True


def handle_confirm(orch, command: str) -> bool:
    with _lock:
        p = dict(_PENDING) if _PENDING and time.monotonic() - _PENDING["since"] <= PENDING_TTL else None
        _PENDING.clear()
    if not p:
        orch.speak("There's no calendar change waiting.")
        return True
    backend = get_backend()
    try:
        if p["kind"] == "delete":
            backend.delete_event(p["old"])
            orch.speak(f"Deleted {p['old'].title}.")
        else:
            backend.update_event(p["new"])
            orch.speak(f"Done. {describe_event(p['new'])}.")
    except Exception as e:  # noqa: BLE001
        logger.warning("calendar change failed: %s", type(e).__name__)
        orch.speak(f"I couldn't change it ({type(e).__name__}). Nothing was changed.")
    return True


def handle_keep(orch, command: str) -> bool:
    with _lock:
        had = bool(_PENDING)
        _PENDING.clear()
    orch.speak("Okay, I left your calendar as it was." if had else "There's no calendar change waiting.")
    return True


def pending() -> bool:
    with _lock:
        return bool(_PENDING) and time.monotonic() - _PENDING["since"] <= PENDING_TTL


register("calendar_change", handle_change,
         patterns=[(r"^\s*(?:please\s+)?(?:reschedule|postpone|prepone)\s+(?:my|the|our|that)\s+.+?\s+(?:to|till|until)\s+.+", 0.96),
                   # move / push / shift / change: only about an event, or to a time or day (never "move the file to
                   # downloads", "change the 3d rocket fins to red")
                   (r"^\s*(?:please\s+)?(?:move|push|shift|bring\s+forward|change)\s+(?:my|the|our|that)\s+"
                    r"(?=.*\b(?:meeting|event|appointment|call|standup|stand-up|sync|interview|dentist|class|lecture|"
                    r"session|catch[\s-]?up|1[:\s-]?on[:\s-]?1|one[\s-]on[\s-]one)s?\b).+?\s+(?:to|till|until)\s+.+", 0.96),
                   (r"^\s*(?:please\s+)?(?:move|push|shift|bring\s+forward)\s+(?:my|the|our|that)\s+.+?\s+(?:to|till|until)\s+"
                    r"(?:\d{1,2}(?::\d{2})?\s*(?:am|pm)?|noon|midnight|tomorrow|today|tonight|monday|tuesday|wednesday|"
                    r"thursday|friday|saturday|sunday|next\s+\w+)\b.*", 0.95),
                   (r"^\s*(?:please\s+)?(?:rename|retitle)\s+(?:my|the|our|that)\s+.*\b(?:meeting|event|appointment|"
                    r"call|standup|review|sync)\b.*\s+(?:to|as)\s+.+", 0.96),
                   (r"^\s*(?:please\s+)?(?:delete|remove|cancel|drop|clear)\s+(?:my|the|our|that)\s+(?:.+\s+)?"
                    r"(?:meeting|event|appointment|call|standup|sync|interview)\b(?!\s*$)|"
                    r"^\s*(?:please\s+)?(?:delete|remove|cancel)\s+my\s+(?:.+\s+)?(?:meeting|event|appointment|call)"
                    r"(?:\s+.+)?$", 0.95)],
         summary="move, rename or delete an event already on the calendar (read back, then 'confirm change')",
         effect="send", online=False, example="move my meeting with ravi to 6 pm")
register("calendar_change_confirm", handle_confirm,
         patterns=[(r"^\s*(?:yes\W*\s*)?(?:please\s+)?confirm\s+(?:the\s+)?(?:calendar\s+)?change\W*$", 0.98)],
         summary="apply the calendar change Flexie just read back", effect="send", online=False, example="confirm change")
register("calendar_change_keep", handle_keep,
         patterns=[(r"^\s*(?:no\W*\s*)?(?:keep\s+it|keep\s+(?:the\s+)?(?:event|meeting)|don'?t\s+change\s+it)\W*$", 0.97)],
         summary="drop the calendar change Flexie was about to make", effect="write", online=False, example="keep it")
