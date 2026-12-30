"""Plans that start later: at a time, after some minutes, when a file arrives or changes, when the battery is low, on a phrase.

One light thread looks every few seconds. Firing only puts "run saved task N" on Flexie's own queue, so the plan runs where every
command runs, and a step that needs a yes still asks. Saved on disk: they survive a restart. A time missed by more than an hour
is reported, not run late by surprise.
"""
from __future__ import annotations

import datetime as dt
import fnmatch
import json
import logging
import os
import re
import threading
import time

logger = logging.getLogger("Flexie.Tasks.Triggers")
TICK, LATE, MAX = 4.0, 3600, 30
DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
EVERY = ("once", "day", "weekday", *DAYS)
_PARTIAL = (".crdownload", ".part", ".tmp", ".partial", ".download", ".opdownload")
_lock = threading.RLock()
_thread: threading.Thread | None = None
_stop = threading.Event()


def _file() -> str:
    from utils.paths import data_file
    return data_file("flexie_triggers.json")


def load() -> list[dict]:
    try:
        with open(_file(), encoding="utf-8") as f:
            rows = json.load(f)
        return rows if isinstance(rows, list) else []
    except (OSError, ValueError):
        return []


def _save(rows: list[dict]) -> None:
    tmp = _file() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _file())


def _norm(text: str) -> str:
    return " ".join(re.findall(r"\w+", (text or "").lower()))


def check(start: dict) -> str:
    """"" when the trigger is usable, else what is wrong (for the planner)."""
    from core.tasks.tools import folder_path
    kinds = [k for k in ("in_minutes", "at", "file_in", "file_changed", "battery_below", "phrase") if start.get(k) not in (None, "")]
    if len(kinds) != 1:
        return "give exactly one of in_minutes, at, file_in, file_changed, battery_below, phrase"
    k, v = kinds[0], start[kinds[0]]
    try:
        if k == "in_minutes" and not 0 < float(v) <= 60 * 24 * 31:
            return "in_minutes must be between 0 and a month"
        if k == "at":
            if not re.fullmatch(r"(?:[01]?\d|2[0-3]):[0-5]\d", str(v)):
                return "at must be HH:MM in 24-hour time"
            if start.get("every", "once") not in EVERY:
                return f"every must be one of {', '.join(EVERY)}"
        if k == "battery_below" and not 0 < float(v) <= 100:
            return "battery_below must be 1 to 100"
    except (TypeError, ValueError):
        return f"{k} must be a number"
    if k == "file_in" and not folder_path(str(v)):
        return "file_in must be a folder"
    if k == "phrase" and len(_norm(str(v))) < 3:
        return "the phrase is too short"
    return ""


def next_time(start: dict, now: float) -> float:
    if "in_minutes" in start:
        return now + float(start["in_minutes"]) * 60
    h, m = map(int, str(start["at"]).split(":"))
    every, base = start.get("every", "once"), dt.datetime.fromtimestamp(now)
    for add in range(9):
        t = (base + dt.timedelta(days=add)).replace(hour=h, minute=m, second=0, microsecond=0)
        if t.timestamp() <= now or (every == "weekday" and t.weekday() > 4) or (every in DAYS and t.weekday() != DAYS.index(every)):
            continue
        return t.timestamp()
    return now + 86400


def say_when(start: dict) -> str:
    if "in_minutes" in start:
        n = float(start["in_minutes"])
        return f"in {n:g} minute{'s' if n != 1 else ''}"
    if "at" in start:
        every = start.get("every", "once")
        t = dt.datetime.strptime(str(start["at"]), "%H:%M")
        return f"at {t:%I:%M %p}".replace(" 0", " ") + ("" if every == "once" else " every " + every)
    if "file_in" in start:
        return f"when a new {start.get('pattern') or 'file'} arrives in {start['file_in']}"
    if "file_changed" in start:
        return f"when {start['file_changed']} changes"
    if "battery_below" in start:
        return f"when the battery is below {start['battery_below']} percent"
    return f"when you say \"{start['phrase']}\""


_NUM = {"a": 1, "an": 1, "one": 1, "two": 2, "five": 5, "ten": 10, "half an": 0.5}
_IN = re.compile(r"[\s,]*\b(?:in|after)\s+(\d+|half\s+an|an?|one|two|five|ten)\s*(min(?:ute)?s?|h(?:ou)?rs?)\b(?:\s+from\s+now)?[\s,]*", re.I)
_AT = re.compile(r"[\s,]*\bat\s+(\d{1,2})(?::(\d\d))?\s*(am|pm|o'?clock)?(?=\s|$|,)[\s,]*", re.I)
_EVERY = re.compile(r"[\s,]*\b(?:on\s+)?every\s+(day|weekday|monday|tuesday|wednesday|thursday|friday|saturday|sunday)s?\b[\s,]*", re.I)


