"""Words an exact command did not use.

The keyword router says which KIND of command a sentence is, not whether it understood every word: "rename a.txt to b.txt
but show me first" matched "rename" and "show me first" was never read.

``unread`` is the rule: a command runs directly only when EVERY word in it is explained (the verb, its object, the file
name, politeness). It lists what is understood, never what to look out for, so any other wording, slang or language ("...
aber zeig es mir zuerst") counts as unread and the sentence goes to the language model, which reads the meaning.

``find`` knows the common English forms of "ask first", "if", "except" and "every". It is only a shortcut and the safety net
when no model can be reached: the orchestrator then asks or refuses instead of running half of the request.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# Commands that change something and whose own handlers know nothing about conditions, exceptions or "show me first".
# Commands that carry the user's words (notes, reminders, mail, chat) or own a schedule are not here on purpose.
ACTING = frozenset({
    "app_op", "file_op", "file_rename", "file_save", "file_delete", "power", "media",
    "save_active", "clipboard", "clipboard_mgr", "browser_control", "browser_navigate", "browser_tab", "browser_tabs",
    "camera_capture", "vision_capture", "auto_save", "mail_archive", "mail_delete", "mail_mark_read", "install_package",
    "routine_delete", "routine_run", "skill_remove", "undo", "wifi", "brightness", "mode", "job_cancel", "cancel_build",
    "file_open_with", "chrome_profile", "exit", "close_web_ui",
})

_ME = r"(?:me|us|with\s+me)"
_CAUTION = re.compile(
    r"(?:[\s,;.]*\b(?:but|and|then|please|just|also)\b)*[\s,;.]*\b(?:"
    rf"(?:show|tell|ask|warn|check|confirm|preview|let)(?:\s+{_ME})?(?:\s+(?:know|see|it|them|the\s+(?:list|changes|plan|names?|files?)|"
    r"what\s+(?:will|would|you)[\w ']{0,30}?|everything))?\s+(?:first|before(?:hand)?(?:\s+(?:you|doing|it|that|changing|deleting|renaming|"
    r"moving|closing|saving|running)\b[\w ']{0,30})?)"
    rf"|(?:after|before)\s+(?:asking|showing|telling|checking)\s*{_ME}?(?:\s+first)?"
    r"|(?:don'?t|dont|do\s+not)\s+(?:do|change|rename|delete|move|close|send|apply|run|touch)\s+(?:it|anything|them|that)\s+yet"
    r"|(?:as\s+a\s+|just\s+a\s+)?dry\s+run|(?:as|just|only)\s+(?:a\s+)?preview|preview\s+only"
    r")\s*[.!?]*$", re.I)
_CAUTION_LEAD = re.compile(
    rf"^\s*(?:please\s+)?(?:show|tell|ask|check|warn)\s+{_ME}\s+(?:first|before\s+you\s+do\s+it)[\s,;.]*(?:and|then|and\s+then|before\s+you)?\s+"
    r"|^\s*before\s+you\s+(?=\w+.*\b(?:ask|show|tell)\s+me\b)", re.I)
_CONDITION = re.compile(
    r"\b(?:if|unless|whenever|as\s+soon\s+as|once|when|until|till)\s+(?:the|my|it|its|it's|i|i'm|you|there|there's|a|an|any|no|"
    r"all|that|this|they|we|he|she|everything|nothing|nobody|someone|battery|cpu|download\w*|copy\w*|build|power|internet|wifi)\b.*$",
    re.I)
# "mute the pc after 5 minutes", "open notepad in 10 minutes", "at 6 pm close all apps": later, not now
_LATER = re.compile(r"\b(?:in|after)\s+(?:\d+|an?|half\s+an|few|some)\s*(?:sec(?:ond)?s?|min(?:ute)?s?|h(?:ou)?rs?|days?|weeks?)\b|"
                    r"\bat\s+\d{1,2}(?::\d\d)?\s*(?:am|pm|o'?clock)\b|\b(?:tomorrow|tonight|every\s+(?:day|morning|evening|night|week\w*|"
                    r"mon\w*|tue\w*|wed\w*|thu\w*|fri\w*|sat\w*|sun\w*))\b", re.I)
_OWN_TIME = frozenset({"power"})                       # "shut down in 30 minutes": its handler does that itself
_EXCEPT = re.compile(r"\b(?:except(?:\s+for)?|other\s+than|apart\s+from|excluding|but\s+(?:not|keep|leave|skip))\s+\S.*$", re.I)
_EACH = re.compile(r"\b(?:for\s+)?(?:each|every)\s+(?:one\s+of\s+)?(?:the\s+|my\s+)?\w+\b", re.I)
# After these words the sentence is content ("search what happens if it rains", "a file about when I was young")
_CONTENT = re.compile(r"\b(?:search|google|look\s+up|type|write|say|saying|play|about|containing|titled|content)\b", re.I)
_QUOTES = re.compile(r"\"[^\"\n]*\"|“[^”\n]*”|‘[^’\n]*’|(?<!\w)'[^'\n]*'(?!\w)")


@dataclass(frozen=True)
class Leftover:
    kind: str            # "caution" | "condition" | "exception" | "each"
    words: str           # the part of the sentence nobody read
    rest: str            # the command without it


def _mask(text: str) -> str:
    return _QUOTES.sub(lambda m: "\x01" * len(m.group(0)), text)


def find(text: str, intent: str) -> Leftover | None:
    """The first unread part of an acting command, or None. Quoted text is never inspected."""
    if intent not in ACTING:
        return None
    t = (text or "").strip()
    m_text = _mask(t)
    m = _CAUTION.search(m_text)
    if m and m.start() > 0:
        rest = t[:m.start()].strip(" ,;.")
        lead = _CAUTION_LEAD.match(rest)
        rest = rest[lead.end():].strip() if lead else rest
        return Leftover("caution", t[m.start():].strip(" ,;.!?"), rest)
    m = _CAUTION_LEAD.match(m_text)
    if m and m_text[m.end():].strip():
        return Leftover("caution", t[:m.end()].strip(" ,;."), t[m.end():].strip())
    for kind, rx in (("exception", _EXCEPT), ("condition", _CONDITION), ("later", _LATER), ("each", _EACH)):
        if intent == "file_save" or (kind == "later" and intent in _OWN_TIME):       # "a file named if the rain stops"
            continue
        m = rx.search(m_text)
        if m and not _CONTENT.search(m_text[:m.start()]):
            words = t[m.start():m.end()].strip(" ,;.!?")
            rest = (t[:m.start()] + t[m.end():]).strip(" ,;.")
            if kind == "condition" and not rest:          # "if it rains, close the app": the command follows the comma
                head, _, tail = words.partition(",")
                words, rest = (head.strip(), tail.strip()) if tail.strip() else (words, "")
            return Leftover(kind, words, rest)
    return None


# ───────────── is every word explained? ─────────────
_POLITE = (r"(?:(?:hey|ok|okay|hi)\s+)?(?:flexi\w*[\s,]+)?(?:(?:please|pls|plz|kindly|just|now|can\s+you|could\s+you|would\s+you|"
           r"will\s+you|i\s+want\s+(?:you\s+)?to|go\s+ahead\s+and)\s+)*")
_TAIL = r"(?:[\s,]+(?:please|pls|plz|now|for\s+me|thanks|thank\s+you|right\s+now|flexi\w*))*[\s.!?]*$"
_ITEM = (r"(?:\x01+|[a-z]:\\[^\"<>|?*]+?\.\w{1,8}|(?:[\w()&+\-.]+\s+){0,5}?[\w()&+\-.]*\.[a-z][a-z0-9]{0,7}|"
         r"[\w()&+\-]+(?:\s+[\w()&+\-]+)?)")                          # quoted, a path, "my plan.txt", or one or two words
_THING = r"(?:(?:the|this|that|my|a|an)\s+)?(?:(?:file|folder|document|directory)\s+)?(?:(?:named|called)\s+)?"
_WHERE = r"(?:\s+(?:in|on|from|at)\s+(?:the\s+|my\s+)?(?:downloads?|desktop|documents?|pictures?|videos?|music)(?:\s+folder)?)?"
_SHAPES = {
    "file_rename": re.compile(rf"^{_POLITE}rename\s+{_THING}{_ITEM}{_WHERE}\s+(?:to|as)\s+{_ITEM}{_TAIL}", re.I),
    "file_delete": re.compile(rf"^{_POLITE}(?:delete|remove|erase|trash)\s+{_THING}{_ITEM}{_WHERE}{_TAIL}", re.I),
    "power": re.compile(rf"^{_POLITE}(?:shut\s*down|power\s*off|turn\s*off|restart|reboot|lock|sleep|hibernate|log\s*(?:off|out)|"
                        r"sign\s*out|cancel|abort|stop|put)(?:\s+(?:the|my|this|to|sleep|screen|pc|computer|laptop|system|machine|"
                        r"windows|device|shut\s*down|shutdown|restart|it|off|down|in|after|\d+|an?|half|hours?|h|minutes?|mins?|"
                        rf"seconds?|secs?|at|am|pm|\d+:\d+))*{_TAIL}", re.I),
}
_SAVE_WORDS = frozenset("""save write create make generate export store put paste the this that it a an new my your me answer result
 results output content text file files document doc page note notes response reply explanation information info data html css
 python py javascript js json markdown md csv txt script code program web website named called name as to into in on at inside
 with and of from download downloads desktop documents folder drive empty blank simple replace overwrite old one existing keep
 both please pls now for thanks all last previous above""".split())
_TOPIC = re.compile(r"\b(?:about|content\s+of)\b|\bfor\s+\w|\bthat\s+\w+s\b", re.I)     # the save handler writes about a topic
_COMMON = frozenset("""the a an my this that it its please pls now for me to in on at of and with all current one thanks up down
 off out everything can could you flexie flexi hey ok just""".split())
_vocab: dict[str, frozenset] = {}


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[^\W\d_]+", text.lower()) if len(w) > 1]


def _vocabulary(intent: str) -> frozenset:
    """Every word the router's own phrases for ``intent`` use."""
    if intent not in _vocab:
        words = set(_COMMON)
        try:
            from core.agent import catalogue
            from core.router import IntentRouter
            for name, triggers, _prio in IntentRouter().intents:
                if name == intent:
                    words |= {w for t in triggers for w in _words(t)}
            cap = catalogue.get(intent)
            words |= set(_words(cap.example)) if cap else set()
            from core import feature_registry
            from core.router import _NL_COMPILED
            feat = feature_registry.get(intent)
            for source in [p.pattern for p, i, _c in _NL_COMPILED if i == intent] + \
                    [p.pattern for p, _c in (feat.patterns if feat else ())]:
                words |= set(_words(re.sub(r"\\[a-zA-Z]|\?[P:!=<]\w*", " ", source)))
        except Exception:  # noqa: BLE001 - an unknown vocabulary means "unread", which is the safe side
            pass
        _vocab[intent] = frozenset(words)
    return _vocab[intent]


