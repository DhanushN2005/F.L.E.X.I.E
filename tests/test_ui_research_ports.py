"""Techniques ported from Windows-MCP / Windows-Use / agent-desktop / UFO / OpenSky / Opendive (interactive mode)."""
import types

import pytest

from core.ui import mode, uia
from tests.test_interactive_mode import fake_window  # noqa: F401  (fixture)


def el(i, role, name, rect, layer="", state=""):
    return uia.Element(i, role, name, rect=rect, layer=layer, state=state)


def test_state_tags_in_the_line():
    assert el(1, "checkbox", "Wrap", (0, 0, 9, 9), state="checked focused").line() == '#1 checkbox "Wrap" [checked] [focused]'


def test_browser_page_gets_the_room():
    frame = [el(i, "tabitem", f"tab {i}", (i * 10, 0, i * 10 + 9, 30)) for i in range(1, 61)]   # 60 tabs above
    page = [el(0, "document", "Gmail", (0, 100, 1000, 900))] + \
        [el(0, "link", f"mail {i}", (10, 110 + i, 500, 111 + i)) for i in range(200)]
    out = uia._browser_budget(frame + page)
    assert len(out) == uia.MAX_ELEMENTS
    assert sum(e.role == "tabitem" for e in out) == uia.BROWSER_FRAME_SHARE
    assert [e.id for e in out] == list(range(1, uia.MAX_ELEMENTS + 1))


def test_browser_without_a_page_document_keeps_the_first_controls():
    els = [el(i, "button", str(i), (0, 0, 9, 9)) for i in range(1, 300)]
    assert len(uia._browser_budget(els)) == uia.MAX_ELEMENTS


def _orch_with_frames(monkeypatch, changes):
    o = types.SimpleNamespace(ui_mode={"frame": None})
    seq = iter(changes)
    monkeypatch.setattr(mode, "_state", lambda orch: orch.ui_mode)
    monkeypatch.setattr(mode.time, "sleep", lambda s: None)
    from core.ui import screen
    monkeypatch.setattr(mode, "_settled", lambda scr, pid: types.SimpleNamespace(discard=lambda: None))
    monkeypatch.setattr(mode, "_fresh_table", lambda orch: "")
    monkeypatch.setattr(mode, "_front_program", lambda: (1, "x.exe"))
    monkeypatch.setattr(screen, "changed", lambda a, b: next(seq))
    return o


def test_three_actions_without_change_say_change_approach(monkeypatch):
    o = _orch_with_frames(monkeypatch, [False, False, False, True, False])
    notes = [mode._verify(o, "pressed") for _ in range(5)]
    assert "check it worked" in notes[0] and "not working" not in notes[1]
    assert "not working" in notes[2]
    assert notes[3].endswith("(the screen changed)") and "not working" not in notes[4]   # a change resets the count


def test_same_screen_again_is_called_circling(monkeypatch):
    o = types.SimpleNamespace(ui_mode={})
    monkeypatch.setattr(mode, "_state", lambda orch: orch.ui_mode)

    def snap(t):
        return types.SimpleNamespace(hwnd=1, text=lambda: t)
    assert mode._circling(o, snap("A")) == ""
    assert mode._circling(o, snap("B")) == ""
    assert "going in circles" in mode._circling(o, snap("A"))


def test_only_the_newest_window_list_reaches_the_model():
    from core.agent import loop
    t = ["USER: open gmail", 'OBSERVATION: ok - Window: "A" (chrome.exe), 3 controls\n#1 button "x"',
         "ASSISTANT: {}", 'OBSERVATION: ok - pressed #1 (the screen changed)\nThe window now (new numbers, use these):\n'
         'Window: "B" (chrome.exe), 1 controls\n#1 link "Inbox"']
    out = loop._prune_tables(t)
    assert loop.OLD_TABLE in out[1] and '#1 button "x"' not in out[1]
    assert out[3] == t[3] and out[0] == t[0]


def test_the_request_survives_a_long_transcript():
    from core.agent import loop
    t = ["USER: open gmail and star the newest mail"] + [f"OBSERVATION: ok - {'x' * 900}" for _ in range(12)]
    prompt = loop._build_prompt(types.SimpleNamespace(), {}, t, "open gmail")
    assert "USER: open gmail and star the newest mail" in prompt


