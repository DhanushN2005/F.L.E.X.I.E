"""Bugs confirmed from the full audit report: each test fails on the code before the fix."""
import json
import logging
import os
import subprocess
import sys
import threading
import time
import types

import pytest

from core import answer_box
from core.handlers import dispatcher
from core.router import IntentRouter, is_volume_command
from tests.test_handlers import make_orch


@pytest.fixture(scope="module")
def router():
    return IntentRouter()


# ------------------------------------------------------------------ 1. summarize my screen
def test_summarize_screen_gives_vision_the_brain():
    from core.handlers.summarize import handle_summarize
    orch, seen = make_orch(), []
    orch.vision = types.SimpleNamespace(analyze_screen=lambda brain, prompt="": seen.append((brain, prompt)) or "A page.")
    handle_summarize(orch, "summarize the screen")
    assert seen[0][0] is orch.brain and "screen" in seen[0][1]


# ------------------------------------------------------------------ 2. links and files
class _Resp:
    def __init__(self, status=200, location=None, text="plain words"):
        self.status_code, self.text = status, text
        self.headers = {"Location": location} if location else {"Content-Type": "text/plain"}


@pytest.mark.parametrize("target", ["http://127.0.0.1:8080/admin", "http://169.254.169.254/latest", "http://192.168.1.1/",
                                    "file:///C:/Windows/win.ini"])
def test_a_page_cannot_redirect_the_summary_into_the_local_network(monkeypatch, target):
    from engines import text_summarizer as ts
    opened = []

    def get(url, **kw):
        opened.append(url)
        assert kw.get("allow_redirects") is False
        return _Resp(302, target) if len(opened) == 1 else _Resp(text="router password page")
    monkeypatch.setattr(ts.requests, "get", get)
    out = ts.TextSummarizerEngine().summarize_url("https://93.184.216.34/page")
    assert "didn't open" in out and opened == ["https://93.184.216.34/page"]


def test_normal_redirects_and_the_users_own_server_still_work(monkeypatch):
    from core.security.ssrf import model_origin
    from engines import text_summarizer as ts
    pages = {"https://93.184.216.34/a": _Resp(301, "/b"), "https://93.184.216.34/b": _Resp(text="moved page"),
             "http://localhost:3000": _Resp(302, "/home"), "http://localhost:3000/home": _Resp(text="my dev server"),
             "https://93.184.216.34/loop": _Resp(302, "/loop")}
    monkeypatch.setattr(ts.requests, "get", lambda url, **k: pages[url])
    e = ts.TextSummarizerEngine()
    assert e.summarize_url("https://93.184.216.34/a") == "moved page"
    assert e.summarize_url("http://localhost:3000") == "my dev server"
    assert "too many times" in e.summarize_url("https://93.184.216.34/loop")
    with model_origin("summarize that article"):                 # a model made this address up
        assert "didn't open" in e.summarize_url("http://localhost:3000")


def test_secret_files_are_never_summarized(tmp_path):
    from engines.text_summarizer import TextSummarizerEngine
    for name in (".env", "id_rsa"):
        f = tmp_path / name
        f.write_text("API_KEY=topsecret")
        out = TextSummarizerEngine().summarize_file(str(f))
        assert "topsecret" not in out and "don't read" in out
    (tmp_path / "notes.txt").write_text("short note")
    assert TextSummarizerEngine().summarize_file(str(tmp_path / "notes.txt")) == "short note"


# ------------------------------------------------------------------ 3. volume / brightness / window words inside other text
@pytest.mark.parametrize("text,intent", [
    ("rename mute.txt to loud.txt", "file_rename"), ("open volume mixer", "app_op"),
    ("send mail to bob about volume discounts", "mail_send"), ("set volume to 40", "media"), ("volume up", "media"),
    ("mute the pc", "media"), ("what's the volume", "media"), ("set the volume of the music to 30", "media"),
    ("tell me the volume", "media"), ("make it louder", "media"), ("make the volume louder", "media"),
])
def test_volume_words_route_by_meaning(router, text, intent):
    assert router.route(text)[0] == intent


@pytest.mark.parametrize("text", ["what is the volume of a sphere", "what does volume mean in trading",
                                  "note that volume is low", "play volume by drake"])
def test_other_meanings_of_volume_never_touch_the_sound(text):
    assert not is_volume_command(text)


def _record(monkeypatch, *names):
    hits = []
    for n in names:
        monkeypatch.setattr(dispatcher, n, lambda *a, _n=n, **k: hits.append(_n) or True)
    return hits


