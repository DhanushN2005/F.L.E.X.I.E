"""Windows UI Automation through comtypes: the foreground window's controls as a numbered table, and actions on them.

    snap = snapshot()                  # Snapshot of the window in front: snap.text() is what the agent sees
    act(snap, 12, "press")             # Invoke / toggle / select / expand control #12
    act(snap, 7, "type", "Jev")        # set the value of edit #7 (focus + keystrokes when it has no value pattern)
    act(snap, 3, "focus")

Every action re-reads the control first and refuses ("stale") when its name, kind or place changed since the table
was read, so a control that moved or a dialog that replaced the window is never pressed by mistake (the idea is
Freefall's `stale_target`). Actions use the control's own patterns (Invoke, Toggle, SelectionItem, ExpandCollapse,
Value); a mouse click at the control's centre is the last resort, and only for a control on screen.

Password fields are listed without their value and cannot be typed into. Nothing is read outside the foreground
window. No extra package: comtypes is already a Flexie dependency (pycaw uses it).
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes
import logging
import threading
import time
from dataclasses import dataclass, field

logger = logging.getLogger("Flexie.UI")

def _dpi_aware() -> None:
    """Real screen pixels everywhere. pyautogui turns this on when it is first imported; until then Windows gives a
    scaled-down rectangle on a 125% display (seen live: (376,754) for a box at (470,943)), and a click aimed with an
    earlier rectangle after the import lands in the wrong place."""
    try:
        user32 = ctypes.windll.user32
        if not user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):     # per-monitor v2
            user32.SetProcessDPIAware()
    except Exception:  # noqa: BLE001 - not Windows, or already set
        pass


_dpi_aware()

MAX_ELEMENTS = 150
MAX_TEXT = 80

# UIA control type ids -> short role names the agent reads.
ROLES = {50000: "button", 50002: "checkbox", 50003: "combobox", 50004: "edit", 50005: "link", 50007: "listitem",
         50008: "list", 50009: "menu", 50011: "menuitem", 50013: "radio", 50015: "slider", 50016: "spinner",
         50018: "tab", 50019: "tabitem", 50020: "text", 50023: "tree", 50024: "treeitem", 50029: "dataitem",
         50030: "document", 50031: "splitbutton", 50032: "window", 50034: "header", 50035: "headeritem"}
ACTIONABLE = {"button", "checkbox", "combobox", "edit", "link", "listitem", "menuitem", "radio", "slider", "spinner",
              "tabitem", "treeitem", "dataitem", "document", "splitbutton", "headeritem"}
TYPABLE = {"edit", "combobox", "document"}
# pattern ids
P_INVOKE, P_VALUE, P_EXPAND, P_SELITEM, P_TOGGLE, P_WINDOW, P_SCROLLITEM = 10000, 10002, 10005, 10010, 10015, 10009, 10017
P_LEGACY = 10018
# property ids for the cache request
PROPS = {"name": 30005, "type": 30003, "rect": 30001, "enabled": 30010, "offscreen": 30022, "password": 30019,
         "automation_id": 30011, "help": 30013, "value": 30045, "focused": 30008, "toggle": 30086, "expanded": 30070,
         "selected": 30079}
P_OFFSCREEN, P_CONTROLTYPE = 30022, 30003
BROWSERS = {"chrome.exe", "msedge.exe", "brave.exe", "opera.exe", "vivaldi.exe", "firefox.exe"}
BROWSER_FRAME_SHARE = 30          # at most this many of a browser's own controls (tabs, toolbar); the rest is the page

_lock = threading.Lock()
_uia = None


class UIUnavailable(RuntimeError):
    """UI Automation cannot be used here (not Windows, or COM failed)."""


def _client():
    """The IUIAutomation object, created once per process (the first call generates comtypes' wrapper, ~1 s)."""
    global _uia
    with _lock:
        if _uia is None:
            try:
                import comtypes
                import comtypes.client
                try:
                    comtypes.CoInitialize()
                except OSError:
                    pass
                comtypes.client.GetModule("UIAutomationCore.dll")
                from comtypes.gen.UIAutomationClient import CUIAutomation, IUIAutomation
                try:
                    from comtypes.gen.UIAutomationClient import CUIAutomation8, IUIAutomation2
                    _uia = comtypes.client.CreateObject(CUIAutomation8, interface=IUIAutomation2)
                    _uia.AutoSetFocus = False          # reading or invoking a control must not move the focus
                    _uia.ConnectionTimeout = 2000      # a hung app answers "timeout" in 2 s instead of freezing us
                    _uia.TransactionTimeout = 20000
                except Exception:  # noqa: BLE001 - older Windows: the plain client
                    _uia = comtypes.client.CreateObject(CUIAutomation, interface=IUIAutomation)
            except Exception as e:  # noqa: BLE001
                raise UIUnavailable(f"UI Automation is not available: {type(e).__name__}: {e}") from e
        return _uia


def _gen():
    import comtypes.gen.UIAutomationClient as g
    return g


@dataclass
class Element:
    id: int
    role: str
    name: str
    value: str = ""
    enabled: bool = True
    rect: tuple[int, int, int, int] = (0, 0, 0, 0)       # left, top, right, bottom (physical pixels)
    automation_id: str = ""
    help: str = ""
    password: bool = False
    layer: str = ""                                      # "popup" for a menu / dropdown / dialog window on top
    com: object = field(default=None, repr=False, compare=False)
    state: str = ""                                      # "focused", "checked", "expanded", "selected" (space separated)

    @property
    def center(self) -> tuple[int, int]:
        return (self.rect[0] + self.rect[2]) // 2, (self.rect[1] + self.rect[3]) // 2

    def line(self) -> str:
        bits = [f"#{self.id} {self.role}", f'"{self.name}"' if self.name else "(no name)"]
        if self.value and not self.password:
            bits.append(f'value="{self.value[:40]}"')
        if self.password:
            bits.append("[password field]")
        if not self.enabled:
            bits.append("[disabled]")
        if self.role == "checkbox" and "checked" not in self.state.split():
            bits.append("[not checked]")                 # said outright: a missing tag was read as "unknown"
        for st in self.state.split():
            bits.append(f"[{st}]")
        if self.layer:
            bits.append(f"[{self.layer}]")
        return " ".join(bits)


@dataclass
class Snapshot:
    window: str
    process: str
    hwnd: int
    elements: list[Element]
    modal: bool = False
    read_ms: float = 0.0
    taken: float = field(default_factory=time.monotonic)

    def get(self, el_id: int) -> Element | None:
        return next((e for e in self.elements if e.id == el_id), None)

    def text(self, limit: int = MAX_ELEMENTS, frame=None, only: set | None = None) -> str:
        """The table the agent reads. With a screen ``frame`` each control also gets its centre in frame pixels
        (Freefall lists elements with their place in the screenshot, so the model can tie the two together)."""
        head = f'Window: "{self.window}" ({self.process}){" [dialog]" if self.modal else ""}, {len(self.elements)} controls'
        rows = []
        for e in self.elements[:limit]:
            if only is not None and e.id not in only:
                continue
            row = e.line()
            if frame is not None and any(e.rect):
                row += " @({},{})".format(*frame.to_frame(*e.center))
            rows.append(row)
        return "\n".join([head] + rows)

    def dialog_text(self) -> str:
        """The visible text of a dialog (for the safety check: "Delete 12 files? This cannot be undone.")."""
        if getattr(self, "dialog", ""):                 # a web page's modal dialog (core/ui/web.py)
            return self.dialog[:400]
        if not self.modal:
            return ""
        return " ".join(e.name for e in self.elements if e.role == "text" and e.name)[:400]


def _clean(v) -> str:
    s = " ".join(str(v or "").split())
    return s[:MAX_TEXT]


def _process_name(hwnd: int) -> str:
    try:
        import psutil
        pid = ctypes.c_ulong()
        ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return psutil.Process(pid.value).name()
    except Exception:  # noqa: BLE001
        return "?"


_FLEXIE_PIDS: dict = {}


def flexie_pids() -> set[int]:
    """Flexie's own processes: this one and its Python children (the panel, interface/ui.py, runs as a child). A program
    Flexie opened for the user (Notepad, Chrome) is a child too, but it is the user's window, never Flexie's."""
    import os
    import sys
    now = time.monotonic()
    if now - _FLEXIE_PIDS.get("at", -99.0) > 10.0:
        pids = {os.getpid()}
        try:
            import psutil
            own = {"python.exe", "pythonw.exe", os.path.basename(sys.executable).lower()}
            for c in psutil.Process().children(recursive=True):
                try:
                    if c.name().lower() in own:
                        pids.add(c.pid)
                except psutil.Error:                     # it just ended
                    pass
        except Exception:  # noqa: BLE001
            pass
        _FLEXIE_PIDS.update(at=now, pids=pids)
    return _FLEXIE_PIDS["pids"]


def _own_window(hwnd: int) -> bool:
    """True when the window belongs to Flexie itself (its panel, HUD or console): never a target."""
    pid = ctypes.c_ulong()
    ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value in flexie_pids()


def own_window_in_front() -> bool:
    fg = ctypes.windll.user32.GetForegroundWindow()
    return bool(fg) and _own_window(fg)


def front_target() -> Window | None:
    """When Flexie's own panel is in front (the user just typed the command there), bring the window behind it,
    the one the user means, to the front, so 'the window in front' is never Flexie itself."""
    if not own_window_in_front():
        return None
    wins = list_windows(10)
    if wins:
        bring_to_front(wins[0])
        return wins[0]
    return None


def snapshot(hwnd: int | None = None, cap: int = MAX_ELEMENTS) -> Snapshot:
    """Read the foreground window's controls (cached in one cross-process call). Raises UIUnavailable."""
    uia = _client()
    g = _gen()
    t0 = time.perf_counter()
    hwnd = hwnd or ctypes.windll.user32.GetForegroundWindow()
    if not hwnd:
        raise UIUnavailable("no window is in front")
    win = uia.ElementFromHandle(hwnd)
    cache = uia.CreateCacheRequest()
    for pid in PROPS.values():
        cache.AddProperty(pid)
    els: list[Element] = []
    # Like Freefall's client: all visible top-level windows of the same app, in paint order, so a popup menu, a
    # dropdown list or a dialog (each its own window) comes first instead of being missed.
    roots = [(h, "popup") for h in _app_windows(hwnd) if h != hwnd] + [(hwnd, "")]
    cond = _condition(uia)
    process = _process_name(hwnd)
    clip = _window_rect(hwnd)
    browser = process.lower() in BROWSERS
    for attempt in range(2):
        els = []
        for root_hwnd, layer in roots:
            if len(els) >= cap:
                break
            try:
                root = win if root_hwnd == hwnd else uia.ElementFromHandle(root_hwnd)
                found = root.FindAllBuildCache(g.TreeScope_Descendants, cond, cache)
            except Exception:  # noqa: BLE001 - a popup that closed while reading
                continue
            _collect(found, els, layer, clip, limit=cap * 3 if browser and not layer else cap)
        if browser:
            els = _browser_budget(els, cap)
        # Chrome builds a page's accessibility tree only once a client asks: a first read can hold the toolbar only.
        if not browser or attempt or sum(1 for e in els if e.layer == "" and e.role != "button") > 8:
            break
        time.sleep(0.4)
    modal = False
    try:
        wp = win.GetCurrentPattern(P_WINDOW)
        if wp:
            modal = bool(wp.QueryInterface(g.IUIAutomationWindowPattern).CurrentIsModal)
    except Exception:  # noqa: BLE001
        pass
    return Snapshot(_clean(win.CurrentName), process, int(hwnd), els, modal,
                    round((time.perf_counter() - t0) * 1000, 1))


_cond = None


def _condition(uia):
    """Only on-screen controls of the types we list, filtered inside UI Automation (Microsoft UFO's inspector):
    far fewer elements cross the process boundary than with TrueCondition."""
    global _cond
    if _cond is None:
        types = [uia.CreatePropertyCondition(P_CONTROLTYPE, t) for t in ROLES]
        any_type = uia.CreateOrConditionFromArray(types)
        _cond = uia.CreateAndCondition(uia.CreatePropertyCondition(P_OFFSCREEN, False), any_type)
    return _cond


def _window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    """The window's box clipped to the virtual screen (controls are clipped to it: UIA boxes are not)."""
    try:
        r = ctypes.wintypes.RECT()
        if not ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(r)):
            return None
        gsm = ctypes.windll.user32.GetSystemMetrics
        sx, sy, sw, sh = gsm(76), gsm(77), gsm(78), gsm(79)          # SM_X/Y/CX/CYVIRTUALSCREEN
        return max(r.left, sx), max(r.top, sy), min(r.right, sx + sw), min(r.bottom, sy + sh)
    except Exception:  # noqa: BLE001
        return None