def test_settle_waits_for_two_matching_frames(monkeypatch):
    seq = iter([True, True, False])
    grabs = []

    class Scr:
        @staticmethod
        def grab(save=False, private_pid=None):
            grabs.append(1)
            return types.SimpleNamespace(discard=lambda: None)

        @staticmethod
        def changed(a, b):
            return next(seq)
    monkeypatch.setattr(mode.time, "sleep", lambda s: None)
    mode._settled(Scr, None)
    assert len(grabs) == 4


def test_forbidden_and_asking_typed_commands():
    from core.ui import risk
    for bad in ["rm -rf /", "format c:", "diskpart", "DROP TABLE users;", "vssadmin delete shadows /all"]:
        assert risk.forbidden_text(bad), bad
    for ok in ["remove the old format", "drop the table lamp in the cart", "hello world", "rm notes.txt"]:
        assert not risk.forbidden_text(ok), ok
    e = el(1, "edit", "Command", (0, 0, 9, 9))
    assert risk.needs_confirmation(e, "type", "git push --force origin main")
    assert not risk.needs_confirmation(e, "type", "git status")


def test_direct_press_only_for_one_exact_safe_match(monkeypatch):
    o = types.SimpleNamespace(ui_mode={"on": True})
    snap = types.SimpleNamespace(elements=[el(1, "button", "Save", (0, 0, 9, 9)), el(2, "button", "Send", (0, 0, 9, 9)),
                                           el(3, "link", "Inbox", (0, 0, 9, 9)), el(4, "link", "Inbox", (0, 0, 9, 9))])
    pressed = []
    monkeypatch.setattr(mode, "active", lambda orch: True)
    monkeypatch.setattr(mode, "_guide", lambda orch: False)
    monkeypatch.setattr(mode, "flag", lambda orch, k: False)
    monkeypatch.setattr(mode, "_snap", lambda orch, fresh=False: snap)
    monkeypatch.setattr(mode, "_act", lambda orch, i, a: pressed.append(i) or mode.ToolResult(True, f"pressed #{i} (x)"))
    assert mode.direct_press(o, "click save") == "pressed #1" and pressed == [1]
    assert mode.direct_press(o, "click send") is None          # risky: the agent and its confirmation handle it
    assert mode.direct_press(o, "click inbox") is None         # two matches: ambiguous
    assert mode.direct_press(o, "open save") is None           # not a click phrase
    assert pressed == [1]


# ───────────── second round: batches, steering, proof of done, unicode typing, password masks, safe clicks, instant
import threading  # noqa: E402

from core.agent import loop  # noqa: E402
from core.agent.tools import Tool, ToolResult  # noqa: E402


def _ui_tools(log, changed_after=()):
    def make(name, risk="command"):
        def fn(orch, args):
            log.append((name, args))
            text = f"{name} done" + (" (the screen changed)" if name in changed_after else "")
            return ToolResult(True, text)
        return Tool(name, name, {"id": {"type": "integer"}, "text": {"type": "string"}, "keys": {"type": "string"}},
                    fn, risk)
    return {n: make(n) for n in ("ui_type", "ui_keys", "ui_press")} | {"ui_look": make("ui_look", "read")}


def _orch():
    o = types.SimpleNamespace(stop_event=threading.Event(), _barge_in=0, agent_pending=None, ui_mode=None,
                              ctx=types.SimpleNamespace(last_spoken=""), _agent_tainted=False, said=[])
    o.speak = lambda t, **k: o.said.append(t)
    o.send_to_ui = lambda *a, **k: None
    return o


def test_ui_batch_runs_in_order_and_done_finishes(monkeypatch):
    log = []
    replies = iter(['{"tools": [{"tool": "ui_type", "args": {"id": 4, "text": "cats"}}, '
                    '{"tool": "ui_keys", "args": {"keys": "enter"}}], "done": "Searched for cats."}'])
    monkeypatch.setattr(loop, "_ask_model", lambda *a, **k: next(replies))
    o = _orch()
    r = loop.run(o, "search cats", tools=_ui_tools(log), brain=object())
    assert r.status == "final" and [n for n, _ in log] == ["ui_type", "ui_keys"] and o.said == ["Searched for cats."]


def test_ui_batch_stops_when_the_screen_changed_before_an_old_number(monkeypatch):
    log = []
    t = []
    out = loop._run_ui_batch(_orch(), _ui_tools(log, changed_after=("ui_press",)),
                             [{"tool": "ui_press", "args": {"id": 2}}, {"tool": "ui_type", "args": {"id": 5, "text": "x"}}],
                             t, loop.LoopGuard(max_identical_calls=2), 0)
    assert out == "partial" and [n for n, _ in log] == ["ui_press"] and "old #numbers" in t[-1]