@pytest.mark.parametrize("intent,text,want", [
    ("conversational", "how do i minimize the cost of my trip", "handle_conversational"),
    ("conversational", "minimize the cost of my trip", "handle_conversational"),
    ("code_gen", "write a function to maximize profit", "handle_code_gen"),
    ("conversational", "tell me what brightness means for a star", "handle_conversational"),
    ("conversational", "what does volume mean in trading", "handle_conversational"),
    ("conversational", "maximize chrome", "handle_snap"), ("conversational", "please minimize the window", "handle_snap"),
    ("conversational", "chrome minimize", "handle_snap"), ("app_op", "snap chrome left", "handle_snap"),
    ("conversational", "put chrome on the left", "handle_snap"), ("media", "set brightness to 50", "handle_brightness"),
    ("media", "make it louder", "handle_volume"), ("youtube", "volume up", "handle_volume"),
])
def test_dispatch_uses_the_meaning_not_a_word_inside(monkeypatch, intent, text, want):
    hits = _record(monkeypatch, "handle_snap", "handle_volume", "handle_brightness", "handle_conversational", "handle_code_gen")
    dispatcher.dispatch_intent(make_orch(), intent, text, False)
    assert hits == [want]


# ------------------------------------------------------------------ 4. macros
@pytest.mark.parametrize("text,ran", [("run macro morning", "morning"), ("start macro called morning", "morning"),
                                      ("start coding mode", "start coding mode"), ("run macro coding mode", "start coding mode")])
def test_run_macro_runs_the_macro(monkeypatch, text, ran):
    from core.features import routines
    monkeypatch.setattr(routines, "all_routines", lambda orch=None: {"morning": (["open chrome"], False),
                                                                     "start coding mode": (["open vscode"], True)})
    got = []
    monkeypatch.setattr(routines, "handle_run", lambda orch, c, **k: got.append(routines._name_from_run(c)) or True)
    assert dispatcher.dispatch_intent(make_orch(), "voice_macro", text, False) is True
    assert got == [ran]


def test_unknown_macro_says_so_and_does_not_change_the_mode():
    orch = make_orch()
    before = orch.current_mode
    dispatcher.dispatch_intent(orch, "voice_macro", "run macro moonwalk", False)
    assert orch.current_mode == before and "don't have a macro called 'moonwalk'" in orch.spoken[-1]


# ------------------------------------------------------------------ 5. pip failure
@pytest.mark.parametrize("code,said", [(1, "Package installation failed: ERROR: No matching distribution"), (0, "Installed vetted")])
def test_failed_pip_install_is_reported(monkeypatch, tmp_path, code, said):
    from engines import developer
    req = tmp_path / "requirements.txt"
    req.write_text("flask>=3\n")
    monkeypatch.setattr(developer.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(
        a, code, b"", b"WARNING: x\nERROR: No matching distribution\n[notice] new pip\n"))
    me = types.SimpleNamespace(flexie=types.SimpleNamespace(voice=types.SimpleNamespace(confirm=lambda q: True)))
    assert developer.DeveloperEngine._install_vetted_requirements(me, str(req)).startswith(said)


# ------------------------------------------------------------------ 6. the model's answer breaks off
@pytest.mark.parametrize("first,said", [("", "couldn't get an answer"), ("The first part is here. And the se", "incomplete")])
def test_a_dropped_answer_is_said_out_loud(first, said):
    orch = make_orch()

    def stream(*a, **k):
        if first:
            yield first
        raise ConnectionError("reset")
    orch.brain.ask_stream = stream
    assert dispatcher.handle_conversational(orch, "explain gravity to me") is True
    assert said in orch.spoken[-1]
    if first:
        assert "The first part is here." in orch.spoken[0]


# ------------------------------------------------------------------ 7. typed answers
def _type(monkeypatch, *texts):
    """What the panel does with typed text: the orchestrator offers it to the open question. Returns what was taken."""
    from core.orchestrator import FlexieOrchestrator
    monkeypatch.setattr(answer_box, "TYPED_WAIT", 5.0)
    taken = []
    me = types.SimpleNamespace(logger=logging.getLogger("t"), _steer=lambda item: False, _is_busy=lambda: False,
                               interrupt=lambda *a, **k: None)

    def go():
        for t in texts:
            end = time.monotonic() + 4
            while not answer_box.waiting() and time.monotonic() < end:
                time.sleep(0.01)
            taken.append((t, FlexieOrchestrator._on_incoming(me, t)))
    th = threading.Thread(target=go, daemon=True)
    th.start()
    return taken, th


def test_shutdown_code_can_be_typed(monkeypatch):
    from core.handlers.system import handle_power
    did = []
    monkeypatch.setattr("engines.system.SystemCtrl.power", did.append)
    taken, th = _type(monkeypatch, "code red")
    handle_power(make_orch(), "shut down the pc")
    th.join(5)
    assert did == ["shutdown"] and taken == [("code red", True)]


