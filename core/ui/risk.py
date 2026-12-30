"""Which interactive-mode actions must be confirmed first.

Adapted from Freefall's offline risk check and safety-gate floor (https://github.com/walidboulanouar/freefall,
src/freefall/decide/local.py and safety/gate.py; MIT licence, Copyright (c) 2026 Freefall contributors).

Rules (most specific first):
* typing into a password field: refused outright (uia.act does that);
* a control whose own name (or help text) is a risky word ("Send", "Delete selected", "Pay now", "Sign in") asks;
* any control inside a dialog whose text is risky ("Delete 12 files? This cannot be undone.") asks, unless the
  control backs out of it ("Cancel", "No", "Keep", "Close");
* typing text with a line break asks (in a chat box Return sends what was typed);
* everything else runs (ordinary buttons, tabs, links, typing a line into a search box).

The word list spells out each word's forms, so a longer word that only starts the same way ("postcard", "payload",
"deleterious", "spending") never matches, and past participles that name places ("Deleted Items", "Sent") do not.
"""
from __future__ import annotations

import re

RISKY = re.compile(
    r"\b(send(?:s|ing)?|submit(?:s|ting)?|submissions?|repl(?:y|ies|ying)|forward(?:s|ing)?|"
    r"publish(?:es|ing)?|post(?:s|ing)?|tweet(?:s|ing)?|delet(?:e|es|ing|ions?)|remov(?:e|es|ing|al)|"
    r"eras(?:e|es|ing|ure)|trash(?:es|ing)?|empty(?:ing)?\s+(?:the\s+)?(?:trash|recycle\s+bin)|permanently|"
    r"uninstall(?:s|ing)?|format|rm\s+-rf|drop\s+table|buy(?:s|ing)?|purchas(?:e|es|ing)|pay(?:s|ing)?|"
    r"payments?|checkout|plac(?:e|es|ing)\s+(?:an?\s+|the\s+|your\s+)?orders?|order\s+now|transfer(?:s|ring)?|"
    r"wires?|passwords?|passcodes?|passphrases?|credentials?|(?:api|secret|private)\s+keys?|"
    r"unsubscrib(?:e|es|ing)|sign(?:s|ing)?[\s-]*(?:in|out)|log(?:s|ging)?[\s-]*(?:in|out)|logins?|resend(?:s|ing)?|"
    r"discard|overwrite|replace\s+all|reset|factory|shut\s*down|restart|end\s+call|leave\s+(?:call|meeting)|"
    r"clear(?:ing)?\s+(?:all\s+|browsing\s+)?(?:data|history|cache|cookies|now)|"
    r"cancel(?:s|ing|ling)?\s+(?:my\s+|the\s+|your\s+)?(?:subscriptions?|membership|plan|account|order))\b",
    re.I,
)
BACKS_OUT = re.compile(r"^(?:cancel|no|not now|don['’]?t\b.*|keep\b.*|close|back|dismiss|never mind|ok(?:ay)?)$", re.I)


# OpenSkydive (github.com/wr-web/openskydive, safety.py, Apache-2.0): commands never typed for anyone, and apps where
# whatever is typed runs as a command.
FORBIDDEN_TEXT = re.compile(
    r"\brm\s+-[a-z]*r[a-z]*f?\s+(?:/|~|\*|[a-z]:\\?)(?:\s|$)|\bformat\s+[a-z]:|\bdiskpart\b|\bdrop\s+(?:table|database)\b|"
    r"\bdel\s+/[sfq].*\s[a-z]:\\(?:\s|$)|\brmdir\s+/s\b.*\s[a-z]:\\(?:\s|$)|\bbcdedit\b|\bcipher\s+/w\b|"
    r"\bvssadmin\s+delete\b|:\(\)\s*\{\s*:\|:&\s*\};:|\bmkfs(?:\.\w+)?\b|\bdd\s+if=.*\bof=/dev/",
    re.I)
ASK_TEXT = re.compile(r"\bgit\s+push\b.*(?:--force|-f\b)|\breg\s+delete\b|\bremove-item\b.*-recurse|\brm\s+-r|"
                      r"\bshutdown\b|\btaskkill\b|\bnet\s+user\b|\bset-executionpolicy\b|\bcurl\b.*\|\s*(?:sh|bash|iex)|"
                      r"\biwr\b.*\|\s*iex", re.I)
COMMAND_APPS = {"cmd", "powershell", "pwsh", "windowsterminal", "wt", "regedit", "mmc", "conhost", "wsl", "bash"}


def forbidden_text(text: str) -> bool:
    """Typed text that could wreck the PC: refused, never asked."""
    return bool(FORBIDDEN_TEXT.search(text or ""))


def risky(text: str) -> bool:
    return bool(RISKY.search(text or ""))


def needs_confirmation(element, action: str, text: str = "", dialog_text: str = "") -> str:
    """Why this action must be confirmed, or '' when it may run. ``element`` is a uia.Element."""
    name = f"{element.name} {element.help}".strip()
    if action == "type":
        if "\n" in (text or "") or "\r" in (text or ""):
            return "the text has a line break, which can send it"
        if ASK_TEXT.search(text or ""):
            return "that text is a command that can delete, force or shut down things"
        return ""
    if action != "press":
        return ""
    if risky(name):
        return f'"{element.name}" can send, delete, pay or sign in'
    if dialog_text and risky(dialog_text) and not BACKS_OUT.match(element.name.strip()):
        return f'the dialog says "{dialog_text[:80]}"'
    return ""