def _browser_budget(els: list, cap: int = MAX_ELEMENTS) -> list:
    """Windows-MCP: a browser's page gets the room, its own frame (tabs, toolbar, bookmarks) at most
    BROWSER_FRAME_SHARE controls, so a long tab strip never pushes the page out of the table."""
    docs = [e for e in els if e.role == "document" and e.layer == ""]
    page = max(docs, key=lambda e: (e.rect[2] - e.rect[0]) * (e.rect[3] - e.rect[1]), default=None)
    if page is None:
        out = els[:cap]
    else:
        L, T, R, B = page.rect

        def inside(e):
            cx, cy = e.center
            return e.layer or (L <= cx <= R and T <= cy <= B)
        frame = [e for e in els if not inside(e)]
        content = [e for e in els if inside(e)]
        keep = set(map(id, frame[:BROWSER_FRAME_SHARE] + content[:cap - min(len(frame), BROWSER_FRAME_SHARE)]))
        out = [e for e in els if id(e) in keep]
    for i, e in enumerate(out, 1):
        e.id = i
    return out


def _main_window(h) -> bool:
    """A separate main window of the app (title bar, no owner), e.g. a second Chrome window: never a popup of the one
    in front. Menus, dropdowns and dialogs are owned or have no title bar."""
    user32 = ctypes.windll.user32
    style = user32.GetWindowLongW(h, -16) & 0xFFFFFFFF                    # GWL_STYLE
    return (style & 0x00C00000) == 0x00C00000 and not user32.GetWindow(h, 4)   # WS_CAPTION, GW_OWNER