@pytest.mark.parametrize("text", ["yes", "open notepad", "cancel", "decode reddit"])
def test_nothing_but_the_code_shuts_down(monkeypatch, text):
    from core.handlers.system import handle_power
    did = []
    monkeypatch.setattr("engines.system.SystemCtrl.power", did.append)
    orch = make_orch()
    taken, th = _type(monkeypatch, text)
    started = time.monotonic()
    handle_power(orch, "restart the pc")
    th.join(5)
    assert did == [] and "Authorization failed" in orch.spoken[-1]
    assert time.monotonic() - started < 4 and taken[0][1] is False          # not swallowed: it still runs as a command


@pytest.mark.parametrize("text,want", [("2", "C:/a/two.txt"), ("the second one", "C:/a/two.txt"), ("three", "C:/a/three.txt"),
                                       ("one.txt", "C:/a/one.txt"), ("cancel", None), ("play some music", None)])
def test_file_choice_can_be_typed(monkeypatch, text, want):
    from core.handlers import files
    taken, th = _type(monkeypatch, text)
    assert files._choose_candidate(make_orch(), ["C:/a/one.txt", "C:/a/two.txt", "C:/a/three.txt"]) == want
    th.join(5)
    assert taken[0][1] is (text != "play some music")


def test_window_choice_can_be_typed(monkeypatch):
    from core.handlers.system import _pick_window
    wins = [{"title": "Inbox - Chrome"}, {"title": "News - Chrome"}]
    for text, want in (("2", ("one", wins[1])), ("all", ("all", None)), ("news", ("one", wins[1])), ("cancel", None)):
        _taken, th = _type(monkeypatch, text)
        assert _pick_window(make_orch(), "chrome", wins) == want, text
        th.join(5)


def test_a_late_spoken_answer_never_reaches_the_next_question():
    release = threading.Event()
    voice = types.SimpleNamespace(listen=lambda timeout=0: release.wait(3) and "code red")
    assert answer_box.listen_or_type(voice) == ""
    box = answer_box.open_box()
    release.set()
    assert answer_box.wait(box, 0.3) == ""
    answer_box.close_box(box)
    assert not answer_box.waiting() and answer_box.is_answer("yes")          # back to yes / no for the next question


def test_project_question_takes_a_description_not_a_command():
    assert answer_box.is_free_text("a todo app with login") and not answer_box.is_free_text("open youtube")


# ------------------------------------------------------------------ 8. names are not cut up
@pytest.mark.parametrize("text,want", [("find application form", "application form"), ("open the theater folder", "theater"),
                                       ("open the folder called happy", "happy"), ("find my notes", "notes"),
                                       ("open thesis", "thesis"), ("run the app folder", "run the app")])
def test_open_target_keeps_the_name(text, want):
    from core.handlers.files import _open_target
    assert _open_target(text) == want


def _browser_orch():
    orch, calls = make_orch(), []
    orch.browser = types.SimpleNamespace(
        fill_field=lambda t, v: calls.append(("fill", t, v)) or "ok", click_element=lambda t: calls.append(("click", t)) or "ok",
        is_risky=lambda t: False, navigate=lambda u: calls.append(("go", u)) or "ok", scroll=lambda d: calls.append(("scroll", d)) or "ok",
        search_in_browser=lambda q: calls.append(("search", q)) or "ok")
    return orch, calls


@pytest.mark.parametrize("text,want", [
    ("fill the email with bob@x.com", ("fill", "the email", "bob@x.com")), ("fill bio with made with love", ("fill", "bio", "made with love")),
    ("type hello into the search box", ("fill", "search box", "hello")), ("click on the clickhouse link", ("click", "clickhouse link")),
    ("scroll down the group page", ("scroll", "down")),
])
def test_browser_words(text, want):
    from core.handlers.browser import handle_browser_control
    orch, calls = _browser_orch()
    handle_browser_control(orch, text)
    assert calls == [want]


def test_missing_form_text_is_asked_for_never_made_up():
    from core.handlers.browser import handle_browser_control
    orch, calls = _browser_orch()
    handle_browser_control(orch, "fill the email")
    assert calls == [] and "What should I type" in orch.spoken[-1]


@pytest.mark.parametrize("intent,text,want", [("browser_navigate", "open example.com", ("go", "example.com")),
                                              ("browser_navigate", "go to example.com", ("go", "example.com")),
                                              ("browser_control", "scroll down", ("scroll", "down"))])
def test_browser_commands_reach_their_handler(intent, text, want):
    """The delegated agent answered 'not supported' or opened the whole sentence as an address."""
    from core.capability_registry import CapabilityRegistry
    orch, calls = _browser_orch()
    orch.capability_registry = CapabilityRegistry()
    dispatcher.dispatch_intent(orch, intent, text, False)
    assert calls == [want]