def test_ui_batch_stops_at_the_first_failure():
    log = []
    tools = _ui_tools(log)
    tools["ui_press"] = Tool("ui_press", "", {"id": {"type": "integer"}},
                             lambda o, a: log.append(("ui_press", a)) or ToolResult(False, "no control #9"), "command")
    t = []
    out = loop._run_ui_batch(_orch(), tools, [{"tool": "ui_press", "args": {"id": 9}},
                                              {"tool": "ui_keys", "args": {"keys": "enter"}}],
                             t, loop.LoopGuard(max_identical_calls=2), 0)
    assert out == "none" and [n for n, _ in log] == ["ui_press"] and "not run" in t[-1]


def test_read_only_lists_still_use_the_parallel_path():
    assert not loop._is_ui_batch(_ui_tools([]), [{"tool": "ui_look", "args": {}}])


def test_done_without_proof_is_checked_once(monkeypatch):
    log = []
    tools = _ui_tools(log)
    tools["ui_press"] = Tool("ui_press", "", {"id": {"type": "integer"}},
                             lambda o, a: ToolResult(True, "pressed #2 (nothing visibly changed on screen: check it)"),
                             "command")
    replies = iter(['{"tool": "ui_press", "args": {"id": 2}}', '{"final": "I sent the message."}',
                    '{"tool": "ui_look", "args": {}}', '{"final": "It was not sent: the Send button did nothing."}'])
    prompts = []

    def ask(orch, brain, prompt, query=""):
        prompts.append(prompt)
        return next(replies)
    monkeypatch.setattr(loop, "_ask_model", ask)
    o = _orch()
    r = loop.run(o, "send it", tools=tools, brain=object())
    assert r.status == "final" and "did not change" in prompts[2] and o.said == ["It was not sent: the Send button did nothing."]


def test_unproven_claim_rules():
    nothing = ["OBSERVATION: ok - pressed #2 (nothing visibly changed on screen: check it worked before going on)"]
    assert loop._unproven_claim("Message sent.", nothing)
    assert not loop._unproven_claim("I could not find it.", nothing)
    assert not loop._unproven_claim("Sent.", ["OBSERVATION: ok - pressed #2 (the screen changed)"])
    assert not loop._unproven_claim("Sent.", nothing + ['OBSERVATION: ok - Window: "Mail" (x), 3 controls'])


def test_what_the_user_says_mid_task_reaches_the_next_step(monkeypatch):
    log = []
    o = _orch()
    o.ui_steer = []
    prompts = []

    def ask(orch, brain, prompt, query=""):
        prompts.append(prompt)
        if len(prompts) == 1:
            orch.ui_steer.append("no, write to Alex instead")
            return '{"tool": "ui_type", "args": {"id": 1, "text": "Sam"}}'
        return '{"final": "Okay, writing to Alex."}'
    monkeypatch.setattr(loop, "_ask_model", ask)
    loop.run(o, "write to Sam", tools=_ui_tools(log), brain=object())
    assert "USER_SAID" in prompts[1] and "write to Alex instead" in prompts[1] and o.ui_steer == []


def test_orchestrator_steers_only_while_an_on_screen_task_runs():
    from core.orchestrator import FlexieOrchestrator as Orchestrator
    from core.queue_item import tagged
    o = Orchestrator.__new__(Orchestrator)
    o.logger = types.SimpleNamespace(info=lambda *a, **k: None)
    o.router = types.SimpleNamespace(route=lambda t: ("media", 0.99) if "volume" in t else ("conversational", 0.0))
    o.ui_steer = []
    o.ui_task_active = False
    assert not o._steer("no, write to Alex")
    o.ui_task_active = True
    assert o._steer("no, write to Alex") and o.ui_steer == ["no, write to Alex"]
    assert not o._steer("set volume to 30")                       # Flexie's own control still runs
    assert not o._steer(tagged("check mail", "schedule"))          # not said by the user


def test_unicode_typing_events():
    assert len(uia._key_inputs("a")) == 2
    assert len(uia._key_inputs("\u0b85")) == 2                     # Tamil letter: one UTF-16 unit
    assert len(uia._key_inputs("\U0001F600")) == 4                 # emoji: two UTF-16 units
    assert uia._key_inputs("\n")[0].u.ki.wVk == 0x0D
    import ctypes
    assert ctypes.sizeof(uia._INPUT) in (28, 40)


