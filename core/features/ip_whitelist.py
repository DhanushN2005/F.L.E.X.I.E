"""Daily IP whitelisting through a Google Chat bot, done on screen the way the user does it by hand.

    "whitelist my ip"                 -> asks: db whitelist, whitelist vm, or both?
    "whitelist my ip for db"          "whitelist my ip for vm"          "whitelist my ip for both"
    "whitelist my ip for db dry run"  -> reads everything and says the message, types and sends nothing

What it does (no AI call, no API of the bot, nothing bypassed):
1. finds the Chrome window of the work profile (or opens it) and the whitelisting space;
2. reads the Keep note next to the chat ("db whitelist": targetIp / developerIp / cloud lines) exactly as written;
3. puts today's public IP after "developerIp:" and keeps every other line as it is;
4. types "@<bot> <note title>" and picks the bot from Chat's suggestion list (a real mention), then the lines with
   Shift+Enter (in Chat, Enter sends);
5. reads the box back and compares it with the note, asks "Send it?", presses Send, waits for "Operation Complete".

Settings (in .env, so nothing about the space is in the code):
    FLEXIE_IPWL_URL       the space's address, e.g. https://mail.google.com/mail/u/0/#chat/space/AAAA...
    FLEXIE_IPWL_BOT       the bot's name (default ip-whitelist-bot)
    FLEXIE_IPWL_PROFILE   words that find the Chrome profile (default adya)
    FLEXIE_IPWL_NOTES     the note titles, comma separated (default "db whitelist,whitelist vm")
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
import urllib.request

from core.feature_registry import register

logger = logging.getLogger("Flexie.IPWhitelist")

_TRIGGER = re.compile(
    r"^\s*(?:please\s+|hey\s+flexie\s+)?(?:(?:do|run|start)\s+(?:the\s+|my\s+)?ip\s+whitelist(?:ing)?|ip\s+whitelist(?:ing)?|"
    r"whitelist\s+(?:my\s+)?(?:public\s+)?ip(?:\s+address)?)(?:\s+(?:for|on|in|to)\s+(?P<which>[a-z ,&]+?))?"
    r"(?P<dry>\s*,?\s*(?:as\s+a\s+)?(?:dry\s*run|test(?:\s+run)?|just\s+show\s+me))?\W*$", re.I)
# "whitelist 4.240.1.2 and 20.1.1.1 to my ip using db whitelist": the user's own target IPs instead of the note's
_TARGETS = re.compile(
    r"^\s*(?:please\s+)?whitelist\s+(?:(?:this|these|the)\s+)?(?:(?:target\s+)?ips?\s+)?(?P<targets>\d{1,3}(?:\.\d{1,3}){3}(?:\s*(?:,|and|&)?\s*\d{1,3}(?:\.\d{1,3}){3})*)"
    r"\s+(?:to|for|with|against|on)\s+my\s+(?:public\s+)?ip(?:\s+address)?(?:\s*,?\s*(?:using|use|with|in|on|for|via)\s+"
    r"(?:the\s+)?(?P<which>[a-z ,&]+?))?(?P<dry>\s*,?\s*(?:as\s+a\s+)?(?:dry\s*run|test(?:\s+run)?))?\W*$", re.I)
# "can you whitelist my ip in google chat of adya account for db?": any sentence that asks to whitelist my IP
_LOOSE = re.compile(r"^(?=.*\bwhitelist(?:ing)?\b)(?=.*\b(?:my|our)\s+(?:public\s+)?ip\b)(?!.*\b(?:how|what\s+is|why|tag|ask|tell|message|remind|mention|request)\b).{0,160}$",
                    re.I)
_IPV4 = re.compile(r"^(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)$")
_DEV = re.compile(r"^(?P<key>\s*developer\s*ip)\s*:\s*(?P<val>.*)$", re.I)
_TARGET = re.compile(r"^\s*target\s*ip\s*:", re.I)
_ERROR = re.compile(r"\b(?:error|failed|failure|denied|invalid|not\s+allowed|unauthori[sz]ed|exception)\b", re.I)

STEP_WAIT = 0.6
LOAD_TIMEOUT = 20.0
REPLY_TIMEOUT = 45.0
CAP = 400                      # controls read in one go: the Keep notes come after the whole chat


def settings() -> dict:
    notes = os.environ.get("FLEXIE_IPWL_NOTES", "db whitelist,whitelist vm")
    return {"url": os.environ.get("FLEXIE_IPWL_URL", "").strip(),
            "bot": os.environ.get("FLEXIE_IPWL_BOT", "ip-whitelist-bot").strip().lstrip("@"),
            "profile": os.environ.get("FLEXIE_IPWL_PROFILE", "adya").strip(),
            "notes": [n.strip() for n in notes.split(",") if n.strip()]}


def which_notes(words: str, titles: list[str]) -> list[str] | None:
    """The note titles a phrase means ("db", "vm", "both"), or None when it does not say."""
    w = (words or "").lower()
    if not w.strip():
        return None
    if re.search(r"\b(?:both|all|every(?:thing)?|everywhere)\b", w):
        return list(titles)
    picked = []
    for t in titles:
        tl = t.lower()
        if ("db" in tl and re.search(r"\b(?:db|database|data\s*base)\b", w)) or \
                ("vm" in tl and re.search(r"\b(?:vm|vms|virtual\s+machines?|machine)\b", w)) or tl in w:
            picked.append(t)
    return picked or None


def public_ip() -> str | None:
    """Today's public IPv4 address (the same service as Flexie's "what is my IP")."""
    for url in ("https://api.ipify.org?format=json", "https://api4.ipify.org?format=json"):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Flexie/2.0"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                ip = str(json.loads(resp.read().decode()).get("ip", "")).strip()
            if _IPV4.match(ip):
                return ip
        except Exception as e:  # noqa: BLE001
            logger.debug("public ip via %s failed: %s", url, e)
    return None


def set_targets(lines: list[str], targets: list[str]) -> list[str]:
    """The note's lines with the targetIp values replaced by ``targets`` (the key keeps the note's spelling)."""
    out = []
    for line in lines:
        m = re.match(r"^(?P<key>\s*target\s*ip)\s*:", line, re.I)
        out.append(f"{m.group('key').strip()}: {','.join(targets)}" if m else line)
    return out


def fill_developer_ip(lines: list[str], ip: str) -> list[str]:
    """The note's lines with ``ip`` after "developerIp:" (the key keeps the note's spelling). ValueError if the note
    has no developerIp line or no targetIp line."""
    if not any(_TARGET.match(line) for line in lines):
        raise ValueError("the note has no targetIp line")
    out, done = [], False
    for line in lines:
        m = _DEV.match(line)
        if m and not done:
            out.append(f"{m.group('key').strip()}: {ip}")
            done = True
        else:
            out.append(line.strip())
    if not done:
        raise ValueError("the note has no developerIp line")
    return out


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9.:,@-]", "", (s or "").lower())


def matches_draft(expected: list[str], typed: str) -> bool:
    """Does the text in the box hold every expected line (spacing and line breaks aside)?"""
    have = _norm(typed)
    return bool(have) and all(_norm(line) in have for line in expected)


# ------------------------------------------------------------------------------------------------ reading the screen
def _full_name(e) -> str:
    try:
        return " ".join(str(e.com.CurrentName or "").split()) or e.name
    except Exception:  # noqa: BLE001
        return e.name


def keep_panel(snap):
    docs = [e for e in snap.elements if e.role == "document" and e.name.strip().lower() == "keep"]
    return docs[0] if docs else None


NOTE_LINE_GAP = 15             # pixels between lines of one note; note cards are ~30 apart


def read_note(snap, title: str, others=()) -> list[str] | None:
    """The lines of the Keep note called ``title`` (side panel), exactly as shown; None when it is not there."""
    panel = keep_panel(snap)
    if panel is None:
        return None
    L, T, R, B = panel.rect
    texts = sorted((e for e in snap.elements if e.role == "text" and L <= e.center[0] <= R and T <= e.center[1] <= B),
                   key=lambda e: (e.rect[1], e.rect[0]))
    for i, e in enumerate(texts):
        if _full_name(e).strip().lower() != title.lower():
            continue
        lines, last_bottom = [], e.rect[3]
        for nxt in texts[i + 1:]:
            if nxt.rect[1] - last_bottom > NOTE_LINE_GAP:   # a gap: the next note card
                break
            name = _full_name(nxt).strip()
            if name.lower() in ("notes", "keep") or name.lower() in {o.lower() for o in others}:
                break
            lines.append(name)
            last_bottom = nxt.rect[3]
            if len(lines) >= 12:
                break
        return lines
    return None


def composer(snap):
    """The message box of the open chat (the edit near the bottom with the Send button next to it)."""
    send = next((e for e in snap.elements if e.role == "button" and e.name.lower() == "send message"), None)
    edits = [e for e in snap.elements if e.role in ("edit", "document") and e.rect[1] > 300 and
             "search" not in e.name.lower() and "address" not in e.name.lower()]
    if send is not None:
        edits = [e for e in edits if abs(e.center[1] - send.center[1]) < 60] or edits
    return max(edits, key=lambda e: e.rect[1], default=None), send


def uia_interrupted():
    from core.ui import uia
    return uia.Interrupted


def box_has_text(snap, box, send) -> bool:
    """Is something already typed in the message box? Google Chat greys out Send while the box is empty, which is
    more reliable than the box's reported value (Chrome sometimes reports a nearby message as the box's value)."""
    if send is not None:
        return bool(send.enabled)
    v = _norm(box.value or "")
    if not v or v == _norm(box.name):
        return False
    others = {_norm(e.name) for e in snap.elements if e is not box and e.name}
    return not any(v in o or o in v for o in others if len(o) > 8)       # a message on screen, misread as the box


# ------------------------------------------------------------------------------------------------ the run
class Abort(RuntimeError):
    """Stop the routine and tell the user why (nothing was sent)."""


class Runner:
    def __init__(self, orch, cfg: dict, dry: bool):
        self.orch, self.cfg, self.dry = orch, cfg, dry
        self.hwnd = 0

    # --- helpers
    def say(self, text: str) -> None:
        try:
            self.orch.speak(text)
        except Exception:  # noqa: BLE001
            logger.info("[IPWL] %s", text)

    def guard(self) -> None:
        """Between steps: the user's mouse / keyboard pauses (up to 15 s), Esc twice or 'stop' ends the routine."""
        from core.ui import mode
        if not mode.active(self.orch):
            raise Abort("interactive mode was stopped")
        stop = getattr(self.orch, "stop_event", None)
        if stop is not None and stop.is_set():
            raise Abort("you stopped it")
        t0 = time.monotonic()
        while mode._paused(self.orch):
            if time.monotonic() - t0 > 15:
                raise Abort("you are using the computer, so I stopped")
            time.sleep(0.3)

    def snap(self):
        from core.ui import uia
        return uia.snapshot(self.hwnd, cap=CAP)

    def wait_for(self, test, timeout: float, what: str):
        t0 = time.monotonic()
        while True:
            self.guard()
            s = self.snap()
            got = test(s)
            if got:
                return s, got
            if time.monotonic() - t0 > timeout:
                raise Abort(f"{what} did not appear")
            time.sleep(STEP_WAIT)

    def foreground_ok(self) -> None:
        """Chrome must be in front before each key. Flexie's own panel taking focus (it shows replies) is not a
        reason to stop: take Chrome back. Any other app in front is the user's: stop."""
        import ctypes

        from core.ui import uia
        user32 = ctypes.windll.user32
        for _ in range(REFOCUS_TRIES):
            fg = user32.GetForegroundWindow()
            if fg == self.hwnd:
                return
            if fg and not uia._own_window(fg):
                raise Abort("another window came to the front")
            uia.bring_to_front(uia.Window(self.hwnd, "", "chrome.exe"))
            time.sleep(0.3)
        if user32.GetForegroundWindow() != self.hwnd:
            raise Abort("Windows would not let me bring the Chrome window to the front; click on it once and say "
                        "'try again'")

    # --- steps
    def open_space(self) -> None:
        from core.ui import chrome_profiles as cp
        from core.ui import uia
        url = self.cfg["url"]
        space_id = url.rstrip("/").rsplit("/", 1)[-1]
        mine = cp.match(self.cfg["profile"], cp.open_windows())
        wins = [w for p in mine for w in p.windows]
        win = next((w for w in wins if space_id and space_id.lower() in w.title.lower()), None) or \
            next((w for w in wins if not __import__("ctypes").windll.user32.IsIconic(w.hwnd)), None) or \
            (wins[0] if wins else None)
        if win is None:
            profiles = cp.match(self.cfg["profile"], cp.load_profiles())
            if len(profiles) != 1:
                raise Abort(f"I can't tell which Chrome profile is '{self.cfg['profile']}' (set FLEXIE_IPWL_PROFILE)")
            if self.dry:
                self.say(f"Dry run: I would open Chrome as {profiles[0].label} at the whitelisting space.")
                return
            cp.open_profile(profiles[0], url)
            t0 = time.monotonic()
            while win is None and time.monotonic() - t0 < LOAD_TIMEOUT:
                time.sleep(1.0)
                wins = [w for p in cp.match(self.cfg["profile"], cp.open_windows()) for w in p.windows]
                win = wins[0] if wins else None
            if win is None:
                raise Abort("Chrome did not open")
        self.hwnd = win.hwnd
        uia.bring_to_front(win)
        time.sleep(0.4)
        if not self.dry:
            self.foreground_ok()
        s = self.snap()
        bar = next((e for e in s.elements if e.role == "edit" and "address" in e.name.lower()), None)
        here = bar is not None and space_id and space_id.lower() in (bar.value or "").lower()
        if not here:
            if self.dry:
                self.say("Dry run: I would open the whitelisting space in a new tab of that window.")
            else:
                import pyautogui
                self.foreground_ok()
                pyautogui.hotkey("ctrl", "t")
                time.sleep(0.5)
                self.foreground_ok()
                uia.type_text(url)
                pyautogui.press("enter")
        self.wait_for(lambda s: composer(s)[1] is not None, LOAD_TIMEOUT, "the chat's message box")

    def notes(self, titles: list[str]) -> dict[str, list[str]]:
        from core.ui import uia
        s = self.snap()
        if keep_panel(s) is None:
            keep_tab = next((e for e in s.elements if e.role == "tabitem" and e.name.strip().lower() == "keep"), None)
            if keep_tab is None:
                raise Abort("I can't find the Keep side panel")
            uia.act(s, keep_tab.id, "press")
        every = self.cfg["notes"]
        s, _ = self.wait_for(lambda s: all(read_note(s, t, every) is not None for t in titles), LOAD_TIMEOUT,
                             "the Keep note " + " and ".join(repr(t) for t in titles))
        return {t: read_note(s, t, every) or [] for t in titles}

    def type_message(self, lines: list[str]) -> None:
        """'@bot' picked from the suggestion list, then the title and the lines with Shift+Enter."""

        from core.ui import uia
        bot = self.cfg["bot"]
        s = self.snap()
        box, _send = composer(s)
        if box is None:
            raise Abort("I can't find the message box")
        if box_has_text(s, box, _send):
            voice = getattr(self.orch, "voice", None)
            if not (voice and voice.confirm("The message box already has text in it. Clear it and go on?")):
                raise Abort("the message box already has text in it; say 'clear it' and I'll clear it and go on")
            self.clear_box()
            s = self.snap()
            box, _send = composer(s)
        before = {(e.role, e.name, e.rect) for e in s.elements}
        uia.act(s, box.id, "focus")
        time.sleep(0.2)
        self.foreground_ok()
        uia.type_text("@" + bot)
        time.sleep(1.2)

        def suggestion(s):
            _box, _ = composer(s)
            top = _box.rect[1] if _box else 10 ** 6
            # A list item with the bot's name just above the box is the suggestion, even if the same list was open
            # before (live bug: text left in the box kept the list open, so the retyped one never looked "new").
            # Other roles must be new: the chat's own "ip-whitelist-bot" message headers are buttons and text.
            return next((e for e in s.elements if bot.lower() in e.name.lower() and top - 400 <= e.rect[1]
                         and e.rect[3] <= top + 5 and
                         (e.role in ("listitem", "menuitem", "option", "dataitem") or
                          ((e.role, e.name, e.rect) not in before and e.role in ("treeitem", "radio")))), None)
        try:
            s, item = self.wait_for(suggestion, 6.0, f"the @{bot} suggestion")
        except Abort:
            # Chat sometimes misses the list on the first @ (seen live once in three runs): type it once more
            self.clear_box()
            time.sleep(0.4)
            s = self.snap()
            box, _send = composer(s)
            uia.act(s, box.id, "focus")
            time.sleep(0.3)
            self.foreground_ok()
            uia.type_text("@" + bot)
            try:
                s, item = self.wait_for(suggestion, 6.0, f"the @{bot} suggestion")
            except Abort:
                self.clear_box()
                raise
        # a real click: the list item's accessibility "press" only highlights it (seen live), the name stays text
        self.foreground_ok()
        uia._recheck(item)
        uia._click(item)
        time.sleep(0.6)
        s2 = self.snap()
        if any(e.role == "listitem" and bot.lower() in e.name.lower() and e.enabled for e in s2.elements
               if (e.role, e.name, e.rect) not in before):
            self.clear_box()
            raise Abort(f"I couldn't pick @{bot} from the suggestion list")
        self.foreground_ok()
        first, *rest = lines
        uia.type_text(" " + first.split(" ", 1)[1] if first.startswith("@") and " " in first else first)
        for line in rest:
            self.guard()
            self.foreground_ok()
            uia.type_text("\n" + line, newline="shift+enter")
        time.sleep(0.4)

    def draft_texts(self) -> list[str]:
        """Every way of reading the box (its value, its text, its name): Chrome does not always fill all of them."""
        s = self.snap()
        box, _ = composer(s)
        if box is None:
            return []
        out = []
        try:
            v = box.com.GetCurrentPropertyValue(30045)        # Value
            if isinstance(v, str) and v.strip():
                out.append(v)
        except Exception:  # noqa: BLE001
            pass
        try:
            import comtypes.client
            comtypes.client.GetModule("UIAutomationCore.dll")
            from comtypes.gen import UIAutomationClient as UIA
            tp = box.com.GetCurrentPatternAs(10014, UIA.IUIAutomationTextPattern._iid_)   # TextPattern
            if tp:
                t = tp.QueryInterface(UIA.IUIAutomationTextPattern).DocumentRange.GetText(-1)
                if t and t.strip():
                    out.append(t)
        except Exception:  # noqa: BLE001
            pass
        out.append(_full_name(box))
        return out

    def draft_text(self) -> str:
        return next(iter(self.draft_texts()), "")

    def clear_box(self) -> None:
        import pyautogui

        from core.ui import uia
        try:
            s = self.snap()
            box, _ = composer(s)
            if box is not None:
                uia.act(s, box.id, "focus")
                time.sleep(0.15)
                if __import__("ctypes").windll.user32.GetForegroundWindow() == self.hwnd:
                    pyautogui.hotkey("ctrl", "a")
                    pyautogui.press("backspace")
        except Exception as e:  # noqa: BLE001
            logger.warning("[IPWL] could not clear the message box: %s", e)

    def send_and_wait(self, title: str, ip: str) -> str:
        from core.ui import uia
        s = self.snap()
        seen = {_full_name(e) for e in s.elements if e.role == "text"}
        _box, send = composer(s)
        if send is None:
            raise Abort("I can't find the Send button")
        self.foreground_ok()
        uia.act(s, send.id, "press")

        def reply(s):
            new = [_full_name(e) for e in s.elements if e.role == "text" and _full_name(e) not in seen]
            joined = " | ".join(new)
            if "operation complete" in joined.lower() and ip in joined:
                return "done"
            if _ERROR.search(joined) and ip in joined:
                return "error: " + joined[:200]
            return None
        try:
            _s, got = self.wait_for(reply, REPLY_TIMEOUT, "the bot's answer")
        except Abort:
            return f"I sent {title}, but the bot has not answered within {int(REPLY_TIMEOUT)} seconds."
        if got == "done":
            return f"{title}: the bot says Operation Complete for {ip}."
        return f"{title}: the bot answered with a problem: {got[7:]}"


