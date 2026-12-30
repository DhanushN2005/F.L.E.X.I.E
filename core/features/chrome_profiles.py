"""Voice commands for Chrome profiles (core/ui/chrome_profiles.py). Works in normal and interactive mode.

    "close my adya chrome" / "close chrome for naveen@kce.ac.in" / "close the personal profile"
    "open chrome with my personal profile" / "open gmail in my adya chrome"
    "which chrome profiles are open" / "list my chrome profiles"

Plain "close chrome" / "open chrome" (no profile named) are not taken here: they stay with the app commands.
"""
from __future__ import annotations

import re

from core.feature_registry import register
from core.ui import chrome_profiles as cp

_CLOSE = re.compile(r"^\s*(?:please\s+)?(?:close|quit|exit|kill|shut(?:\s+down)?)\s+(?:the\s+|my\s+)?"
                    r"(?:(?:google\s+)?chrome\s+(?:window\s+|windows\s+)?(?:for|of|with|in|using|on)\s+(?P<a>.+?)|"
                    r"(?P<b>.+?)\s+(?:google\s+)?(?:chrome|browser)(?:\s+(?:profile|window|windows))?|"
                    r"(?P<c>.+?)\s+(?:chrome\s+)?profile)\s*$", re.I)
_OPEN = re.compile(r"^\s*(?:please\s+)?(?:open|launch|start)\s+(?:(?P<url>[\w.-]+\.[a-z]{2,}\S*|gmail|g\s?chat|"
                   r"google\s+chat|chat|calendar|drive|youtube|meet)\s+(?:in|on|with|using|from)\s+(?:my\s+|the\s+)?"
                   r"(?P<a>.+?)\s+(?:chrome|browser|profile|account|id|mail\s+id|email)|"
                   r"(?:google\s+)?chrome\s+(?:with|in|for|as|using|on)\s+(?:my\s+|the\s+)?(?P<b>.+?))"
                   r"(?:\s+(?:profile|account))?\s*$", re.I)
_LIST = re.compile(r"^\s*(?:which|what|list|show)\s+(?:my\s+|all\s+)?(?:the\s+)?chrome\s+profiles?(?:\s+(?:are\s+)?open)?\W*$",
                   re.I)
_SITES = {"gmail": "mail.google.com", "gemail": "mail.google.com", "g mail": "mail.google.com",
          "mail": "mail.google.com", "email": "mail.google.com", "calendar": "calendar.google.com",
          "drive": "drive.google.com", "youtube": "youtube.com", "meet": "meet.google.com",
          "g chat": "mail.google.com/chat", "gchat": "mail.google.com/chat", "google chat": "mail.google.com/chat",
          "chat": "mail.google.com/chat"}
_THEN_OPEN = re.compile(r"\s+(?:and|then|and\s+then)\s+(?:open|go\s+to|show)\s+(?:my\s+|the\s+)?"
                        r"(?P<site>[\w.-]+(?:\.[a-z]{2,}\S*)?)(?:\s+(?:in\s+(?:that|it|there|the\s+same)|there))?\W*$", re.I)
_GENERIC = {"all", "every", "the", "google", "my", "all the", "both"}
_THIS = {"this", "that", "current", "the current", "same", "the same", "this one", "front", "the front"}


def _ask_which(orch, hits) -> bool:
    names = [p.label for p in hits[:5]]
    orch.speak("That fits several Chrome profiles: " + ", ".join(names[:-1]) + f" and {names[-1]}. "
               "Say it again with the person's name or the email.")
    return True