def _app_windows(hwnd: int) -> list[int]:
    """Visible top-level windows of the same process as ``hwnd``, front-most first (EnumWindows is z-order)."""
    user32 = ctypes.windll.user32
    pid = ctypes.c_ulong()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    out: list[int] = []
    proc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def cb(h, _):
        p = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(h, ctypes.byref(p))
        if p.value == pid.value and user32.IsWindowVisible(h) and not user32.IsIconic(h) and \
                (h == hwnd or not _main_window(h)):
            out.append(int(h))
        return len(out) < 12
    user32.EnumWindows(proc(cb), 0)
    if hwnd in out:                                   # only what is in front of the main window
        out = out[:out.index(hwnd) + 1]
    return out


def _state_of(e) -> str:
    out = []
    try:
        if e.GetCachedPropertyValue(PROPS["focused"]):
            out.append("focused")
        if e.GetCachedPropertyValue(PROPS["toggle"]) == 1:            # ToggleState_On
            out.append("checked")
        exp = e.GetCachedPropertyValue(PROPS["expanded"])
        if exp in (1, 2):                                             # Expanded / PartiallyExpanded
            out.append("expanded")
        if e.GetCachedPropertyValue(PROPS["selected"]) is True:
            out.append("selected")
    except Exception:  # noqa: BLE001
        pass
    return " ".join(out)


