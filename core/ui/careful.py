"""Extra care on screen while the local model stands in for the online ones.

Measured with evals/ui_practice.py: the small local model does the job and then keeps pressing. "Take Ben off the team"
removed all three people. So while it is the one deciding:

* it gets one action at a time, never a list;
* a control the request does not point at, or one already pressed in this run, is confirmed by the user first;
* after every action it is asked one small question, "is anything still missing?", and the run ends when nothing is.

What counts as "pointed at" is worked out from the controls on screen, not from a list of words: a control must share a
word with the request, and no other control of its kind may fit the request better ("red mug" -> Add red mug, not Add blue
mug). When that cannot be told (another language, a button called OK) the user is asked, which is the safe side.
"""
from __future__ import annotations

import json
import re

AGAIN = "I already pressed"
PRESSES = ("ui_press", "ui_click", "ui_select")
CHECK_SYSTEM = ("You check whether a request was carried out in a window. You get the request, the actions already done and "
                "the window as it is now. Do only what the request says; nothing extra is needed. Reply with JSON only: "
                '{"missing": "<the part of the request not done yet, or nothing>", "done": true or false}')
_SMALL = frozenset("a an the to in on of at for my me it is be i and or with this that please want can you do go your".split())


def words(text: str) -> set[str]:
    return {w for w in re.findall(r"\w+", (text or "").casefold()) if w not in _SMALL and (len(w) > 1 or w.isdigit())}


def _same(a: str, b: str) -> bool:
    """The same word, also with another ending (book / books, refresh / refreshed)."""
    if a == b:
        return True
    n = min(len(a), len(b))
    return n >= 4 and a[:max(4, n - 2)] == b[:max(4, n - 2)]


def fit(name: str, request: str) -> int:
    """How many words of the control's name the request contains."""
    said = words(request)
    return sum(1 for w in words(name) if any(_same(w, s) for s in said))


def _hits(name: str, request: str) -> set[str]:
    said = words(request)
    return {s for s in said if any(_same(w, s) for w in words(name))}


def question(tool: str, args: dict, snap, did: list, request: str) -> str:
    """What to ask before this action ('' = go ahead)."""
    if tool == "ui_go":
        host = re.sub(r"^https?://(?:www\.)?", "", str(args.get("url", "")).lower()).split("/")[0]
        return "" if any(_same(p, s) for p in host.split(".")[:-1] for s in words(request)) else \
            f"You didn't mention '{host}'. Should I open it?"
    if tool not in PRESSES or snap is None:
        return ""
    el = snap.get(int(args["id"])) if str(args.get("id", "")).lstrip("-").isdigit() else None
    if el is None:
        return "I can't tell what is at that spot. Should I click it?" if tool == "ui_click" else ""
    name = el.name or el.role
    if tool == "ui_press" and any(a["kind"] == "press" and (a["role"], a["name"], a["aid"]) ==
                                  (el.role, el.name, el.automation_id) for a in did):
        return f"{AGAIN} '{name}'. Should I press it again?"
    asked = request + " " + str(args.get("option", "")) if tool == "ui_select" else request
    mine = fit(el.name, asked)
    if tool == "ui_select" and mine == 0 and fit(str(args.get("option", "")), request):
        return ""                                       # "make it green": the option is what was asked for
    others = [e for e in snap.elements if e.role == el.role and e.name != el.name]
    best = max((fit(e.name, request) for e in others), default=0)
    twin = any(fit(e.name, request) == mine and _hits(e.name, request) == _hits(el.name, request) for e in others)
    if mine == 0 or mine < best or (twin and tool != "ui_select"):       # "a green mug": blue and red fit equally, so neither does
        return f"You didn't mention '{name}'. Should I use it?"
    return ""


def still_open(request: str, did: list, snap) -> str:
    """A button (box, link...) nobody used yet that fits a part of the request no used control or typed text covers:
    "type my name and save" is not done while "Save profile" was never pressed. '' when there is none. This does not
    depend on the model, which was seen to say "nothing is missing" there."""
    used = " ".join(f"{a['name']} {a['text']}" for a in did)
    left = {w for w in words(request) if not any(_same(w, u) for u in words(used))}
    names = {a["name"] for a in did}
    for e in snap.elements:
        if e.role in ("button", "checkbox", "combobox", "edit", "link", "menuitem", "tabitem", "radio") and e.enabled and \
                e.name and e.name not in names and any(_same(w, n) for w in left for n in words(e.name)):
            return e.name
    return ""


def finished(brain, request: str, done: str, table: str) -> bool:
    """Ask the local model whether anything of the request is still missing. False when it cannot say."""
    ask = getattr(brain, "_ask_local_engine", None)
    if not callable(ask) or not done:
        return False
    prompt = f'Request: "{request}"\nAlready done, in this order: {done}\nThe window now:\n{table[:4000]}\n\nJSON:'
    try:
        reply = ask(prompt, CHECK_SYSTEM, 80, timeout=60.0)
        m = re.search(r"\{.*\}", str(reply or ""), re.S)
        return bool(m) and json.loads(m.group(0)).get("done") is True
    except Exception:  # noqa: BLE001
        return False