def unread(text: str, intent: str) -> bool:
    """True when an acting command holds words Flexie cannot explain. No list of warning words is involved."""
    if intent not in ACTING:
        return False
    t = (text or "").strip()
    if intent == "file_open_with":                       # its pattern covers the whole sentence or does not match at all
        return False
    if intent in _SHAPES:
        return not _SHAPES[intent].match(_mask(t))
    if intent == "file_save":
        from utils.file_names import wanted_name, without_name
        body = without_name(t, wanted_name(t)[0])
        topic = _TOPIC.search(body)
        body = body[:topic.start()] if topic else body
        return any(w not in _SAVE_WORDS and not w.startswith("flexi") for w in _words(body))
    if len(t.split()) <= 3 or _whole_pattern(t, intent):
        return False
    return any(w not in _vocabulary(intent) for w in _words(t))


def _whole_pattern(t: str, intent: str) -> bool:
    """A router pattern for this intent covers the sentence from the first word to the last ("remove skill pdf-helper")."""
    try:
        from core import feature_registry
        from core.router import _NL_COMPILED
        feat = feature_registry.get(intent)
        pats = [p for p, i, _c in _NL_COMPILED if i == intent] + [p for p, _c in (feat.patterns if feat else ())]
    except Exception:  # noqa: BLE001
        return False
    return any((m := p.search(t)) and m.start() == 0 and not t[m.end():].strip(" .!?") for p in pats)