def _collect(found, els: list, layer: str, clip=None, limit: int = MAX_ELEMENTS) -> None:
    if found is None:
        return
    for i in range(found.Length):
        e = found.GetElement(i)
        try:
            role = ROLES.get(e.CachedControlType, "")
            if role not in ACTIONABLE and role != "text":
                continue
            if e.CachedIsOffscreen:
                continue
            r = e.CachedBoundingRectangle
            rect = (r.left, r.top, r.right, r.bottom)
            if clip and not layer:                     # clip to the window on screen; drop what is outside it
                rect = (max(rect[0], clip[0]), max(rect[1], clip[1]), min(rect[2], clip[2]), min(rect[3], clip[3]))
            if rect[2] - rect[0] <= 1 or rect[3] - rect[1] <= 1:
                continue
            name = _clean(e.CachedName)
            if role == "text" and not name:
                continue
            password = bool(e.CachedIsPassword)
            value = ""
            if not password:
                try:
                    value = _clean(e.GetCachedPropertyValue(PROPS["value"]))
                except Exception:  # noqa: BLE001
                    value = ""
            els.append(Element(len(els) + 1, role, name, value, bool(e.CachedIsEnabled), rect,
                               _clean(e.CachedAutomationId), _clean(e.CachedHelpText), password, layer, e,
                               _state_of(e)))
        except Exception:  # noqa: BLE001 - a control that vanished while reading is skipped
            continue
        if len(els) >= limit:
            break