REFOCUS_TRIES = 3
FOLLOW_WINDOW = 300.0             # seconds a stopped / waiting job listens for short follow-ups
_job: dict = {}


def _remember(waiting: str, titles, dry, targets) -> None:
    _job.clear()
    _job.update(waiting=waiting, titles=titles, dry=dry, targets=targets, at=time.monotonic())


_RETRY = re.compile(r"^\s*(?:(?:i\s+|i'?ve\s+|it'?s\s+|ok(?:ay)?\s*,?\s+|now\s+)*(?:cleared|clear(?:ed)?\s+(?:it|that|the\s+"
                    r"(?:chat|box|message|text))|done|did\s+it|try\s+again|retry|again|go\s+on|continue|carry\s+on|"
                    r"proceed|do\s+it(?:\s+now)?|go\s+ahead|yes|yeah|ok(?:ay)?|now|start|resume)"
                    r"(?:\s+(?:now|it|again|please|the\s+chat|teh\s+chat))*)\W*$", re.I)
_REAL = re.compile(r"^\s*(?:now\s+|ok(?:ay)?\s*,?\s+)?(?:paste|type|put|write|send|post|do)\s+(?:that|it|this|the\s+"
                   r"message)?(?:\s+(?:in|into|to|on)\s+(?:the\s+|teh\s+)?(?:chat|box|space|bot|group))?(?:\s+for\s+real|"
                   r"\s+now|\s+properly)*\W*$", re.I)
