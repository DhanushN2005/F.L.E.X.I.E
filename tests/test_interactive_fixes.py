"""Interactive mode: routines and skills on screen, browser-only keys, find, instant editing keys; start-up with a
stuck WMI service."""
import subprocess
import sys
import time
import types

import pytest

import core.agent as agent
from core.features import routines as rt
from core.ui import mode, uia


class Orch:
    def __init__(self, answer=False):
        self.ui_mode = {"snap": None}
        self.said, self.asked = [], []
        self.voice = types.SimpleNamespace(confirm=lambda q: (self.asked.append(q), answer)[1])
        self._agent_tainted = False
        self.agent_pending = None

    def speak(self, t, **k):
        self.said.append(t)

    def send_to_ui(self, *a, **k):
        pass


@pytest.fixture
def front(monkeypatch):
    """Sets the program in front; no real keys, screen or windows."""
    state = {"prog": "chrome"}
    monkeypatch.setattr(mode, "_target_program", lambda: state["prog"])
    monkeypatch.setattr(mode, "_browser_in_front", lambda: state["prog"] in mode._BROWSERS)
    monkeypatch.setattr(mode, "_front_program", lambda: (1, state["prog"]))
    monkeypatch.setattr(mode, "_verify", lambda orch, text: text)
    monkeypatch.setattr(uia, "own_window_in_front", lambda: False)
    return state


@pytest.fixture
def keys(monkeypatch):
    sent = []
    import pyautogui
    monkeypatch.setattr(pyautogui, "hotkey", lambda *k: sent.append("+".join(k)))
    return sent


# ───────────── browser-only keys and find
@pytest.mark.parametrize("text, combo", [("refresh", "f5"), ("go back", "alt+left"), ("next page", "alt+right"),
                                         ("new tab", "ctrl+t"), ("reopen the last closed tab", "ctrl+shift+t")])
def test_browser_keys_only_in_a_browser(front, keys, text, combo):
    o = Orch()
    assert mode.instant(o, text) and keys == [combo]
    front["prog"] = "code"
    assert mode.instant(o, text) is None and keys == [combo]        # F5 in VS Code would start debugging
    assert mode.on_screen(o, text, "undo", 1.0)                     # still screen work (the agent), never Flexie's undo


@pytest.mark.parametrize("text", ["find my resume", "find file resume.pdf", "find a restaurant near me",
                                  "find the best phone under 25k"])
def test_find_a_thing_is_not_the_find_bar(front, keys, text):
    assert not mode.is_instant(Orch(), text) and mode.instant(Orch(), text) is None and keys == []


def test_find_file_goes_to_flexies_file_search(front):
    assert not mode.on_screen(Orch(), "find file resume.pdf", "file_op", 0.95)


def test_find_on_this_page(front, keys, _no_real_keystrokes):
    assert mode.instant(Orch(), "find invoice") and keys == ["ctrl+f"] and "invoice" in _no_real_keystrokes
    front["prog"] = "winword"
    assert mode.instant(Orch(), "find invoice") is None
    assert mode.instant(Orch(), "find invoice on this page") and keys == ["ctrl+f"] * 2
    front["prog"] = "outlook"                                       # ctrl+F forwards the mail there
    assert mode.instant(Orch(), "find invoice on this page") is None and keys == ["ctrl+f"] * 2


def test_the_browser_behind_flexies_panel_counts(monkeypatch):
    monkeypatch.setattr(uia, "own_window_in_front", lambda: True)
    monkeypatch.setattr(uia, "list_windows", lambda n=30: [uia.Window(5, "Inbox", "chrome.exe")])
    assert mode._target_program() == "chrome"


# ───────────── instant editing, window and pointer commands
@pytest.mark.parametrize("text, combo", [("copy", "ctrl+c"), ("copy that", "ctrl+c"), ("paste", "ctrl+v"), ("cut", "ctrl+x"),
                                         ("save", "ctrl+s"), ("save the file", "ctrl+s"), ("undo", "ctrl+z"),
                                         ("redo", "ctrl+y"), ("select all", "ctrl+a"), ("snap left", "win+left"),
                                         ("show desktop", "win+d")])
def test_editing_and_window_keys(front, keys, text, combo):
    front["prog"] = "winword"
    o = Orch()
    assert mode.on_screen(o, text, "undo", 1.0) and mode.instant(o, text) and keys == [combo]


def test_undo_that_stays_flexies_own():
    assert not mode.on_screen(Orch(), "undo that", "undo", 1.0)