def read_when(text: str) -> tuple[dict | None, str]:
    """(start, the command without its time) for the plain forms; (None, text) for anything else."""
    m = _IN.search(text)
    if m:
        n = _NUM.get(re.sub(r"\s+", " ", m[1].lower())) or float(m[1])
        n = n * 60 if m[2].lower().startswith("h") else n
        return {"in_minutes": int(n) if n == int(n) else n}, _IN.sub(" ", text, count=1).strip()
    every, at = _EVERY.search(text), _AT.search(text)
    if not at or int(at[1]) > 23 or int(at[2] or 0) > 59 or not (at[3] or at[2] or every):
        return None, text                                     # no clear time: not for guessing
    hour, half = int(at[1]), (at[3] or "").lower()
    if half in ("am", "pm"):
        if not 1 <= hour <= 12:
            return None, text
        hour = hour % 12 + (12 if half == "pm" else 0)
    rest = _AT.sub(" ", _EVERY.sub(" ", text, count=1), count=1).strip()
    return {"at": f"{hour:02d}:{int(at[2] or 0):02d}", "every": every[1].lower() if every else "once"}, rest


def _matches(start: dict) -> dict[str, list]:
    """{path: [size, mtime]} of the files a file trigger looks at."""
    from core.tasks.tools import folder_path
    out = {}
    if "file_changed" in start:
        paths = [start["path"]] if start.get("path") else []
    else:
        base = folder_path(str(start["file_in"]))
        pats = [p.strip().lower() for p in str(start.get("pattern") or "*").split(";")]
        try:
            paths = [e.path for e in os.scandir(base) if e.is_file() and not e.name.lower().endswith(_PARTIAL)
                     and any(fnmatch.fnmatch(e.name.lower(), p) for p in pats)]
        except OSError:
            paths = []
    for p in paths:
        try:
            st = os.stat(p)
            out[p] = [st.st_size, st.st_mtime]
        except OSError:
            continue
    return out


def add(orch, plan, approved: list | None = None) -> str:
    """Save a plan for later. Returns what to tell the user."""
    from core.tasks.run import Ctx, describe
    from core.tasks.tools import locate
    start = dict(plan.start)
    if "file_changed" in start:
        path, why = locate(Ctx(orch), str(start["file_changed"]))
        if not path:
            return f"I can't watch that: {why}."
        start["path"] = path
    with _lock:
        rows = load()
        if len(rows) >= MAX:
            return f"You already have {MAX} waiting tasks. Say 'list my triggers' and cancel one first."
        now = time.time()
        row = {"id": max([r["id"] for r in rows], default=0) + 1, "goal": plan.goal, "plan": plan.dump(), "start": start, "made": now, "approved": approved or []}
        if "at" in start or "in_minutes" in start:
            row["next"] = next_time(start, now)
        elif "file_in" in start or "file_changed" in start:
            row["seen"] = _matches(start)
        rows.append(row)
        _save(rows)
    begin(orch)
    what = "; ".join(describe(s, {k: v.replace("$item.path", "it").replace("$item.name", "it") for k, v in s.args.items()})
                     if s.do != "tell" else "tell you" for s in plan.steps[:5])
    note = f" I can't do this part: {plan.cannot.rstrip('.')}." if plan.cannot else ""
    return f"Okay. {say_when(start)[0].upper() + say_when(start)[1:]} I will {what}. (Say 'cancel trigger {row['id']}' to stop it.){note}"


def due(row: dict, now: float, battery=None) -> tuple[bool, dict]:
    """(fire now?, the file it is about). Updates ``row`` in place."""
    s = row["start"]
    if "next" in row:
        if now < row["next"]:
            return False, {}
        row["late"] = now - row["next"] > LATE
        return True, {}
    if "battery_below" in s:
        if battery is None:
            return False, {}
        percent, plugged = battery
        low = percent < float(s["battery_below"]) and not plugged
        fire = low and not row.get("low")
        row["low"] = low
        return fire, {}
    if "seen" in row:
        now_files, seen, hold = _matches(s), row["seen"], row.setdefault("hold", {})
        for p, sig in now_files.items():
            if seen.get(p) == sig:
                continue
            if hold.get(p) != sig:                       # still being written: wait until two looks agree
                hold[p] = sig
                continue
            hold.pop(p, None)
            seen[p] = sig
            name = os.path.basename(p)
            return True, {"path": p, "name": name, "stem": os.path.splitext(name)[0]}
        for p in [p for p in seen if p not in now_files]:
            del seen[p]
    return False, {}