# Intents whose sentence is mostly the user's own words by nature; there the unexplained words ARE the argument.
_FREE_TEXT = frozenset({
    "remind_me", "take_note", "todo_list", "memory", "memory_system", "memory_search", "knowledge_search", "comm", "chat_app",
    "translate", "image_gen", "code_gen", "dev_build", "build_project", "sdd_build", "coding_agent", "research", "deep_research",
    "search", "browser_search", "wiki", "summarize", "play_youtube", "youtube", "conversational", "social", "schedule",
    "automation", "calendar_event", "calendar_change", "routine_create", "routine_add_step", "monitor_add", "feed_add", "alarm",
    "app_note", "qr_code", "hash", "text_stats", "voice", "job_fix", "fix_build", "dev_explain", "complex",
})


def mostly_unread(text: str, intent: str) -> bool:
    """Any other command: a trigger word matched, but most of the sentence is about something else ("call it sunny.txt"
    matched the weather). Free-text commands and sentences a router pattern covers completely are fine."""
    if intent in _FREE_TEXT or intent in ACTING or intent.startswith(("model3d", "molecule", "mail_", "calendar_")):
        return False
    words = [w for w in _words(text) if w not in _COMMON]
    unknown = [w for w in words if w not in _vocabulary(intent)]
    return len(unknown) >= 4 and len(unknown) * 2 > len(words) and not _whole_pattern((text or "").strip(), intent)


# When no model can be reached, only commands that are hard to take back stop for a question about unread words.
RISKY = frozenset({"file_rename", "file_delete", "power", "exit", "routine_delete", "skill_remove", "mail_delete"})


def check(text: str, intent: str) -> Leftover | None:
    """What must not be ignored when the command is about to run WITHOUT the language model."""
    left = find(text, intent)
    if left is None and intent in RISKY and unread(text, intent):
        return Leftover("unread", "", (text or "").strip())
    return left


def explain(left: Leftover) -> str:
    """What to tell the user when nobody could handle the unread part."""
    if left.kind == "unread":
        return f"I'm not sure I understood all of that: \"{left.rest}\". I have not done anything yet."
    if left.kind == "caution":
        return f"You asked me to check first. I would do this: {left.rest}."
    if left.rest and left.kind == "later":
        return f"I can't do that later (\"{left.words}\") yet. I can only do this right now: {left.rest}."
    if not left.rest:
        return f"I can't handle \"{left.words}\" yet, so I changed nothing."
    if left.kind == "condition":
        return f"I can't wait for or check \"{left.words}\" yet. I can only do this right now: {left.rest}."
    return f"I understood \"{left.rest}\", but I can't do the part \"{left.words}\" yet, so I changed nothing."