@pytest.mark.parametrize("text", ["copy", "undo", "save"])
def test_no_editing_keys_in_a_terminal(front, keys, text):
    front["prog"] = "windowsterminal"                               # ctrl+c would stop the running program
    assert mode.instant(Orch(), text) is None and keys == []


def test_the_model_cannot_press_windows_keys(front, keys):
    assert not mode._keys(Orch(), {"keys": "win+r"}).ok and not mode._keys(Orch(), {"keys": "win+d"}).ok
    assert not mode._keys(Orch(), {"keys": "win+r"}, window_key=True).ok and keys == []


def test_window_commands(front, monkeypatch):
    did = []
    monkeypatch.setattr(uia, "window_action", lambda hwnd, a: did.append(a) or a)
    for text in ("minimize the window", "maximise window", "minimize"):
        assert mode.instant(Orch(), text)
    assert did == ["minimize", "maximize", "minimize"]


def test_too_far_scrolls_half_back(front, monkeypatch):
    did = []
    monkeypatch.setattr(mode, "_scroll", lambda o, a: did.append((a["direction"], a["amount"])) or mode.ToolResult(True, "s"))
    o = Orch()
    assert mode.instant(o, "too far") is None
    o.ui_mode["last_scroll"] = ("down", 6, time.monotonic())
    assert mode.instant(o, "too far") and did == [("up", 3)]


@pytest.fixture
def pointer(front, monkeypatch):
    import pyautogui
    state = {"under": ("button", "Next"), "clicks": [], "prog": "chrome"}
    monkeypatch.setattr(pyautogui, "position", lambda: (10, 20))
    monkeypatch.setattr(pyautogui, "click", lambda *a, **k: state["clicks"].append(k.get("button")))
    monkeypatch.setattr(pyautogui, "doubleClick", lambda *a, **k: state["clicks"].append("double"))
    monkeypatch.setattr(uia, "element_at", lambda x, y: state["under"])
    monkeypatch.setattr(mode, "_program_at", lambda x, y: state["prog"])
    monkeypatch.setattr(mode, "_snap", lambda o, fresh=False: types.SimpleNamespace(dialog_text=lambda: ""))
    return state


def test_pointer_clicks(pointer):
    for text in ("click", "double click", "right click"):
        assert mode.instant(Orch(), text)
    assert pointer["clicks"] == ["left", "double", "right"]


def test_pointer_click_on_a_risky_or_unknown_spot_asks(pointer):
    for under in (("button", "Delete"), None):
        pointer["under"] = under
        o = Orch(answer=False)
        with pytest.raises(mode.Declined):
            mode.instant(o, "click")
        assert len(o.asked) == 1
    pointer["prog"] = "keepass"
    pointer["under"] = ("button", "Copy")
    assert mode.instant(Orch(), "click") is None and pointer["clicks"] == []


@pytest.mark.parametrize("flag", ["guide", "dry_run"])
def test_nothing_is_pressed_in_guide_and_dry_run(front, keys, flag):
    o = Orch()
    o.ui_mode[flag] = True
    mode.instant(o, "save")
    assert keys == []


def test_no_to_close_tab_ends_the_request(front, keys, monkeypatch):
    monkeypatch.setattr(agent, "run", lambda *a, **k: pytest.fail("the AI must not try it again"))
    o = Orch(answer=False)
    assert agent.maybe_handle(o, "close tab", "close tab", "browser_tabs", 1.0)
    assert len(o.asked) == 1 and keys == [] and "didn't" in o.said[-1]


# ───────────── routines and skills on screen
def _step(o, cmd, source="macro", intent="conversational", **k):
    return agent.maybe_handle(o, cmd, cmd, intent, 0.0, source=source, **k)


def test_a_routine_step_works_on_screen(front, monkeypatch):
    ran = []
    monkeypatch.setattr(mode, "direct_press", lambda o, c: ran.append(c) or "pressed")
    o = Orch()
    assert _step(o, "click save") and ran == ["click save"] and o.ui_step_status == ""
    assert _step(o, "click save", source="skill", is_subcommand=True, depth=1) and len(ran) == 2
    assert o.ui_step_source == "user"


def test_scheduled_steps_and_mode_off_stay_off_the_screen(front, monkeypatch):
    monkeypatch.setattr(mode, "direct_press", lambda o, c: pytest.fail("must not touch the screen"))
    monkeypatch.setattr(agent, "should_use_agent", lambda *a, **k: (False, "test"))
    assert not _step(Orch(), "click save", source="schedule")
    o = Orch()
    o.ui_mode = None
    assert not _step(o, "click save")


