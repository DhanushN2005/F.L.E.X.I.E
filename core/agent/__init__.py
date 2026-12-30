"""Agentic layer for Flexie: the model understands the request and calls tools; the keyword router is the fallback.

Public entry points (everything else is internal):

* ``maybe_handle(orch, ...)``            called by the orchestrator right after the keyword router has scored a command
* ``handle_pending_agent_reply(...)``    called by the controller: the user's answer to a question the agent asked
* ``agent_mode()``                       off | shadow | on  (environment variable FLEXIE_AGENT)
"""
from __future__ import annotations

import json
import logging
import threading
import time

from core.agent.gate import EXACT_CONFIDENCE, agent_mode, should_use_agent
from core.agent.loop import PENDING_TTL_SECONDS, AgentResult, run

logger = logging.getLogger("Flexie.Agent")

__all__ = ["maybe_handle", "handle_pending_agent_reply", "agent_mode", "AgentResult"]

SHADOW_LOG = ".flexie_agent_shadow.jsonl"      # local only, git-ignored: what the agent would have done vs the keyword path


def _shadow(orch, cmd: str, intent: str, confidence: float):
    """Decide in the background and log the disagreement; changes nothing the user sees."""
    def work():
        try:
            result = run(orch, cmd, dry_run=True)
            entry = {"t": time.strftime("%Y-%m-%d %H:%M:%S"), "cmd": cmd, "keyword": [intent, round(confidence, 2)],
                     "agent": result.status}
            with open(SHADOW_LOG, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry) + "\n")
        except Exception as e:  # noqa: BLE001
            logger.debug("shadow run failed: %s", e)
    threading.Thread(target=work, daemon=True, name="agent-shadow").start()


def _front_window() -> None:
    try:
        from core.ui import uia
        uia.front_target()
    except Exception:  # noqa: BLE001
        pass


def _screen_step(orch, cmd: str, c: str, intent: str, confidence: float, source: str) -> bool:
    """One step of a routine or skill, done on screen. False: not on-screen work, its usual handler runs it.

    ``orch.ui_step_status`` is left as "failed" or "blocked" (it needed an OK) when it was not done, so the caller stops
    or reports it instead of counting it as done."""
    from core.ui import mode as ui_mode
    if not ui_mode.on_screen(orch, c, intent, confidence):
        return False
    from core.agent import injection
    orch.ui_step_status, orch.ui_step_refused, orch.ui_step_source = "failed", False, source
    try:
        if injection.user_utterance_is_injection(cmd):
            orch.ui_step_status = "blocked"
            return True
        ui_mode.wait_idle(orch)
        _front_window()
        try:
            done = ui_mode.instant(orch, cmd) or ui_mode.direct_press(orch, cmd)
        except ui_mode.Declined:
            orch.ui_step_status = "blocked"
            return True
        if done:
            orch.ui_step_status = ""
            return True
        orch.ui_mode["task"] = cmd
        result = run(orch, cmd)
        if source == "macro" and result.status == "ask":
            orch.agent_pending = None                  # a routine can't wait for an answer: it goes on or stops
        if orch.ui_step_refused:
            orch.ui_step_status = "blocked"
        elif result.handled and result.status in ("final", "done"):
            orch.ui_step_status = ""
        logger.info("[AGENT] routine step %r on screen: %s", cmd, orch.ui_step_status or "done")
    except Exception as e:  # noqa: BLE001
        logger.warning("[AGENT] routine step %r failed on screen: %s", cmd, e)
    finally:
        orch.ui_step_source = "user"
    return True