_SEND = re.compile(r"^\s*(?:yes\s*,?\s*|ok(?:ay)?\s*,?\s*|now\s+|please\s+)*(?:send|post|submit)(?:\s+(?:it|that|this|"
                   r"(?:the|teh)\s+(?:whitelist(?:ing)?|message|request|ip)(?:\s+message)?|(?:the|teh)?\s*whitelist))?"
                   r"(?:\s+(?:now|please|to\s+(?:the\s+)?bot))*\W*$", re.I)
_YES_SEND = re.compile(r"^\s*(?:yes|yeah|yep|ok(?:ay)?|sure|go\s+ahead|do\s+it|proceed)(?:\s+(?:send\s+it|please|now|"
                       r"do\s+it))?\W*$", re.I)
_CLEAR = re.compile(r"^\s*(?:please\s+)?(?:you\s+)?clear\s+(?:it|that|the\s+(?:box|chat|message|text))(?:\s+and\s+"
                    r"(?:go\s+on|continue|send|do\s+it|try\s+again))?\W*$", re.I)
_DROP = re.compile(r"^\s*(?:cancel|stop|never\s*mind|leave\s+it|forget\s+it|don'?t|no)\b.{0,30}$", re.I)


def _clear_only(orch) -> str:
    from core.ui import mode
    started_here = not mode.active(orch)
    if started_here:
        mode.start(orch)
    try:
        r = Runner(orch, settings(), False)
        r.open_space()
        r.clear_box()
        return "Cleared the message box. Nothing was sent."
    except Abort as e:
        return f"I stopped: {e}."
    finally:
        if started_here:
            mode.stop(orch)


