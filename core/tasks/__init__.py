"""Flexie's task engine: a request with several linked parts becomes one checked plan that is run, proved and can be resumed.

plan.py (one model call -> linked steps) -> run.py (look-ups in parallel, actions in order) -> tools.py (results with proof);
journal.py keeps progress on disk, triggers.py starts a plan later ("at 6 pm", "when the download finishes").

``FLEXIE_TASKS=off|shadow|on`` (default on). ``shadow`` only logs the plan it would have run.
"""
from __future__ import annotations

import logging
import os
import re
import time

logger = logging.getLogger("Flexie.Tasks")


def mode() -> str:
    value = os.environ.get("FLEXIE_TASKS", "on").strip().lower()
    return value if value in ("off", "shadow", "on") else "on"


def wants(text: str, reason: str) -> bool:
    """Is this more than one plain command? ``reason`` is the gate's: several actions, or a condition, a time, an exception..."""
    from core import leftover
    from core.agent.gate import is_compound
    if mode() == "off":
        return False
    left = leftover.find(text, "app_op")                      # whatever the router guessed: "every pdf", "at 6 pm" is no plain command
    return reason == "compound" or reason.startswith("leftover ") or is_compound(text) or (left is not None and left.kind != "condition")


def direct(orch, goal: str):
    """A plan without any model call, for one exact command that only has a time or "but ask me first" added. Else None."""
    from core import leftover
    from core.tasks import triggers
    from core.tasks.plan import Plan, Step
    if not hasattr(orch, "_resolve_route"):
        return None
    start, rest = triggers.read_when(goal)
    first_ask = False
    if start is not None and triggers.check(start):
        return None
    if start is None:
        left = leftover.find(goal, orch._resolve_route(goal.strip().lower())[0])
        if left is None or left.kind != "caution" or not left.rest:
            return None
        rest, first_ask = left.rest, True
    intent, conf, _a = orch._resolve_route(rest.strip().lower())
    if conf < 0.95 or intent in ("conversational", "chat", "search", "browser_search", "reminder", "alarm") or \
            leftover.find(rest, intent) or leftover.unread(rest, intent) or leftover.mostly_unread(rest, intent):
        return None                                          # a word nobody explained: the model reads the sentence
    return Plan(goal, [Step("s1", "command", {"command": rest.strip()}, ask_first=first_ask)], start=start or {})


def fits(orch, text: str) -> bool:
    """The same question without the gate: for a sentence the danger check stopped first."""
    from core import leftover
    from core.agent import injection
    from core.agent.gate import WHOLE_SENTENCE_INTENTS, agent_mode, is_compound, llm_available
    if mode() != "on" or agent_mode() != "on" or getattr(orch, "brain", None) is None or not hasattr(orch, "_resolve_route"):
        return False
    from core.ui import mode as ui_mode
    intent = orch._resolve_route(text.strip().lower())[0]
    return bool((is_compound(text) or leftover.find(text, intent)) and intent not in WHOLE_SENTENCE_INTENTS and not ui_mode.active(orch)
                and not injection.user_utterance_is_injection(text) and llm_available())


def first(orch, text: str) -> bool:
    try:
        if not fits(orch, text):
            return False
        from core import leftover
        orch.last_command_time = time.time()
        orch.send_to_ui("STATE", "THINKING")
        left = leftover.find(text, orch._resolve_route(text.strip().lower())[0])
        return handle(orch, text, ask_first=left is not None and left.kind == "caution")
    except Exception as e:  # noqa: BLE001 - the usual question is the safe way on
        logger.warning("[TASK] could not take %r: %s: %s", text[:80], type(e).__name__, e)
        return False


def handle(orch, goal: str, ask_first: bool = False) -> bool:
    """Plan and run ``goal``. False = not a task (or no plan): nothing was done, let the usual path take it."""
    from core.tasks import plan as planner
    from core.tasks.run import Runner
    convo = getattr(orch, "convo", None)
    try:
        context = convo.prompt_text() if convo is not None else ""
    except Exception:  # noqa: BLE001
        context = ""
    last = getattr(getattr(orch, "ctx", None), "last_response", None)
    if isinstance(last, str) and last.strip():
        context = f"{context if isinstance(context, str) else ''}\nFlexie's last answer: {' '.join(last.split())[:500]}"
    from core import leftover
    left = leftover.find(goal, "app_op")
    ask_first = ask_first or (left is not None and left.kind == "caution")      # "... but show me first", whichever way it came here
    orch._planned = (goal, time.monotonic())
    t0 = time.perf_counter()
    p, why = direct(orch, goal), ""
    if p is None:
        p, why = planner.make(orch, goal, context if isinstance(context, str) else "")
    logger.info("[TASK] plan in %.1f s: %s", time.perf_counter() - t0,
                f"{p.kind} {[s.do for s in p.steps]}" if p else f"none ({why})")
    if p is None or p.kind == "single":
        return False
    if mode() == "shadow":
        logger.info("[TASK SHADOW] %s", p.dump()[:1500])
        return False
    if p.kind == "ask":
        orch.agent_pending = {"transcript": [f"USER: {goal}", "ASSISTANT_ASKED: " + p.question], "since": time.monotonic(), "query": goal,
                              "tainted": False}
        orch.speak(p.question)
        return True
    if p.start:
        orch.speak(_later(orch, p, ask_first))
        return True
    if len(p.steps) > 2 and not ask_first:
        orch.speak(f"On it, {len(p.steps)} steps.")
    report = Runner(orch, p, ask_first=ask_first).run()
    logger.info("[TASK] %s %s", report.task, report.status)
    orch.speak(report.said)
    return True


def _later(orch, p, ask_first: bool) -> str:
    """Save a plan for later. A risky one is approved now, while the user is here."""
    from core.tasks import triggers
    from core.tasks.journal import Journal
    from core.tasks.run import Runner, describe, hold
    r = Runner(orch, p)
    if not ask_first and not any(r._effect(s) == "danger" or s.ask_first for s in p.steps):
        return triggers.add(orch, p)
    j = Journal()
    task = j.start(p)
    hold(orch, j, task, [s.id for s in p.steps])
    when = triggers.say_when(p.start)
    return f"{when[0].upper()}{when[1:]} I would: " + "; ".join(describe(s, s.args) for s in p.steps) + ". Say 'confirm' to set that up, or 'cancel'."


def resume(orch, task: int | None = None, token: str = "") -> bool | None:
    """Go on with a task. None = there is no unfinished one."""
    from core.tasks.journal import Journal
    from core.tasks.run import Runner
    journal = Journal()
    saved = journal.load(task)
    if saved is None or saved["status"] in ("done", "cancelled"):
        return None
    if token and token != saved["token"]:                  # an old or invented approval
        orch.speak("That approval is no longer valid, so I did nothing.")
        return False
    if not token and task is not None:
        orch.speak("Say 'continue the task' and I will show you what is left first.")
        return False
    if saved["plan"].start:
        if not token:
            return None
        from core.tasks import triggers
        journal.status(saved["id"], "done")
        orch.speak(triggers.add(orch, saved["plan"], saved["approved"]))
        return True
    report = Runner.resume(orch, saved, journal, approved=bool(token)).run()
    orch.speak(report.said)
    return report.status in ("done", "waiting")


def cancelled(command: str) -> bool:
    """The user said no to a held task. True when ``command`` was one."""
    m = re.match(r"continue task (\d+) ok ", command or "")
    if not m:
        return False
    try:
        from core.tasks.journal import Journal
        Journal().status(int(m[1]), "cancelled")
    except Exception as e:  # noqa: BLE001
        logger.warning("cancel: %s", e)
    return True