def handle(orch, command: str) -> bool:
    text = (command or "").strip()
    profiles = cp.load_profiles()
    if not profiles:
        orch.speak("I can't find Chrome's profile list on this PC.")
        return True
    if _LIST.match(text):
        open_ = cp.open_windows(profiles)
        if "open" in text.lower() or open_:
            if not open_:
                orch.speak("No Chrome window is open.")
            else:
                orch.speak("Open in Chrome: " + "; ".join(
                    f"{p.label} ({len(p.windows)} window{'s' if len(p.windows) > 1 else ''})" for p in open_) + ".")
        else:
            orch.speak("Your Chrome profiles: " + "; ".join(p.label for p in profiles) + ".")
        return True
    # "open chrome in X and open gmail in that": the profile, then that site in it
    then_site = ""
    t2 = _THEN_OPEN.search(text)
    if t2:
        then_site = t2.group("site")
        text = text[:t2.start()].strip()
    m = _OPEN.match(text)
    if m:
        who = (m.group("a") or m.group("b") or "").strip()
        if who.lower() in _THIS:                       # "open gmail in this chrome": the Chrome window in front
            front = cp.front_profile(profiles)
            if front is None:
                orch.speak("Chrome isn't the window in front. Click on the Chrome window you mean, or say the profile.")
                return True
            hits = [front]
        else:
            hits = cp.match(who, profiles)
        if not hits:
            orch.speak(f"I don't have a Chrome profile called '{who}'. Say 'list my chrome profiles' to hear them.")
            return True
        if len(hits) > 1:
            return _ask_which(orch, hits)
        url = m.group("url") or then_site or ""
        url = _SITES.get(url.lower(), url)
        orch.speak(f"Opening Chrome as {hits[0].label}." if cp.open_profile(hits[0], url)
                   else "I can't find Chrome on this PC.")
        return True
    m = _CLOSE.match(text)
    who = ((m.group("a") or m.group("b") or m.group("c")) if m else "") or ""
    if not who.strip() or who.strip().lower() in _GENERIC:
        return orch.handle_command("close chrome", is_subcommand=True) is not False
    if who.strip().lower() in _THIS:
        front = cp.front_profile(profiles)
        hits = [front] if front else []
        if not hits:
            orch.speak("Chrome isn't the window in front. Click on the Chrome window you mean, or say the profile.")
            return True
    else:
        hits = cp.match(who, profiles)
    if not hits:
        orch.speak(f"I don't have a Chrome profile called '{who}'. Say 'which chrome profiles are open' to hear them.")
        return True
    open_hits = [p for p in cp.open_windows(profiles) if p.folder in {h.folder for h in hits}]
    if not open_hits:
        orch.speak(f"{hits[0].label if len(hits) == 1 else who}'s Chrome isn't open.")
        return True
    if len(open_hits) > 1:
        return _ask_which(orch, open_hits)
    p = open_hits[0]
    n = len(p.windows)
    voice = getattr(orch, "voice", None)
    question = f"Close {n} Chrome window{'s' if n > 1 else ''} of {p.label}? All its tabs will close."
    if voice is None or not voice.confirm(question):
        orch.speak("Okay, I left it open.")
        return True
    cp.close_windows(p)
    orch.speak(f"Closed {p.label}'s Chrome.")
    return True


register("chrome_profile", handle,
         patterns=[(r"^\s*(?:please\s+)?(?:close|quit|exit|kill|shut(?:\s+down)?)\s+(?:the\s+|my\s+)?(?:google\s+)?chrome\s+"
                    r"(?:window\s+|windows\s+)?(?:for|of|with|in|using|on)\s+\S", 0.97),
                   (r"^\s*(?:please\s+)?(?:close|quit|exit|kill)\s+(?:the\s+|my\s+)?(?!all\b|google\b|the\b)\S.*?\s+"
                    r"(?:google\s+)?chrome(?:\s+(?:profile|window|windows))?\s*$", 0.96),
                   (r"^\s*(?:please\s+)?(?:close|quit|exit)\s+(?:the\s+|my\s+)?\S.*?\s+(?:chrome\s+)?profile\s*$", 0.96),
                   (r"^\s*(?:please\s+)?(?:open|launch|start)\s+(?:google\s+)?chrome\s+(?:with|in|for|as|using|on)\s+\S", 0.97),
                   (r"^\s*(?:please\s+)?(?:open|launch)\s+\S+\s+in\s+(?:my\s+|the\s+)?\S.*?\s+(?:chrome|browser|profile)"
                    r"(?:\s+(?:profile|account))?\s*$", 0.96),
                   (r"^\s*(?:please\s+)?(?:open|launch|start)\s+(?:gmail|g\s?chat|google\s+chat|chat|calendar|drive|youtube|"
                    r"meet|[\w.-]+\.[a-z]{2,}\S*)\s+(?:in|on|with|using|from)\s+(?:my\s+|the\s+)?\S.*?\s+(?:chrome|browser|"
                    r"profile|account|id|mail\s+id|email)\W*$", 0.97),
                   (_LIST.pattern, 0.97)],
         summary="open or close Chrome for one profile or email, and list which Chrome profiles are open",
         effect="write", online=False, example="which chrome profiles are open")