# ------------------------------------------------------------------------------------------------ acting
class Stale(RuntimeError):
    """The control changed (or disappeared) since the table was read: read it again."""


def _recheck(el: Element) -> None:
    try:
        name = _clean(el.com.CurrentName)
        role = ROLES.get(el.com.CurrentControlType, "")
        r = el.com.CurrentBoundingRectangle
    except Exception as e:  # noqa: BLE001
        raise Stale(f"#{el.id} is gone") from e
    moved = abs(r.left - el.rect[0]) + abs(r.top - el.rect[1]) > 40
    if name != el.name or role != el.role or moved:
        raise Stale(f"#{el.id} changed since the table was read")
    if not el.com.CurrentIsEnabled:
        raise Stale(f"#{el.id} is disabled")


def _pattern(el: Element, pid: int, iface: str):
    try:
        p = el.com.GetCurrentPattern(pid)
        return p.QueryInterface(getattr(_gen(), iface)) if p else None
    except Exception:  # noqa: BLE001
        return None


def _click(el: Element) -> str:
    import pyautogui
    x, y = el.center
    pyautogui.click(x, y)
    return "clicked its centre"


def act(snap: Snapshot, el_id: int, action: str, text: str = "", pointer: bool = True, newline: str = "enter") -> str:
    """Do ``action`` (press | type | focus) on control ``el_id`` of ``snap``. Returns what was done.
    Raises Stale, ValueError (impossible action) or UIUnavailable."""
    el = snap.get(el_id)
    if el is None:
        raise ValueError(f"there is no control #{el_id} in the current table")
    _recheck(el)
    if action == "focus":
        el.com.SetFocus()
        return f"focused #{el.id}"
    if action == "type":
        if el.password:
            raise ValueError("Flexie never types into a password field")
        if el.role not in TYPABLE:
            raise ValueError(f"#{el.id} is a {el.role}, not a text field")
        vp = None if ("\n" in text and newline == "shift+enter") else _pattern(el, P_VALUE, "IUIAutomationValuePattern")
        if vp is not None and not vp.CurrentIsReadOnly:
            vp.SetValue(text)
            return f'typed into #{el.id}' + read_back(el, text)
        if not pointer:
            raise ValueError(f"#{el.id} only takes typed keys, and background mode does not use your keyboard")
        el.com.SetFocus()
        time.sleep(0.05)
        type_text(text, newline=newline)
        return f"focused #{el.id} and typed" + read_back(el, text)
    if action == "press":
        for pid, iface, call in ((P_INVOKE, "IUIAutomationInvokePattern", "Invoke"),
                                 (P_TOGGLE, "IUIAutomationTogglePattern", "Toggle"),
                                 (P_SELITEM, "IUIAutomationSelectionItemPattern", "Select")):
            p = _pattern(el, pid, iface)
            if p is not None:
                getattr(p, call)()
                return f"pressed #{el.id}"
        p = _pattern(el, P_EXPAND, "IUIAutomationExpandCollapsePattern")
        if p is not None:
            (p.Collapse if p.CurrentExpandCollapseState == 1 else p.Expand)()
            return f"opened/closed #{el.id}"
        p = _pattern(el, P_LEGACY, "IUIAutomationLegacyIAccessiblePattern")   # classic Win32 controls
        if p is not None and (p.CurrentDefaultAction or ""):
            p.DoDefaultAction()
            return f"pressed #{el.id} ({p.CurrentDefaultAction})"
        if not pointer:
            raise ValueError(f"#{el.id} can only be clicked with the mouse, and background mode does not use it")
        return _click(el)
    raise ValueError(f"unknown action {action!r}")