def _battery():
    try:
        import psutil
        b = psutil.sensors_battery()
        return (b.percent, bool(b.power_plugged)) if b else None
    except Exception:  # noqa: BLE001
        return None


def tick(orch, now: float | None = None) -> list[int]:
    """One look at every trigger; the ids that fired."""
    now = now or time.time()
    fired = []
    with _lock:
        rows = load()
        if not rows:
            return []
        before = json.dumps(rows)
        battery = _battery() if any("battery_below" in r["start"] for r in rows) else None
        for r in rows:
            try:
                ok, item = due(r, now, battery)
            except Exception as e:  # noqa: BLE001 - one bad row never stops the others
                logger.warning("trigger %s: %s", r.get("id"), e)
                continue
            if not ok:
                continue
            fired.append(r["id"])
            r["item"] = item
            if "next" in r:
                if "at" in r["start"] and r["start"].get("every", "once") != "once":
                    r["next"] = next_time(r["start"], now)
                else:
                    r["over"] = True
                    r["next"] = float("9e15")
        if json.dumps(rows) != before:
            _save(rows)
    from core.queue_item import tagged
    for i in fired:
        orch.cmd_queue.put(tagged(f"run saved task {i}", "schedule"))
    return fired


def run_saved(orch, tid: int) -> bool:
    """The queue reached a fired trigger."""
    from core.tasks.plan import Plan
    from core.tasks.run import Runner
    with _lock:
        rows = load()
        row = next((r for r in rows if r["id"] == tid), None)
        if row is not None and (row.get("over") or "file_changed" in row["start"]):
            _save([r for r in rows if r["id"] != tid])
    if row is None:
        orch.speak(f"There is no trigger {tid}.")
        return True
    if row.get("late"):
        orch.speak(f"I was not running at the planned time, so I did not do this: {row['goal']}. Say it again if you still want it.")
        return True
    plan = Plan.load(row["plan"])
    orch.speak(f"It's time: {row['goal']}")
    r = Runner(orch, plan)
    r.approved = set(row.get("approved") or [])               # the user said yes to these when setting it up
    r.ctx.item = row.get("item") or {}
    orch.speak(r.run().said)
    return True


def keep(orch, name: str) -> str:
    """Save the last finished task under a name. Saying the name runs the same proven plan again, without any AI call."""
    from core.tasks.journal import Journal
    done = Journal().last_done()
    if done is None:
        return "I have no finished task to save yet."
    if check({"phrase": name}):
        return "That name is too short. Give it a longer one."
    if by_phrase(name) is not None:
        return f"\"{name}\" is already taken. Cancel that trigger first, or choose another name."
    done.start = {"phrase": name}
    add(orch, done)
    return f"Saved. Say \"{name}\" to do it again: {done.goal[:120]}"


def by_phrase(text: str) -> int | None:
    said = re.sub(r"^(?:please )?(?:run|do|start) (?:my )?", "", _norm(text))
    for r in load():
        if "phrase" in r["start"] and said and said == re.sub(r"^(?:run|do|start) ", "", _norm(r["start"]["phrase"])):
            return r["id"]
    return None


def cancel(tid: int | None) -> int:
    """Remove one trigger, or all. Returns how many."""
    with _lock:
        rows = load()
        keep = [r for r in rows if tid is not None and r["id"] != tid]
        _save(keep)
        return len(rows) - len(keep)


def listing() -> str:
    rows = [r for r in load() if not r.get("over")]
    if not rows:
        return "Nothing is waiting to run later."
    return "Waiting: " + "; ".join(f"{r['id']}: {say_when(r['start'])}, from \"{r['goal'][:80]}\"" for r in rows) + "."


def _loop(orch) -> None:
    while not _stop.wait(TICK):
        try:
            tick(orch)
        except Exception as e:  # noqa: BLE001
            logger.warning("trigger loop: %s", e)


def begin(orch) -> None:
    global _thread
    if (_thread is None or not _thread.is_alive()) and hasattr(getattr(orch, "cmd_queue", None), "put"):
        _stop.clear()
        _thread = threading.Thread(target=_loop, args=(orch,), name="flexie-triggers", daemon=True)
        _thread.start()