def handle_contextual(orch, command: str):
    """Called before routing: while a whitelisting job is waiting (it asked which note, or it stopped on something
    the user can fix), short replies continue it: "db", "both", "i cleared the chat", "try again", "this ip 1.2.3.4",
    "clear it", "cancel". Returns 'executed', or None to let normal routing have the command."""
    if not _job or time.monotonic() - _job.get("at", 0) > FOLLOW_WINDOW:
        _job.clear()
        return None
    text = " ".join((command or "").split())
    if len(text.split()) > 12:
        return None
    if _DROP.match(text):
        _job.clear()
        orch.speak("Okay, I dropped the whitelisting.")
        return "executed"
    if _job.get("waiting") == "send" and _pending_send:
        # "clear it" first: the broader retry words ("cleared", "done") must never send anything
        if _CLEAR.match(text) or re.match(r"^\s*(?:no|don'?t\s+send|do\s+not\s+send)\b", text, re.I):
            _job.clear()
            _pending_send.clear()
            orch.speak(_clear_only(orch) if _CLEAR.match(text) else "Okay, not sending it. It is still in the box.")
            return "executed"
        if _SEND.match(text) or _YES_SEND.match(text):
            _job.clear()
            orch.speak(send_pending(orch))
            return "executed"
        return None
    cfg = settings()
    titles, targets = _job.get("titles"), _job.get("targets")
    ips = [t for t in re.findall(r"\d{1,3}(?:\.\d{1,3}){3}", text) if _IPV4.match(t)]
    named = which_notes(_which_words(text) or text, cfg["notes"]) if re.search(
        r"\b(?:db|database|data\s*base|vm|vms|virtual|both|all)\b", text, re.I) else None
    clear = bool(_CLEAR.match(text))
    if not (ips or named or clear or _RETRY.match(text) or _REAL.match(text)):
        return None
    titles = named or titles
    targets = ips or targets
    if titles is None:
        _remember("which", None, _job.get("dry"), targets)
        orch.speak(f"Which one: {', '.join(cfg['notes'])}, or both?")
        return "executed"
    dry = _job.get("dry")
    _job.clear()
    orch.speak(run(orch, titles, dry, targets, clear_first=clear))
    return "executed"