# ------------------------------------------------------------------------------------------------ typing
class Interrupted(RuntimeError):
    """The window in front changed while typing: the rest was not typed."""


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort), ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.c_size_t)]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long), ("mouseData", ctypes.c_ulong),
                ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.c_size_t)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("u", _INPUTUNION)]


KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x0002, 0x0004
_VK = {"\n": 0x0D, "\r": 0x0D, "\t": 0x09}


# Characters web apps only react to as a real key press: Google Chat, Gmail, Docs and Slack open their
# "mention someone" list on the @ key itself, and a Unicode '@' arrives as text without opening it (seen live).
REAL_KEY_CHARS = frozenset("@#")
MENTION_PAUSE = 0.35


def _real_key(ch: str, ev) -> list:
    """The key presses that type ``ch`` on the current keyboard layout (e.g. Shift+2 for @), or [] when it has none."""
    try:
        code = ctypes.windll.user32.VkKeyScanW(ord(ch))
    except Exception:  # noqa: BLE001
        return []
    if code == -1 or code & 0xFFFF == 0xFFFF:
        return []
    vk, mods = code & 0xFF, (code >> 8) & 0xFF
    downs = [m for bit, m in ((1, 0x10), (2, 0x11), (4, 0x12)) if mods & bit]        # Shift, Ctrl, Alt
    return ([ev(vk=m) for m in downs] + [ev(vk=vk), ev(vk=vk, flags=KEYEVENTF_KEYUP)] +
            [ev(vk=m, flags=KEYEVENTF_KEYUP) for m in reversed(downs)])


def _key_inputs(ch: str) -> list:
    """Key down + up for one character: Enter / Tab as keys, everything else as UTF-16 units (KEYEVENTF_UNICODE),
    so Tamil, Hindi, accents and emoji arrive exactly (pyautogui.write drops anything that is not on the keyboard)."""
    def ev(vk=0, scan=0, flags=0):
        i = _INPUT(type=1)                              # INPUT_KEYBOARD
        i.u.ki = _KEYBDINPUT(vk, scan, flags, 0, 0)
        return i
    if ch in _VK:
        return [ev(vk=_VK[ch]), ev(vk=_VK[ch], flags=KEYEVENTF_KEYUP)]
    if ch in REAL_KEY_CHARS:
        real = _real_key(ch, ev)
        if real:
            return real
    units = ch.encode("utf-16-le")
    out = []
    for k in range(0, len(units), 2):
        code = int.from_bytes(units[k:k + 2], "little")
        out += [ev(scan=code, flags=KEYEVENTF_UNICODE), ev(scan=code, flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)]
    return out


def _shift_enter() -> list:
    def ev(vk, flags=0):
        i = _INPUT(type=1)
        i.u.ki = _KEYBDINPUT(vk, 0, flags, 0, 0)
        return i
    return [ev(0x10), ev(0x0D), ev(0x0D, KEYEVENTF_KEYUP), ev(0x10, KEYEVENTF_KEYUP)]


def type_text(text: str, interval: float = 0.004, newline: str = "enter") -> None:
    """Type ``text`` into the window in front (OpenSkydive backends/real.py _type_win): stops with Interrupted as
    soon as another window comes to the front, so the rest never lands in the wrong app. ``newline="shift+enter"``
    types line breaks as Shift+Enter (chat apps, where Enter sends)."""
    user32 = ctypes.windll.user32
    start = user32.GetForegroundWindow()
    text = text.replace("\r\n", "\n")
    for n, ch in enumerate(text):
        if user32.GetForegroundWindow() != start:
            raise Interrupted(f"another window came to the front after {n} of {len(text)} characters; stopped typing")
        events = _shift_enter() if ch == "\n" and newline == "shift+enter" else _key_inputs(ch)
        arr = (_INPUT * len(events))(*events)
        user32.SendInput(len(events), arr, ctypes.sizeof(_INPUT))
        if ch in REAL_KEY_CHARS:
            time.sleep(MENTION_PAUSE)                 # the app opens its mention list first, then reads the name
        elif interval:
            time.sleep(interval)


