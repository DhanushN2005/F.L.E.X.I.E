"""Voice switch for interactive mode (core/ui): "start interactive mode" / "stop interactive mode" / "interactive status"."""
from __future__ import annotations

import re

from core.feature_registry import register
from core.ui import mode, notes

_NOTE_ADD = re.compile(r"^\s*(?:remember\s+(?:that\s+)?)?(?:in|when\s+(?:using|in))\s+(?P<app>[\w .+-]{2,30}?)\s*,\s*"
                       r"(?P<note>(?:always|never|please|use|sign|write|reply|keep|don'?t|do\s+not)\b.{3,})$", re.I)
_NOTE_LIST = re.compile(r"^\s*(?:what\s+are\s+|show\s+|list\s+)?my\s+(?P<app>[\w .+-]{2,30}?)\s+notes\W*$", re.I)
_NOTE_CLEAR = re.compile(r"^\s*(?:forget|clear|delete|remove)\s+(?:all\s+)?my\s+(?P<app>[\w .+-]{2,30}?)\s+notes\W*$", re.I)


def handle_notes(orch, command: str) -> bool:
    t = (command or "").strip()
    if (m := _NOTE_CLEAR.match(t)):
        n = notes.clear(m.group("app"))
        orch.speak(f"Forgot {n} note{'s' if n != 1 else ''} for {m.group('app')}." if n else
                   f"There were no notes for {m.group('app')}.")
        return True
    if (m := _NOTE_LIST.match(t)):
        items = notes.get(notes.program_for(m.group("app")))
        orch.speak(f"Your notes for {m.group('app')}: " + "; ".join(items) + "." if items else
                   f"You have no notes for {m.group('app')}.")
        return True
    m = _NOTE_ADD.match(t)
    if not m:
        orch.speak("Say it like 'in outlook, always sign emails as Best, Sam'.")
        return True
    try:
        notes.add(m.group("app"), m.group("note"))
    except ValueError as e:
        orch.speak(str(e))
        return True
    orch.speak(f"Noted. In {m.group('app').strip()} I'll {m.group('note').strip().rstrip('.')}; only there, and it never "
               "changes my safety rules.")
    return True


def handle(orch, command: str) -> bool:
    reply = mode.switch(orch, command)
    if reply is None:                                 # "interactive status" / "is interactive mode on"
        st = getattr(orch, "ui_mode", None)
        if not st:
            reply = "Interactive mode is off. Say start interactive mode to let me use the window in front."
        else:
            t = st.get("timings") or []
            avg = f" My last {len(t)} actions took {sum(x[1] for x in t) / len(t):.0f} milliseconds on average." if t else ""
            reply = "Interactive mode is on." + avg
    orch.speak(reply)
    return True


register("interactive_mode", handle,
         patterns=[(r"^\s*(?:please\s+)?(?:start|enable|activate|deactivate|begin|turn\s+on|switch\s+(?:on|to)|go\s+(?:into|to)|"
                    r"enter|stop|disable|turn\s+off|exit|leave|end|quit)\s+(?:the\s+)?(?:interactive|interative|interactve|intractive|interacive|interactiv|interractive|inter\s+active)(?:\s+mode)?\W*$", 0.98),
                   (r"^\s*is\s+interactive\s+mode\s+on\W*$|^\s*(?:interactive|interative|interactve|intractive|interacive|interactiv|interractive|inter\s+active)(?:\s+mode)?\s+status\W*$", 0.97),
                   (r"^\s*(?:please\s+)?(?:(?:turn|switch|put)\s+(?:the\s+)?)?(?:interactive|interative|interactve|intractive|interacive|interactiv|interractive|inter\s+active)(?:\s+mode)?\s+(?:on|off)\W*$", 0.98),
                   (r"^\s*(?:please\s+)?(?:start|enable|turn\s+on|switch\s+(?:on|to)|use|enter|go\s+into|stop|disable|"
                    r"turn\s+off|exit|leave|end)\s+(?:the\s+)?(?:guide|private|background|dry[\s-]?run)(?:\s+mode)?\s*$",
                    0.98)],
         summary="interactive mode: Flexie reads the window in front and clicks, types and scrolls in it by voice "
                 "(your mouse or keyboard pauses it, Esc twice stops it, risky buttons are confirmed)",
         effect="write", online=False, example="start interactive mode")


_SHARE = re.compile(r"^\s*(?:please\s+)?(?P<verb>stop|don'?t|do\s+not|never|allow|start)\s+(?:shar(?:e|ing)|send(?:ing)?)\s+"
                    r"(?:pictures?\s+of\s+|screenshots?\s+of\s+)?my\s+screen\s*\W*$", re.I)


def handle_share(orch, command: str) -> bool:
    from core.ui import consent
    m = _SHARE.match(command or "")
    if m and m.group("verb").lower() in ("allow", "start"):
        consent.give("Gemini")
        if getattr(orch, "ui_mode", None):
            orch.ui_mode["no_share"] = False
        orch.speak("Okay. In interactive mode I may send a picture of the screen to Gemini when I need to see it.")
        return True
    consent.withdraw()
    if getattr(orch, "ui_mode", None):
        orch.ui_mode["no_share"] = True
    orch.speak("Okay. Interactive mode sends no pictures of your screen until you allow it again.")
    return True


register("screen_consent", handle_share, patterns=[(_SHARE.pattern, 0.97)],
         summary="allow or stop interactive mode sending pictures of the screen to the online vision AI",
         effect="write", online=False, example="stop sharing my screen")


register("app_note", handle_notes,
         patterns=[(_NOTE_ADD.pattern, 0.96), (_NOTE_LIST.pattern, 0.96), (_NOTE_CLEAR.pattern, 0.96)],
         summary="notes for one app that interactive mode follows only in that app ('in outlook, always sign emails as "
                 "Best, Sam'); 'my outlook notes', 'forget my outlook notes'",
         effect="write", online=False, example="in outlook, always sign emails as Best, Dhanush")