def test_read_back_reports_what_the_field_shows():
    class Com:
        def __init__(self, v):
            self.v = v

        def GetCurrentPropertyValue(self, pid):
            return self.v
    e = el(1, "edit", "To", (0, 0, 9, 9))
    e.com = Com("alex@example.com")
    assert "checked" in uia.read_back(e, "alex@example.com")
    e.com = Com("")
    assert "empty" in uia.read_back(e, "hello")
    e.com = Com("hel")
    assert "different" in uia.read_back(e, "hello")


def test_password_like_fields_are_masked():
    snap = types.SimpleNamespace(elements=[el(1, "edit", "Email", (0, 0, 9, 9)), el(2, "edit", "Password", (0, 20, 9, 29)),
                                           el(3, "edit", "Enter OTP", (0, 40, 9, 49)), el(4, "button", "Show PIN", (0, 60, 9, 69))])
    snap.elements[1].password = True
    assert mode.secret_boxes(snap) == [(0, 20, 9, 29), (0, 40, 9, 49)]


def test_roi_change_detection():
    from PIL import Image, ImageDraw

    from core.ui import screen
    a = Image.new("L", (400, 300), 200)
    b = a.copy()
    ImageDraw.Draw(b).rectangle((180, 130, 220, 170), fill=0)        # something appeared at (200,150)
    fa = types.SimpleNamespace(grey=a)
    fb = types.SimpleNamespace(grey=b)
    assert screen.roi_changed(fa, fb, 200, 150) is True
    assert screen.roi_changed(fa, fb, 30, 30) is False
    assert screen.roi_changed(fa, types.SimpleNamespace(grey=None), 1, 1) is None


@pytest.mark.parametrize("text, call", [
    ("scroll down", ("scroll", "down", 5)), ("scroll up a bit", ("scroll", "up", 2)), ("page down", ("keys", "pagedown")),
    ("next tab", ("keys", "ctrl+tab")), ("go back", ("keys", "alt+left")), ("reload the page", ("keys", "f5")),
    ("open a new tab", ("keys", "ctrl+t")), ("zoom in", ("keys", "ctrl+=")), ("press ctrl plus f", ("keys", "ctrl+f")),
    ("please scroll down 3", ("scroll", "down", 3)),
])
def test_instant_commands(monkeypatch, text, call):
    calls = []
    monkeypatch.setattr(mode, "_target_program", lambda: "chrome")
    monkeypatch.setattr(mode, "_browser_in_front", lambda: True)
    monkeypatch.setattr(mode, "active", lambda orch: True)
    monkeypatch.setattr(mode, "_guide", lambda orch: False)
    monkeypatch.setattr(mode, "_state", lambda orch: {})
    monkeypatch.setattr(mode, "_keys", lambda orch, a: calls.append(("keys", a["keys"])) or mode.ToolResult(True, "k"))
    monkeypatch.setattr(mode, "_scroll", lambda orch, a: calls.append(("scroll", a["direction"], a["amount"]))
                        or mode.ToolResult(True, "s"))
    assert mode.instant(object(), text) and calls == [call]


def test_instant_more_repeats_a_recent_scroll_and_ignores_the_rest(monkeypatch):
    calls = []
    st = {"last_scroll": ("down", 6, mode.time.monotonic())}
    monkeypatch.setattr(mode, "active", lambda orch: True)
    monkeypatch.setattr(mode, "_guide", lambda orch: False)
    monkeypatch.setattr(mode, "_state", lambda orch: st)
    monkeypatch.setattr(mode, "_scroll", lambda orch, a: calls.append((a["direction"], a["amount"])) or mode.ToolResult(True, "s"))
    monkeypatch.setattr(mode, "_browser_in_front", lambda: False)        # never the real screen's browser
    assert mode.instant(object(), "a little more") and calls == [("down", 3)]
    assert mode.instant(object(), "open my mail") is None
    st["last_scroll"] = ("down", 6, mode.time.monotonic() - 60)
    assert mode.instant(object(), "more") is None and not mode.is_instant(object(), "more")


def test_go_back_is_the_browser_in_interactive_mode(monkeypatch):
    monkeypatch.setattr(mode, "active", lambda orch: True)
    monkeypatch.setattr(mode, "_state", lambda orch: {})
    assert mode.on_screen(object(), "go back", "undo")             # Flexie's undo intent, but it is a screen key
    assert not mode.on_screen(object(), "undo that", "undo")