def test_whatsapp_name_is_kept():
    from core.handlers.system import handle_comm
    orch, calls = _browser_orch()
    handle_comm(orch, "send whatsapp message to tony")
    assert calls[0][1].endswith("phone=tony")


# ------------------------------------------------------------------ 9. on / off words
@pytest.mark.parametrize("intent,text,on", [
    ("meeting_mode", "start weekend meeting mode", True), ("meeting_mode", "stop meeting mode", False),
    ("dictation_mode", "start dictation in the coffee shop", True), ("dictation_mode", "turn off dictation", False)])
def test_mode_is_not_stopped_by_letters_inside_a_word(intent, text, on):
    orch = make_orch()
    dispatcher.dispatch_intent(orch, intent, text, False)
    assert (orch.current_mode == "meeting" if intent == "meeting_mode" else orch.dictation_active) is on


# ------------------------------------------------------------------ 10. python and pasting
def test_scripts_run_with_flexies_own_python(monkeypatch, tmp_path):
    from engines import files
    f = tmp_path / "a.py"
    f.write_text("")
    ran = []
    monkeypatch.setattr(files.subprocess, "Popen", lambda argv, **k: ran.append(argv))
    files.FileManager._launch_path(None, str(f), is_run=True)
    assert ran == [[sys.executable, str(f)]]


@pytest.mark.parametrize("target,pasted", [(("notepad", False), True), (("windowsterminal", False), False),
                                           (("powershell", False), False), (("python", True), False)])
def test_paste_only_into_a_document(monkeypatch, _no_real_keystrokes, target, pasted):
    from core.handlers import context
    clip = {}
    monkeypatch.setitem(sys.modules, "pyperclip", types.SimpleNamespace(copy=lambda t: clip.update(t=t), paste=lambda: clip["t"]))
    monkeypatch.setattr(context, "_paste_target", lambda: target)
    orch = make_orch()
    assert context.paste_text(orch, "rm -rf notes", "Done.", new_lines=1) is pasted
    assert (("hotkey", ("ctrl", "v")) in _no_real_keystrokes) is pasted
    assert pasted or (_no_real_keystrokes == [] and "clipboard" in orch.spoken[-1])


def test_paste_failure_is_reported(monkeypatch):
    import pyautogui

    from core.handlers import context
    monkeypatch.setitem(sys.modules, "pyperclip", types.SimpleNamespace(copy=lambda t: None, paste=lambda: "x"))

    def boom(*a, **k):
        raise RuntimeError("fail-safe")
    monkeypatch.setattr(pyautogui, "hotkey", boom)
    orch = make_orch()
    assert context.paste_text(orch, "x", "Done.") is False and "couldn't paste" in orch.spoken[-1]


# ------------------------------------------------------------------ 11. app names in planned steps
def test_workflow_check_keeps_the_app_name(monkeypatch):
    from core import workflow_executor as wx
    seen = []
    orch = types.SimpleNamespace(logger=logging.getLogger("t"), capability_validator=None,
                                 validator=types.SimpleNamespace(is_app_running=lambda a, w: seen.append(a) or True))
    monkeypatch.setattr(wx.SystemCtrl, "get_active_window_title", lambda: "WhatsApp")
    ex = object.__new__(wx.WorkflowExecutor)
    ex.orch = orch
    ex.verify_step("open whatsapp", {"clipboard": ""}, "app_op")
    assert seen == ["whatsapp"]


# ------------------------------------------------------------------ 12. macros.json
def test_macros_come_from_the_data_folder(monkeypatch, tmp_path):
    from core.controller import FlexieController
    data, other = tmp_path / "data", tmp_path / "elsewhere"
    data.mkdir()
    other.mkdir()
    (data / "macros.json").write_text(json.dumps({"Morning Start": ["open chrome"], "bad": "x"}))
    monkeypatch.setenv("FLEXIE_DATA_DIR", str(data))
    monkeypatch.chdir(other)
    assert FlexieController._load_macros(None) == {"morning start": ["open chrome"]}
    (data / "macros.json").write_text("[1]")
    assert "start coding mode" in FlexieController._load_macros(None)
    assert not os.path.exists("macros.json")


# ------------------------------------------------------------------ 14. one brain
def test_browser_agent_and_research_use_the_running_brain(monkeypatch):
    import core.brain
    from agents.browser_agent import BrowserAgent
    from core.handlers import research
    monkeypatch.setattr(core.brain, "Brain", lambda *a, **k: pytest.fail("a second Brain was created"))
    brain = types.SimpleNamespace(ask=lambda p: "facts")
    adapter = types.SimpleNamespace(get_summary=lambda b: b)
    assert BrowserAgent(adapter).execute_task({"action": "summarize", "brain": brain}) is brain
    assert not hasattr(research, "_fallback_search")          # research has no second way to a model (see test_youtube_and_research)