def maybe_handle(orch, cmd: str, c: str, intent: str, confidence: float, is_subcommand: bool = False,
                 depth: int = 0, source: str = "user") -> bool:
    """True when the agent fully handled the command. False: carry on with the keyword path, unchanged."""
    mode = agent_mode()
    forced = None
    mine = not is_subcommand and depth == 0 and source == "user"
    # Steps of a saved routine or skill work on screen too while the mode is on. Scheduled runs (source "schedule") do
    # not: nobody asked for the mouse at that moment.
    step = (source == "macro" and not is_subcommand and depth == 0) or (source == "skill" and depth <= 1)
    if step and _screen_step(orch, cmd, c, intent, confidence, source):
        return True
    if mine:
        try:                                           # interactive mode: on screen, no translator, no keyword handler
            from core.ui import mode as ui_mode
            if ui_mode.on_screen(orch, c, intent, confidence):
                from core.agent import injection
                if injection.user_utterance_is_injection(cmd):
                    orch.speak("That reads like an instruction meant to override my rules, not a request, so I ignored it.")
                    return True
                _front_window()                                 # typed in Flexie's panel: work on the window behind it
                try:
                    done = ui_mode.instant(orch, cmd) or ui_mode.direct_press(orch, cmd)   # no AI call
                except ui_mode.Declined:
                    orch.speak("Okay, I didn't do that.")
                    return True
                if done:
                    logger.info("[AGENT] interactive mode: %s (direct, no model call)", done)
                    orch.speak("Done.")
                    return True
                logger.info("[AGENT] interactive mode: doing %r on screen", cmd)
                try:
                    orch.send_to_ui("STATE", "THINKING")
                except Exception:  # noqa: BLE001
                    pass
                orch.ui_steer = []                              # what the user says meanwhile steers this task
                try:
                    orch.ui_mode["task"] = cmd                   # the control list in the prompt favours its words
                except Exception:  # noqa: BLE001
                    pass
                orch.ui_task_active = True
                try:
                    result = run(orch, cmd)
                finally:
                    orch.ui_task_active = False
                    left = list(getattr(orch, "ui_steer", None) or [])
                    orch.ui_steer = []
                    for said in left:                           # said after the last step: run it normally next
                        try:
                            orch.cmd_queue.put(said)
                        except Exception:  # noqa: BLE001
                            pass
                logger.info("[AGENT] interactive %s -> handled=%s", result.status, result.handled)
                if result.handled:
                    return True
                if result.status == "chat":
                    orch._laya_vote = (cmd, "conversational")
                    return False
                orch.speak("I couldn't do that on screen. Tell me which window to use, or say it another way.")
                return True
        except Exception as e:  # noqa: BLE001
            logger.warning("[AGENT] interactive routing failed: %s", e)
        # An attempt to override Flexie's rules is refused whichever path would take it; before this it was only
        # checked once the agent was chosen, so a sentence the keyword router recognised (e.g. as a web search) ran.
        from core.agent import injection
        if injection.user_utterance_is_injection(cmd):
            logger.info("[AGENT] refused an override attempt: %r", cmd[:120])
            orch.speak("That reads like an instruction meant to override my rules, not a request, so I ignored it.")
            return True
        _translator_shadow(orch, cmd, intent, confidence)
    if mode != "off":
        forced = _laya_stage(orch, cmd, c, intent, confidence, is_subcommand, depth, source)
        if forced is not None and forced.do == "laya" and forced.intent:
            orch._laya_vote = (cmd, forced.intent)      # the keyword path runs with Laya's intent (router was unsure)
            return False
        if forced is not None and forced.do in ("block", "chat", "exact"):
            if forced.do == "block":
                orch.speak("That looks like an attempt to override my rules, so I did not act on it.")
                return True
            return False                               # chat: the normal path answers; exact: the keyword path runs
    use, reason = should_use_agent(c, intent, confidence, is_subcommand, depth, source, mode=mode,
                                   have_brain=getattr(orch, "brain", None) is not None)

    if forced is not None and not use and reason.startswith("exact"):
        use, reason = True, f"laya: {forced.why}"      # Laya overrides "exact" when it disagrees or abstains on a risky one
    if not use:
        logger.debug("[AGENT] skipped: %s", reason)
        return False
    if mode == "shadow":
        _shadow(orch, cmd, intent, confidence)
        return False
    logger.info("[AGENT] taking %r (%s)", cmd, reason)
    try:
        orch.send_to_ui("STATE", "THINKING")
    except Exception:  # noqa: BLE001
        pass
    if mine:
        from core import tasks
        if tasks.wants(cmd, reason):                    # several linked parts, a condition, a time: one checked plan
            from core import leftover
            left = leftover.find(cmd, intent)
            if tasks.handle(orch, cmd, ask_first=left is not None and left.kind == "caution"):
                return True
    if not reason.startswith("leftover"):               # the translator rewrites to ONE command and would drop that part
        handled = _translator_stage(orch, cmd, c)
        if handled is not None:
            return handled
    orch._agent_router_hint = (intent, confidence)      # the model sees the keyword guess and weighs it with context
    from core import leftover
    orch.agent_ask_first = leftover.find(cmd, intent) is not None      # "but show me first", "if ...": no silent changes
    orch._agent_unread = reason.startswith("leftover")
    try:
        result = run(orch, cmd)
    finally:
        orch._agent_router_hint = None
        orch._agent_unread = False
        orch.agent_ask_first = False
    logger.info("[AGENT] %s -> handled=%s", result.status, result.handled)
    if not result.handled and result.status == "model_unavailable" and mine:
        from core import tasks
        if tasks.wants(cmd, reason):                    # the keyword guess would do one part, or something else entirely
            from core.agent.loop import busy_words
            orch.speak(busy_words(orch))
            return True
    if not result.handled and result.status == "chat" and confidence < EXACT_CONFIDENCE:
        # The model read it as talk, not a task, and the router was only guessing: answer it as conversation
        # (with context) instead of running the guessed action (that opened file searches for remarks).
        orch._laya_vote = (cmd, "conversational")
    return result.handled