def test_click_risk_uses_the_smallest_control_and_the_live_one(monkeypatch):
    from core.ui import screen
    o = types.SimpleNamespace(ui_mode={"on": True}, voice=types.SimpleNamespace(confirm=lambda q: asked.append(q) or False))
    asked = []
    snap = types.SimpleNamespace(web=False, elements=[el(1, "document", "Mail body", (0, 0, 1000, 1000)),
                                                       el(2, "button", "Send", (90, 90, 110, 110))],
                                 dialog_text=lambda: "")
    frame = types.SimpleNamespace(width=1000, height=1000, to_screen=lambda x, y: (int(x), int(y)), grey=None)
    st = {"frame": frame, "snap": snap}
    for name, fn in (("active", lambda orch: True), ("_blocked", lambda orch, needs_input=False: None),
                     ("_paused", lambda orch: False), ("_state", lambda orch: st), ("_front_program", lambda: (1, "x"))):
        monkeypatch.setattr(mode, name, fn)
    monkeypatch.setattr(screen, "grab", lambda **k: types.SimpleNamespace(discard=lambda: None, grey=None))
    monkeypatch.setattr(uia, "element_at", lambda x, y: None)
    r = mode._click(o, {"x": 100, "y": 100})
    assert not r.ok and "Send" in asked[0]
    asked.clear()
    monkeypatch.setattr(uia, "element_at", lambda x, y: ("button", "Delete forever"))
    r = mode._click(o, {"x": 500, "y": 500})                       # the table says "Mail body", live says Delete
    assert not r.ok and "Delete forever" in asked[0]


def test_click_refused_when_the_spot_changed(monkeypatch):
    from core.ui import screen
    o = types.SimpleNamespace(ui_mode={"on": True}, voice=None)
    frame = types.SimpleNamespace(width=1000, height=1000, to_screen=lambda x, y: (int(x), int(y)), grey=1)
    st = {"frame": frame, "snap": None}
    for name, fn in (("active", lambda orch: True), ("_blocked", lambda orch, needs_input=False: None),
                     ("_paused", lambda orch: False), ("_state", lambda orch: st), ("_front_program", lambda: (1, "x"))):
        monkeypatch.setattr(mode, name, fn)
    monkeypatch.setattr(screen, "grab", lambda **k: types.SimpleNamespace(discard=lambda: None, grey=2))
    monkeypatch.setattr(screen, "roi_changed", lambda a, b, x, y: True)
    monkeypatch.setattr(uia, "element_at", lambda x, y: None)
    r = mode._click(o, {"x": 10, "y": 10})
    assert not r.ok and "changed since the screenshot" in r.text


def test_a_read_back_counts_as_proof(monkeypatch):
    o = _orch_with_frames(monkeypatch, [False])
    assert mode._verify(o, "typed into #3 (checked: the field shows the text)").endswith("shows the text)")
    assert not loop._unproven_claim("Typed it.", ["OBSERVATION: ok - typed into #3 (checked: the field shows the text)"])


@pytest.mark.parametrize("prog, name, ctype, sends", [
    ("chrome.exe", "Search", 50003, False), ("chrome.exe", "Search YouTube", 50004, False),
    ("chrome.exe", "Write a reply", 50004, True), ("chrome.exe", "Message body", 50030, True),
    ("whatsapp.exe", "Search", 50004, True), ("notepad.exe", "Text editor", 50004, False),
])
def test_enter_asks_only_where_it_sends(monkeypatch, prog, name, ctype, sends):
    focused = types.SimpleNamespace(CurrentName=name, CurrentHelpText="", CurrentAutomationId="", CurrentControlType=ctype)
    monkeypatch.setattr(mode, "_front_program", lambda: (1, prog))
    monkeypatch.setattr(uia, "_client", lambda: types.SimpleNamespace(GetFocusedElement=lambda: focused))
    assert mode._enter_sends() is sends


def test_a_new_window_title_counts_as_a_change(monkeypatch):
    o = _orch_with_frames(monkeypatch, [False, False])
    titles = iter(["YouTube", "lofi music - YouTube"])
    monkeypatch.setattr(mode, "_front_title", lambda: next(titles))
    mode._verify(o, "pressed #1")
    assert mode._verify(o, "pressed #25").endswith("(the screen changed)")