def _norm(s: str) -> str:
    return "".join(ch for ch in (s or "").casefold() if ch.isalnum())


def read_back(el: Element, text: str) -> str:
    """Read the field again after typing (Windows-MCP _read_back / Spacedive): '' when it cannot be read."""
    if el.password or not _norm(text):
        return ""
    try:
        time.sleep(0.1)
        value = el.com.GetCurrentPropertyValue(PROPS["value"])
    except Exception:  # noqa: BLE001
        return ""
    if not isinstance(value, str):
        return ""
    if _norm(text) in _norm(value):
        return " (checked: the field shows the text)"
    if not value.strip():
        return " (the field still looks empty: the text may not have arrived)"
    return " (the field shows different text than typed: check it)"


# ------------------------------------------------------------------------------------------------ windows
@dataclass
class Window:
    hwnd: int
    title: str
    process: str


def list_windows(limit: int = 30) -> list[Window]:
    """Visible top-level windows with a title (what the user could switch to), front-most first."""
    user32 = ctypes.windll.user32
    out: list[Window] = []
    enum_proc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, 4):      # 4 = GW_OWNER: skip owned popups
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if n <= 0:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        title = buf.value.strip()
        if title and title not in ("Program Manager", "Windows Input Experience") and not _own_window(hwnd):
            out.append(Window(int(hwnd), title[:MAX_TEXT], _process_name(hwnd)))
        return len(out) < limit
    user32.EnumWindows(enum_proc(cb), 0)
    return out


def find_window(name: str) -> Window | None:
    """The window whose title or program best matches ``name`` ("chrome", "outlook", "notepad")."""
    low = (name or "").lower().strip().removesuffix(".exe")
    low = low.removesuffix(" - google chrome").strip() if low not in ("google chrome",) else "chrome"
    if not low:
        return None
    wins = list_windows()
    for test in (lambda w: low == w.title.lower(),
                 lambda w: low in w.title.lower(),
                 lambda w: low in w.process.lower().removesuffix(".exe"),
                 lambda w: all(t in w.title.lower() for t in low.split())):
        hit = next((w for w in wins if test(w)), None)
        if hit:
            return hit
    return None