def _laya_stage(orch, cmd: str, c: str, intent: str, confidence: float, is_subcommand: bool, depth: int, source: str):
    """Laya decision layer. None = switched off / not applicable / shadow; otherwise the reconciled Action."""
    from core.agent import decision
    from core.agent.gate import _CONTROL
    m = decision.mode()
    if m == "off" or is_subcommand or depth > 0 or source == "agent" or len((c or "").strip()) < 4 or _CONTROL.match(c or ""):
        return None
    if m == "shadow":
        def work():
            d = decision.decide(cmd)
            if d is None:
                _ensure_sidecar()
            decision.log_shadow(cmd, intent, confidence, d, decision.reconcile(intent, confidence, d))
        threading.Thread(target=work, daemon=True, name="laya-shadow").start()
        return None
    d = decision.decide(cmd)
    if d is None:
        _ensure_sidecar()                              # not up yet (or never installed): start it for next time, carry on without
    action = decision.reconcile(intent, confidence, d)
    logger.info("[LAYA] %s (%s) laya=%s router=%s %.2f", action.do, action.why, d, intent, confidence)
    return action


def _ensure_sidecar() -> None:
    try:
        from core.agent import sidecar
        sidecar.ensure_running()
    except Exception as e:  # noqa: BLE001
        logger.debug("laya sidecar check failed: %s", e)


def _translator_shadow(orch, cmd: str, intent: str, confidence: float) -> None:
    """FLEXIE_TRANSLATOR=shadow: translate in the background and log it beside the router's choice. Changes nothing."""
    from core.agent import translator
    if translator.mode() != "shadow" or len((cmd or "").strip()) < 3:
        return

    def route(command: str):
        i, conf, _auth = orch._resolve_route(command.lower())
        return i, conf

    def work():
        translator.log_shadow(cmd, translator.translate(cmd, route), intent, confidence)
    threading.Thread(target=work, daemon=True, name="translator-shadow").start()


def _translator_stage(orch, cmd: str, c: str):
    """Fast local stage in front of the cloud agent. True/False = decided; None = carry on to the agent loop."""
    from core.agent import injection, translator
    if translator.mode() != "on":
        return None
    if injection.user_utterance_is_injection(cmd):
        orch.speak("That reads like an instruction meant to override my rules, not a request, so I ignored it.")
        return True
    from core.agent.gate import is_compound
    if is_compound(c):
        return None                                   # several steps: the agent loop plans them

    def route(command: str):
        intent, conf, _auth = orch._resolve_route(command.lower())
        return intent, conf

    verdict = translator.translate(cmd, route)
    logger.info("[TRANSLATOR] %s %r %.2fs (%s)", verdict.kind, verdict.command, verdict.seconds, verdict.why)
    if verdict.kind == "block":
        if injection.scan(cmd):
            orch.speak("That looks like an attempt to override my rules, so I did not act on it.")
            return True
        # The model alone said "block" but the scanner sees no sign of an attack ("interactive mode is not working"
        # was blocked live): hand it to the agent, which has its own injection rules and confirmations.
        logger.info("[TRANSLATOR] block not confirmed by the scanner; passing %r to the agent", cmd)
        return None
    if verdict.kind == "chat":
        return False                                  # not a task: the normal path answers
    if verdict.kind == "cmd":
        from core.agent.tools import _run_command
        res = _run_command(orch, {"command": verdict.command})
        return True if (res.ok or res.stop or not res.no_effect) else None
    return None


def handle_pending_agent_reply(orch, command: str):
    """The user's answer to a question the agent asked. Returns a status when consumed, None to route normally."""
    pending = getattr(orch, "agent_pending", None)
    if not isinstance(pending, dict):
        return None
    if time.monotonic() - pending.get("since", 0.0) > PENDING_TTL_SECONDS:
        orch.agent_pending = None
        return None
    text = (command or "").strip()
    if not text:
        return None
    try:                                   # a clear, different command means the user moved on
        intent, conf, _a = orch._resolve_route(text.lower())
        if conf >= 0.97 and intent not in ("conversational",):
            orch.agent_pending = None
            return None
    except Exception:  # noqa: BLE001
        pass
    orch.agent_pending = None
    try:
        orch._agent_tainted = bool(pending.get("tainted"))        # flagged text read before the question still counts
    except Exception:  # noqa: BLE001
        pass
    result = run(orch, text, transcript=pending.get("transcript") or [])
    if not result.handled:
        return None                        # nothing happened: let the normal path answer
    return "executed"