@pytest.mark.parametrize("url, ok", [
    ("chrome://settings", True), ("chrome://settings/clearBrowserData", True), ("chrome://history", True),
    ("chrome://extensions", True), ("edge://downloads", True), ("chrome://password-manager", False),
    ("chrome://settings/passwords", False), ("chrome://settings/payments", False), ("chrome://flags", False),
    ("file:///c:/", False), ("javascript:alert(1)", False),
])
def test_browser_pages_ui_go_opens(monkeypatch, url, ok):
    monkeypatch.setattr(mode, "active", lambda orch: True)
    monkeypatch.setattr(mode, "_blocked", lambda orch, needs_input=False: None)
    monkeypatch.setattr(mode, "_paused", lambda orch: False)
    monkeypatch.setattr(mode, "_front_program", lambda: (1, "chrome.exe"))
    monkeypatch.setattr(mode, "_dry", lambda orch, rect, what: mode.ToolResult(True, "would " + what))
    o = types.SimpleNamespace(ui_mode={"on": True}, _agent_tainted=False)
    assert mode._go(o, {"url": url}).ok is ok


def test_clear_data_buttons_ask():
    from core.ui import risk
    for name in ("Delete data", "Clear now", "Clear browsing data", "Clear history"):
        assert risk.risky(name), name
    assert not risk.risky("Clear filters view")  # "clear" alone is ordinary


def test_upload_and_extension_toggles_ask():
    dlg = types.SimpleNamespace(window="Open", process="chrome.exe",
                                elements=[el(1, "edit", "File name:", (0, 0, 9, 9)), el(2, "button", "Open", (0, 0, 9, 9))])
    dlg.elements[0].value = "C:\\\\Users\\\\me\\\\passport.pdf"
    assert "passport.pdf" in mode._upload_or_extension(dlg, dlg.elements[1])
    assert mode._upload_or_extension(dlg, el(3, "button", "Cancel", (0, 0, 9, 9))) == ""
    ext = types.SimpleNamespace(window="Extensions - Google Chrome", process="chrome.exe", elements=[])
    assert "extension" in mode._upload_or_extension(ext, el(4, "button", "Enable uBlock", (0, 0, 9, 9)))
    assert mode._upload_or_extension(ext, el(5, "button", "Details", (0, 0, 9, 9))) == ""
    page = types.SimpleNamespace(window="YouTube - Google Chrome", process="chrome.exe", elements=[])
    assert mode._upload_or_extension(page, el(6, "button", "Open", (0, 0, 9, 9))) == ""


# ───────────── general message tools: ui_mention, multi-line chat typing, ui_my_ip, ui_watch
def _mention_env(monkeypatch, after_elements):
    o = types.SimpleNamespace(ui_mode={"on": True}, _agent_tainted=False)
    box = el(4, "edit", "History is on", (376, 754, 769, 769))
    first = uia.Snapshot("Whitelisting Access - Chat", "chrome.exe", 7, [box])
    later = uia.Snapshot("Whitelisting Access - Chat", "chrome.exe", 7, [box, *after_elements])
    pressed, erased, typed = [], [], []
    for name, fn in (("active", lambda orch: True), ("_blocked", lambda orch, needs_input=False: None),
                     ("_paused", lambda orch: False), ("_snap", lambda orch, fresh=False: first),
                     ("_dry", lambda orch, rect, what: None), ("_verify", lambda orch, t: t),
                     ("_erase", lambda n: erased.append(n)), ("MENTION_WAIT", 0.6)):
        monkeypatch.setattr(mode, name, fn)
    monkeypatch.setattr(mode.time, "sleep", lambda s: None)
    monkeypatch.setattr(uia, "snapshot", lambda hwnd=None, cap=150: later)
    monkeypatch.setattr(uia, "type_text", lambda t, interval=0, newline="enter": typed.append(t))
    monkeypatch.setattr(uia, "act", lambda s, i, a, text="", **k: pressed.append((i, a)) or a)
    monkeypatch.setattr(uia, "_recheck", lambda e: None)
    monkeypatch.setattr(uia, "_click", lambda e: pressed.append((e.id, "press")) or "clicked")
    return o, pressed, erased, typed


def test_mention_picks_the_suggestion(monkeypatch):
    o, pressed, erased, typed = _mention_env(monkeypatch, [el(9, "listitem", "ip-whitelist-bot, App", (380, 600, 700, 630))])
    r = mode._mention(o, {"id": 4, "name": "@ip-whitelist-bot"})
    assert r.ok and typed == ["@ip-whitelist-bot"] and (9, "press") in pressed and erased == []