_pending_send: dict = {}          # a message typed in the box that the user has not said "send" to yet


def send_pending(orch) -> str:
    """'send it' after an unanswered / declined "Send it?": send the message already in the box, if it is still
    exactly what was typed, and report the bot's answer; then go on with the next note, if any."""
    p = dict(_pending_send)
    _pending_send.clear()
    cfg = settings()
    from core.ui import mode
    started_here = not mode.active(orch)
    if started_here:
        mode.start(orch)
    r = Runner(orch, cfg, False)
    try:
        r.open_space()
        if not any(matches_draft(p["message"], t) for t in r.draft_texts()):
            return ("The message in the box is not the one I typed any more, so I did not send it. Say 'whitelist my "
                    f"ip for {p['title']}' to type it again.")
        out = r.send_and_wait(p["title"], p["ip"])
    except Abort as e:
        return f"I stopped: {e}. Nothing was sent."
    finally:
        if started_here:
            mode.stop(orch)
    rest = p["rest"][1:]
    if rest:
        orch.speak(out)
        return run(orch, rest, False, p.get("targets"))
    return out


def run(orch, titles: list[str], dry: bool, targets: list[str] | None = None, clear_first: bool = False) -> str:
    _pending_send.clear()
    out = _run(orch, titles, dry, targets, clear_first)
    if _pending_send:
        _remember("send", titles, False, targets)        # "send it" / "send the whitelist" sends what is typed
    if out.startswith("Dry run"):
        _remember("real", titles, False, targets)        # "paste that in the chat" / "do it for real" / "send it"
        return out + " Say 'do it' to type it in the chat for real."
    if out.startswith("I stopped"):
        _remember("retry", titles, dry, targets)     # "i cleared it" / "try again" / "clear it" picks it up again
        out += " Fix it and say 'try again', or say 'clear it'."
    return out