def test_a_routine_never_asks_and_never_does_the_risky_thing(front, keys):
    o = Orch(answer=True)                                           # even if a "yes" were heard
    assert _step(o, "close tab") and o.ui_step_status == "blocked"
    assert o.asked == [] and keys == []


def test_a_skill_step_asks(front, keys):
    o = Orch(answer=True)
    assert _step(o, "close tab", source="skill", is_subcommand=True, depth=1)
    assert len(o.asked) == 1 and keys == ["ctrl+w"] and o.ui_step_status == ""


@pytest.mark.parametrize("status, want", [("final", ""), ("max_steps", "failed"), ("ask", "failed"),
                                          ("waiting_for_user", "failed")])
def test_a_step_the_ai_did_not_finish_is_a_failure(front, monkeypatch, status, want):
    monkeypatch.setattr(mode, "direct_press", lambda o, c: None)

    def run(o, c):
        o.agent_pending = {"q": 1} if status == "ask" else None
        return agent.AgentResult(True, status)
    monkeypatch.setattr(agent, "run", run)
    o = Orch()
    assert _step(o, "click the blue thing") and o.ui_step_status == want and o.agent_pending is None


def test_run_command_in_a_routine_is_refused_not_asked(monkeypatch):
    from core.agent import tools
    seen = {}

    def execute(cmd, **k):
        seen.update(k)
        return "blocked"
    o = Orch()
    o.ui_step_source = "macro"
    o._resolve_route = lambda c: ("app_op", 1.0, True)
    o.controller = types.SimpleNamespace(execute=execute)
    fn = next(f for n, f in vars(tools).items() if callable(f) and n in ("_run_command", "run_command"))
    r = fn(o, {"command": "close notepad"})
    assert not r.ok and r.stop and seen["source"] == "macro" and o.ui_step_refused


class Queue:
    def __init__(self, outcomes):
        self.outcomes, self.ran = outcomes, []

    def put(self, item):
        step, done, holder = item
        self.ran.append((str(step), step.source))
        ok = str(step) not in self.outcomes
        holder.append(types.SimpleNamespace(success=ok, message=self.outcomes.get(str(step), "")))
        done.set()


def test_a_failed_step_ends_the_routine_in_interactive_mode():
    steps = ["click general", "type hello", "click share"]
    o = Orch()
    o.cmd_queue = Queue({"click general": "failed"})
    msg = rt.run_steps(o, "standup", steps)
    assert [s for s, _ in o.cmd_queue.ran] == ["click general"] and "0 of 3" in msg and "stopped there" in msg
    o.ui_mode, o.cmd_queue = None, Queue({"click general": "failed"})
    rt.run_steps(o, "standup", steps)
    assert len(o.cmd_queue.ran) == 3                                # normal mode: the others still run, as before


def test_a_scheduled_routine_tags_its_steps(monkeypatch):
    monkeypatch.setattr(rt, "all_routines", lambda orch=None: {"standup": (["open slack"], False)})
    o = Orch()
    o.cmd_queue = Queue({})
    o.controller = types.SimpleNamespace(_cmd_source="schedule")
    rt.handle_run(o, "run routine standup", background=False)
    assert o.cmd_queue.ran == [("open slack", "schedule")]


# ───────────── start-up and stuck Windows services
def test_the_router_does_not_import_the_brightness_library():
    code = "import sys;sys.path.insert(0,'.');import core.router;print('screen_brightness_control' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert out.stdout.strip().splitlines()[-1] == "False", out.stderr[-500:]


def test_a_stuck_brightness_call_gives_up(monkeypatch):
    from engines import system
    monkeypatch.setattr(system, "BRIGHTNESS_TIMEOUT", 0.1)
    monkeypatch.setattr(system, "sbc", types.SimpleNamespace(get_brightness=lambda: time.sleep(3)))
    t0 = time.monotonic()
    assert system.SystemCtrl.get_brightness() is None and time.monotonic() - t0 < 2


def test_a_stuck_taskkill_still_kills_the_whole_tree(monkeypatch):
    import psutil

    from core.jobs import process
    code = ("import subprocess,sys,time;p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);"
            "print(p.pid,flush=True);time.sleep(60)")
    proc = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    child = int(proc.stdout.readline())

    def hang(cmd, **k):
        raise subprocess.TimeoutExpired(cmd, k["timeout"])
    monkeypatch.setattr(process.subprocess, "run", hang)
    assert process.kill_process_tree(proc.pid)
    proc.wait(timeout=5)
    try:
        psutil.wait_procs([psutil.Process(child)], timeout=5)
    except psutil.NoSuchProcess:
        pass                                                 # already gone, which is the point
    assert not psutil.pid_exists(child)