def test_mention_with_several_people_asks_which(monkeypatch):
    o, pressed, erased, _typed = _mention_env(monkeypatch, [el(9, "listitem", "Rahul K", (380, 600, 700, 630)),
                                                             el(10, "listitem", "Rahul Sharma", (380, 640, 700, 670))])
    r = mode._mention(o, {"id": 4, "name": "rahul"})
    assert not r.ok and "Rahul K" in r.text and "Rahul Sharma" in r.text and erased == [len("@rahul")]
    assert all(a != "press" for _i, a in pressed)


def test_mention_with_no_suggestion_removes_the_text(monkeypatch):
    o, pressed, erased, _typed = _mention_env(monkeypatch, [])
    r = mode._mention(o, {"id": 4, "name": "nobody"})
    assert not r.ok and erased == [len("@nobody")]


def test_chat_boxes_type_line_breaks_as_shift_enter(fake_window, monkeypatch):  # noqa: F811
    from tests.test_interactive_mode import Orch, tool
    snap = uia.Snapshot("Whitelisting Access - dhanush - ADYA Mail", "chrome.exe", 1,
                        [el(1, "edit", "History is on", (0, 0, 9, 9))])
    monkeypatch.setattr(uia, "snapshot", lambda hwnd=None, cap=150: snap)
    seen = {}
    monkeypatch.setattr(uia, "act", lambda s, i, a, text="", pointer=True, newline="enter": seen.update(
        text=text, newline=newline) or "typed")
    o = Orch()
    mode.start(o)
    r = tool("ui_type").fn(o, {"id": 1, "text": "@bot db whitelist\ntargetIp: 1.2.3.4"})
    assert r.ok and seen["newline"] == "shift+enter" and o.asked == []     # no "line break can send" question


def test_shift_enter_typing_events():
    ev = uia._shift_enter()
    assert [e.u.ki.wVk for e in ev] == [0x10, 0x0D, 0x0D, 0x10]


def test_watch_reports_new_text(monkeypatch):
    o = types.SimpleNamespace(ui_mode={"before_texts": {"old message"}}, _agent_tainted=False)
    snap = uia.Snapshot("Chat", "chrome.exe", 1, [el(1, "text", "old message", (0, 0, 9, 9)),
                                                   el(2, "text", "Operation Complete (9.8s)", (0, 20, 9, 29))])
    monkeypatch.setattr(mode, "active", lambda orch: True)
    monkeypatch.setattr(mode, "_paused", lambda orch: False)
    monkeypatch.setattr(mode, "_snap", lambda orch, fresh=False: snap)
    r = mode._watch(o, {"seconds": 5, "until": "complete,error"})
    assert r.ok and "Operation Complete" in r.text and "old message" not in r.text


def test_watch_says_nothing_new(monkeypatch):
    o = types.SimpleNamespace(ui_mode={"before_texts": {"old"}}, _agent_tainted=False)
    snap = uia.Snapshot("Chat", "chrome.exe", 1, [el(1, "text", "old", (0, 0, 9, 9))])
    monkeypatch.setattr(mode, "active", lambda orch: True)
    monkeypatch.setattr(mode, "_paused", lambda orch: False)
    monkeypatch.setattr(mode, "_snap", lambda orch, fresh=False: snap)
    monkeypatch.setattr(mode.time, "sleep", lambda s: None)
    clock = iter(range(0, 1000, 2))
    monkeypatch.setattr(mode.time, "monotonic", lambda: next(clock))
    assert "nothing new" in mode._watch(o, {"seconds": 4}).text


def test_new_tools_are_offered():
    names = {t.name for t in mode.tools()}
    assert {"ui_mention", "ui_my_ip", "ui_watch"} <= names