def _run(orch, titles: list[str], dry: bool, targets: list[str] | None = None, clear_first: bool = False) -> str:
    cfg = settings()
    if not cfg["url"]:
        return "Set FLEXIE_IPWL_URL in the .env file to the whitelisting space's address first."
    ip = public_ip()
    if not ip:
        return "I couldn't get your public IP address, so I did nothing."
    from core.ui import mode
    started_here = not mode.active(orch)
    if started_here:
        mode.start(orch)
    r = Runner(orch, cfg, dry or mode.flag(orch, "dry_run"))
    results = []
    try:
        r.say(f"Your public IP is {ip}. Opening the whitelisting chat.")
        r.open_space()
        if r.dry and not r.hwnd:
            return "Dry run done: Chrome is not open with that profile, so I stopped before reading the notes."
        notes = r.notes(titles)
        if clear_first:
            r.clear_box()
        for title in titles:
            r.guard()
            lines = fill_developer_ip(notes[title], ip)
            if targets:
                lines = set_targets(lines, targets)
            message = [f"@{cfg['bot']} {title}"] + lines
            spoken = f"{title}, developer IP {ip}"
            if r.dry:
                results.append(f"Dry run: I would send: {' / '.join(message)}")
                continue
            try:
                r.type_message(message)
            except uia_interrupted() as e:
                from core.ui import uia
                if not uia.own_window_in_front():
                    raise Abort(str(e)) from e
                r.foreground_ok()                       # Flexie's panel took focus mid-typing: start the message over
                r.clear_box()
                r.type_message(message)
            seen = r.draft_texts()
            checked = any(matches_draft(message, t) for t in seen)
            if not checked and any(_norm(f"@{cfg['bot']}") in _norm(t) or _norm(lines[0]) in _norm(t) for t in seen):
                r.clear_box()
                raise Abort(f"the message box does not show what I typed for {title}, so I cleared it")
            voice = getattr(orch, "voice", None)
            ask = (f"The message for {spoken} is typed. Send it?" if checked else
                   f"I typed the message for {spoken}, but I can't read the box back to check it. Look at the chat "
                   "box: send it?")
            if not (voice and voice.confirm(ask)):
                results.append(f"{title}: not sent; the message is still in the box. Say 'send it' to send it, "
                               "or 'clear it'.")
                rest = titles[titles.index(title):]
                _pending_send.update(title=title, ip=ip, message=message, rest=rest, targets=targets)
                break
            results.append(r.send_and_wait(title, ip))
        return " ".join(results) or "Nothing to do."
    except ValueError as e:
        return f"I stopped: {e}. Nothing was sent."
    except Abort as e:
        return f"I stopped: {e}. " + (" ".join(results) + " " if results else "") + "Nothing more was sent."
    except Exception as e:  # noqa: BLE001
        logger.exception("[IPWL] failed")
        return f"I stopped because of an error ({type(e).__name__}). " + " ".join(results)
    finally:
        if started_here:
            mode.stop(orch)