def bring_to_front(win: Window) -> bool:
    """Restore and focus a window. Windows refuses focus changes from background apps unless the calling process
    just received input; an ALT tap (an injected key, ignored by the watcher) satisfies that rule."""
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    if user32.IsIconic(win.hwnd):
        user32.ShowWindow(win.hwnd, 9)                                   # SW_RESTORE
    user32.keybd_event(0x12, 0, 0, 0)                                    # ALT down / up
    user32.keybd_event(0x12, 0, 2, 0)
    # Windows-Use: share input state with the window now in front, so SetForegroundWindow is allowed.
    fg = user32.GetForegroundWindow()
    fg_thread = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    me = kernel32.GetCurrentThreadId()
    attached = bool(fg_thread and fg_thread != me and user32.AttachThreadInput(me, fg_thread, True))
    try:
        ok = bool(user32.SetForegroundWindow(win.hwnd))
        user32.BringWindowToTop(win.hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(me, fg_thread, False)
    time.sleep(0.15)
    return ok or user32.GetForegroundWindow() == win.hwnd


def element_at(x: int, y: int) -> tuple[str, str] | None:
    """(role, name) of the control under screen point (x, y), read live; None when unknown."""
    try:
        uia = _client()
        g = _gen()
        e = uia.ElementFromPoint(g.tagPOINT(int(x), int(y)))
        return ROLES.get(e.CurrentControlType, "control"), _clean(e.CurrentName)
    except Exception:  # noqa: BLE001
        return None


def window_action(hwnd: int, action: str) -> str:
    """minimize | maximize | restore | close (close asks the app politely, like the X button)."""
    user32 = ctypes.windll.user32
    if action == "close":
        user32.PostMessageW(hwnd, 0x0010, 0, 0)                          # WM_CLOSE: the app may ask to save
        return "asked the window to close"
    codes = {"minimize": 6, "maximize": 3, "restore": 9}
    if action not in codes:
        raise ValueError(f"unknown window action {action!r}")
    user32.ShowWindow(hwnd, codes[action])
    return f"{action}d the window"


# ------------------------------------------------------------------------------------------------ more actions
def select_option(snap: Snapshot, el_id: int, option: str, pointer: bool = True) -> str:
    """Pick ``option`` in dropdown / list #el_id (opens it, selects the item by its name, closes it)."""
    el = snap.get(el_id)
    if el is None:
        raise ValueError(f"there is no control #{el_id}")
    _recheck(el)
    g = _gen()
    exp = _pattern(el, P_EXPAND, "IUIAutomationExpandCollapsePattern")
    if exp is not None:
        exp.Expand()
        time.sleep(0.25)
    uia = _client()
    items = el.com.FindAll(g.TreeScope_Descendants, uia.CreateTrueCondition())
    want = option.strip().lower()
    best = None
    for i in range(items.Length):
        it = items.GetElement(i)
        name = _clean(it.CurrentName).lower()
        if name == want:
            best = it
            break
        if best is None and want in name:
            best = it
    if best is None:
        if exp is not None:
            exp.Collapse()
        raise ValueError(f"'{option}' is not one of the choices of #{el_id}")
    try:
        best.GetCurrentPattern(P_SELITEM).QueryInterface(g.IUIAutomationSelectionItemPattern).Select()
    except Exception:  # noqa: BLE001 - some lists only react to a click
        if not pointer:
            raise ValueError("that list only reacts to the mouse, and background mode does not use it") from None
        r = best.CurrentBoundingRectangle
        import pyautogui
        pyautogui.click((r.left + r.right) // 2, (r.top + r.bottom) // 2)
    if exp is not None:
        try:
            exp.Collapse()
        except Exception:  # noqa: BLE001
            pass
    return f"chose '{option}' in #{el_id}"


def read_text(snap: Snapshot, el_id: int | None = None, limit: int = 1500) -> str:
    """The text of control #el_id (its value, or a document's text), or of the whole window."""
    if el_id is None:
        return " | ".join(full_name(e) + (f": {e.value}" if e.value and not e.password else "")
                          for e in snap.elements if e.name)[:limit]
    el = snap.get(el_id)
    if el is None:
        raise ValueError(f"there is no control #{el_id}")
    if el.password:
        return "(a password field: not read)"
    try:
        tp = el.com.GetCurrentPattern(10014)                             # TextPattern
        if tp:
            rng = tp.QueryInterface(_gen().IUIAutomationTextPattern).DocumentRange
            return _clean_long(rng.GetText(limit))
    except Exception:  # noqa: BLE001
        pass
    return (el.value or full_name(el))[:limit]


def full_name(e: Element) -> str:
    """The control's whole name (the table cuts names at MAX_TEXT characters)."""
    if len(e.name) < MAX_TEXT - 1 or e.com is None:
        return e.name
    try:
        return _clean_long(e.com.CurrentName) or e.name
    except Exception:  # noqa: BLE001
        return e.name


def _clean_long(s: str) -> str:
    return " ".join(str(s or "").split())


def drag(snap: Snapshot, from_id: int, to_id: int) -> str:
    """Drag control #from_id onto #to_id with the mouse (files onto folders, cards onto lists, sliders)."""
    a, b = snap.get(from_id), snap.get(to_id)
    if a is None or b is None:
        raise ValueError("both controls must be in the current table")
    _recheck(a)
    _recheck(b)
    import pyautogui
    pyautogui.moveTo(*a.center, duration=0.25)
    pyautogui.dragTo(*b.center, duration=0.6, button="left")
    return f"dragged #{from_id} onto #{to_id}"