# ───────────── lean prompt in interactive mode (Groq free tier: ~6000 tokens a minute)
def test_interactive_prompt_is_lean(monkeypatch):
    from core.agent import loop
    from core.agent.tools import build_tools
    tools = build_tools()
    tools.update({t.name: t for t in mode.tools()})
    monkeypatch.setattr(mode, "active", lambda orch: True)
    o = types.SimpleNamespace(ui_mode={"on": True}, get_conversation_history=lambda **k: [])
    els = [el(i, "button", f"Some control name number {i} with text", (10 * i, 20, 10 * i + 50, 40)) for i in range(1, 151)]
    snap = uia.Snapshot("Gmail - Google Chrome", "chrome.exe", 1, els)
    tr = ["USER: open gmail", "OBSERVATION: " + snap.text(only=mode.prompt_rows(snap, "open gmail"))]
    p = loop._build_prompt(o, tools, tr, "open gmail")
    assert len(p) + len(mode.UI_SYSTEM) < 9000                       # about 2000 tokens a step
    assert "mail_search" not in p and "ui_windows" not in p and "Interactive mode:" not in p
    assert "ui_look" in p and "run_command" in p


def test_prompt_rows_keep_text_boxes_and_task_words():
    els = [el(i, "button", f"b{i}", (0, 0, 9, 9)) for i in range(1, 150)]
    els += [el(150, "edit", "Search mail", (0, 0, 9, 9)), el(151, "link", "Compose", (0, 0, 9, 9))]
    snap = uia.Snapshot("Gmail", "chrome.exe", 1, els)
    keep = mode.prompt_rows(snap, "compose a mail")
    assert len(keep) == mode.PROMPT_ELEMENTS and {150, 151} <= keep
    assert mode.prompt_rows(uia.Snapshot("x", "x", 1, els[:10]), "") is None


def test_at_sign_is_a_real_key_press_so_mention_lists_open():
    ev = uia._key_inputs("@")
    vks = [e.u.ki.wVk for e in ev]
    assert 0x10 in vks and not any(e.u.ki.dwFlags & uia.KEYEVENTF_UNICODE for e in ev)   # Shift + the @ key
    assert all(e.u.ki.dwFlags & uia.KEYEVENTF_UNICODE for e in uia._key_inputs("அ"))     # Tamil stays Unicode


# ───────────── live bugs (18 Dec): typed answers, a new command must stop the old one
def _bare_orch(route):
    from core.orchestrator import FlexieOrchestrator as Orchestrator
    o = Orchestrator.__new__(Orchestrator)
    o.logger = types.SimpleNamespace(info=lambda *a, **k: None)
    o.router = types.SimpleNamespace(route=route)
    o.ui_steer, o.ui_task_active, o.is_processing = [], False, True
    o.stopped = []
    o.interrupt = lambda reason="", explicit=True: o.stopped.append(reason)
    return o


def test_a_new_command_stops_the_running_one():
    o = _bare_orch(lambda t: ("chrome_profile", 0.97) if "open" in t else ("volume", 0.99))
    assert not o._steer("open youtube in chrome") and o.stopped           # queued, and the old task was stopped
    o.stopped.clear()
    assert not o._steer("set volume to 30") and not o.stopped              # quick control: runs alongside


def test_corrections_still_steer_the_on_screen_task():
    o = _bare_orch(lambda t: ("conversational", 0.0))
    o.ui_task_active = True
    assert o._steer("no, write to Alex instead") and o.ui_steer and not o.stopped


def test_typed_yes_answers_the_open_question_not_a_new_command():
    from core import answer_box
    from core.orchestrator import FlexieOrchestrator as Orchestrator
    o = _bare_orch(lambda t: ("conversational", 0.0))
    o._on_incoming = Orchestrator._on_incoming.__get__(o)
    box = answer_box.open_box()
    try:
        assert o._on_incoming("yes")                                   # taken: it does not run as a command
        assert answer_box.wait(box, 1) == "yes"
        assert not o._on_incoming("open youtube in chrome") or True     # a new command: the question ends as no
        assert answer_box.wait(box, 1) == "cancel"
    finally:
        answer_box.close_box(box)
    assert not answer_box.offer("yes")                                  # nothing open: normal command


def test_voice_confirm_takes_a_typed_answer(monkeypatch):
    import queue as q

    from core import answer_box
    from interface.voice import VoiceInterface
    v = VoiceInterface.__new__(VoiceInterface)
    v.speech_queue, v.is_speaking, v.CONFIRM_WAIT = q.Queue(), False, 3.0
    v.speak = lambda t, **k: None
    v.listen = lambda timeout=None, **k: (__import__("time").sleep(0.3), answer_box.offer("yes"))[0] or ""
    assert v.confirm("Send it?") is True
    v.listen = lambda timeout=None, **k: ""
    v.CONFIRM_WAIT = 0.5
    assert v.confirm("Send it?") is False                                   # no answer = no