def _which_words(text: str) -> str:
    """In a free sentence, only the words after for / using / on name the note ("... of adya account for db")."""
    m = re.search(r"\b(?:for|using|use|with|on|in)\s+(?:the\s+)?((?:db|database|vm|vms|both|all|virtual\s+machines?)"
                  r"(?:\s+whitelist)?(?:\s*(?:and|&|,)\s*(?:db|database|vm|vms)(?:\s+whitelist)?)*)\b", text or "", re.I)
    if m:
        return m.group(1)
    rest = re.sub(r"\bwhitelist(?:ing)?\s+(?:my\s+)?(?:public\s+)?ip(?:\s+address)?\b", " ", text or "", flags=re.I)
    return " ".join(re.findall(r"\b(?:db|database|vm|vms|both|virtual\s+machines?)\b", rest, re.I))


def handle(orch, text: str) -> bool:
    cfg = settings()
    targets = None
    m = _TARGETS.match(text or "")
    if m:
        targets = [t for t in re.findall(r"\d{1,3}(?:\.\d{1,3}){3}", m.group("targets")) if _IPV4.match(t)]
        if not targets:
            orch.speak("Those don't look like IP addresses, so I did nothing.")
            return True
    else:
        m = _TRIGGER.match(text or "")
    words = m.group("which") if m and m.group("which") else _which_words(text)
    titles = which_notes(words, cfg["notes"])
    dry = bool(m and m.group("dry")) or bool(re.search(r"\b(?:dry\s*run|just\s+show\s+me)\b", text or "", re.I))
    if titles is None:
        _remember("which", None, dry, targets)           # the next "db" / "vm" / "both" answers it
        orch.speak(f"Which one: {', '.join(cfg['notes'])}, or both?")
        return True
    orch.speak(run(orch, titles, dry, targets))
    return True


register("ip_whitelist", handle,
         patterns=[(_TRIGGER.pattern, 0.97), (_TARGETS.pattern, 0.97), (_LOOSE.pattern, 0.98)],
         summary="IP whitelisting through the Google Chat bot, on screen: reads your Keep note, adds today's public "
                 "IP, mentions the bot, asks before sending, waits for Operation Complete",
         effect="write", online=True, example="whitelist my ip for db")   # it asks "Send it?" itself
