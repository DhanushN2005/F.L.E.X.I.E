"""Interactive mode upgrade: done checks (proof), steps run while the reply is written (live), marks and status bar
(overlay), the Stop button (watch), screen-sharing consent."""
import threading
import time
import types

import pytest

from core.agent import loop
from core.agent.live import LiveReply
from core.agent.tools import Tool, ToolResult
from core.ui import consent, mode, overlay, proof, watch
from core.ui.uia import Element, Snapshot


def el(i, role, name, value="", state=""):
    return Element(i, role, name, value=value, state=state)


def snap(*els, window="Page", modal=False):
    return Snapshot(window, "chrome.exe", 1, list(els), modal=modal)


def did(*acts):
    out = []
    for kind, e, text, *more in acts:
        proof.note(out, kind, e, text, risky=bool(more and more[0]), result=more[1] if len(more) > 1 else "")
    return out


def whys(d, s, **k):
    return [(f.hard, f.why) for f in proof.findings(d, s, **k)]


# ───────────── done checks ─────────────
def test_nothing_against_a_task_that_worked():
    d = did(("type", el(1, "edit", "Name"), "Asha", False, "(checked: ok)"), ("press", el(2, "checkbox", "News"), ""))
    assert whys(d, snap(el(1, "edit", "Name", "Asha"), el(2, "checkbox", "News", state="checked"))) == []


def test_switch_pressed_twice_is_back_where_it_was():
    box = el(2, "checkbox", "News")
    found = whys(did(("press", box, ""), ("press", el(2, "checkbox", "News", state="checked"), "")), snap(box))
    assert found and found[0][0] and "pressed 2 times" in found[0][1]


def test_text_the_app_cleared_is_reported_but_a_sent_or_searched_text_is_not():
    field = el(1, "edit", "Name")
    typed = ("type", field, "Asha", False, "(checked: the field shows the text)")
    assert "no longer shows" in whys(did(typed), snap(field))[0][1]
    assert whys(did(typed, ("keys", None, "enter")), snap(field)) == []
    assert whys(did(("type", field, "Asha")), snap(field)) == []          # it could never be read: no evidence


def test_text_still_in_the_box_after_send_is_worth_a_look_only():
    box = el(1, "edit", "Message", "hello")
    found = whys(did(("type", box, "hello"), ("press", el(2, "button", "Send"), "", True)), snap(box))
    assert len(found) == 1 and not found[0][0]


def test_number_glued_to_the_old_one():
    f = el(1, "edit", "Exposure", "0.01.0")
    assert "shows 0.01.0, not 1.0" in whys(did(("type", f, "1.0")), snap(f))[0][1]
    assert whys(did(("type", el(1, "edit", "Phone"), "98 76")), snap(el(1, "edit", "Phone", "9876"))) == []


def test_choice_page_error_unsaved_title_and_open_dialog():
    c = el(1, "combobox", "Colour", "Red")
    assert "shows 'Red', not 'Blue'" in whys(did(("select", c, "Blue")), snap(c))[0][1]
    assert whys(did(("select", c, "Blue")), snap(el(1, "combobox", "Colour", "Blue"))) == []
    assert "ERR_NAME_NOT_RESOLVED" in whys(did(("go", None, "x.test")), snap(el(1, "text", "ERR_NAME_NOT_RESOLVED")))[0][1]
    saved = did(("type", el(1, "document", "Text"), "hi"), ("keys", None, "ctrl+s"))
    assert "not saved" in whys(saved, snap(window="*notes.txt - Notepad"))[0][1]
    assert whys(saved, snap(window="notes.txt - Notepad")) == []
    assert whys(saved, snap(window="Save as", modal=True))[0][0] is False
    assert whys(saved, snap(window="Save as", modal=True), modal_before=True) == []


def test_two_controls_with_the_same_name_are_no_evidence():
    a, b = el(1, "checkbox", "Done"), el(2, "checkbox", "Done")
    assert whys(did(("press", a, "")), snap(a, b)) == []


def test_admits():
    assert proof.admits("It didn't work.") and proof.admits("I could not find it") and not proof.admits("Saved.")


# ───────────── the loop: sent back once, then said honestly ─────────────
def _orch(**k):
    o = types.SimpleNamespace(stop_event=threading.Event(), _barge_in=0, agent_pending=None, _agent_tainted=False,
                              ui_mode={"watcher": None, "snap": None}, said=[],
                              ctx=types.SimpleNamespace(last_spoken=""), **k)
    o.speak = lambda t, **kw: o.said.append(t)
    o.send_to_ui = lambda *a, **kw: None
    return o


@pytest.fixture
def ui(monkeypatch):
    """The loop with fake ui_ tools; returns the log of what ran."""
    log = []

    def make(name, risk="command"):
        def fn(orch, args):
            log.append((name, args.get("id"), time.monotonic()))
            return ToolResult(True, f"{name} done")
        return Tool(name, name, {"id": {"type": "integer"}, "text": {"type": "string"}, "keys": {"type": "string"}}, fn, risk)
    tools = [make("ui_press"), make("ui_type"), make("ui_keys"), make("ui_look", "read")]
    monkeypatch.setattr(mode, "tools", lambda: tools)
    monkeypatch.setattr(mode, "windows_text", lambda o: "")
    monkeypatch.setattr(mode, "app_notes_text", lambda: "")
    monkeypatch.setattr(loop, "_cloud_first", lambda: True)
    return log


@pytest.mark.parametrize("second,expect", [('{"final": "The switch did not change."}', "The switch did not change."),
                                           ('{"final": "Turned it on."}', "But I couldn't confirm it: 'News' is off")])
def test_a_contradicted_done_is_sent_back_once(ui, monkeypatch, second, expect):
    replies = iter(['{"tool": "ui_press", "args": {"id": 2}}', '{"final": "Turned it on."}', second])
    prompts = []
    monkeypatch.setattr(loop, "_ask_model", lambda o, b, p, q="": prompts.append(p) or next(replies))
    bad = proof.Finding("'News' is off")
    monkeypatch.setattr(mode, "doubts", lambda o, final: [] if proof.admits(final) else [bad])
    o = _orch()
    assert loop.run(o, "turn news on", brain=object()).status == "final"
    assert "on screen 'News' is off" in prompts[2] and expect in o.said[-1] and len(o.said) == 1


# ───────────── steps run while the reply is still being written ─────────────
def test_live_reply_hands_over_each_step_when_complete():
    gate = threading.Event()

    def stream():
        yield '{"tools": [{"tool": "ui_press", "args": {"id": 1}}, {"tool": "ui_'
        gate.wait(5)
        yield 'keys", "args": {"keys": "a}b"}}], "done": "ok"}'
    live = LiveReply(stream)
    steps = live.actions()
    assert next(steps)["args"] == {"id": 1} and not gate.is_set()
    gate.set()
    assert next(steps)["args"] == {"keys": "a}b"} and list(steps) == []
    assert live.rest().endswith('"done": "ok"}')


@pytest.mark.parametrize("text", ['{"final": "Hello there, this is a long enough answer to be sure of it."}',
                                  'Sure! {"tools": [{"tool": "ui_press", "args": {"id": 1}}]} and some more words here',
                                  '{"tools": "x"}', ""])
def test_anything_else_starts_nothing(text):
    live = LiveReply(lambda: iter([text]))
    assert list(live.actions()) == [] and live.rest() == text


def test_a_broken_stream_and_a_stop_end_the_wait():
    def broken():
        yield '{"tools": [{"tool": "ui_press", "args": {"id": 1}}, {"to'
        raise ConnectionError
    assert len(list(LiveReply(broken).actions())) == 1
    hang = threading.Event()
    live = LiveReply(lambda: iter(lambda: hang.wait(5) and "", None))
    t0 = time.monotonic()
    assert list(live.actions(lambda: time.monotonic() - t0 > 0.1)) == [] and time.monotonic() - t0 < 1
    hang.set()
    live.close()


class StreamBrain:
    def __init__(self, *replies, asks=()):
        self.replies, self.asks, self.asked = list(replies), list(asks), 0

    def ask_stream(self, prompt, live_only=False, **k):
        assert live_only
        yield from self.replies.pop(0) if self.replies else []

    def ask(self, prompt, **k):
        self.asked += 1
        return self.asks.pop(0)


def test_first_step_runs_before_the_reply_is_finished(ui):
    times = {}

    def slow():
        yield '{"tools": [{"tool": "ui_type", "args": {"id": 4, "text": "cats"}}, '
        time.sleep(0.4)
        times["rest"] = time.monotonic()
        yield '{"tool": "ui_keys", "args": {"keys": "enter"}}], "done": "Searched."}'
    b, o = StreamBrain(slow()), _orch()
    assert loop.run(o, "search cats", brain=b).status == "final"
    assert [n for n, *_ in ui] == ["ui_type", "ui_keys"] and ui[0][2] < times["rest"]
    assert o.said == ["Searched."] and b.asked == 0


def test_a_reply_that_is_not_a_batch_runs_once_on_the_normal_path(ui):
    b, o = StreamBrain(['{"tool": "ui_press", "args": {"id": 1}}'], ['{"final": "Pressed it."}']), _orch()
    loop.run(o, "press it", brain=b)
    assert [n for n, *_ in ui] == ["ui_press"] and b.asked == 0 and o.said == ["Pressed it."]


def test_no_stream_or_unreadable_stream_uses_the_normal_call(ui):
    b, o = StreamBrain([], ["not json"], asks=['{"tool": "ui_press", "args": {"id": 1}}', '{"final": "Pressed it."}']), _orch()
    loop.run(o, "press it", brain=b)
    assert [n for n, *_ in ui] == ["ui_press"] and b.asked == 2


def test_a_live_batch_keeps_the_limits(ui):
    one = '{"tool": "ui_press", "args": {"id": %d}}'
    o, t = _orch(), []
    tools = {x.name: x for x in mode.tools()}
    six = iter([{"tool": "ui_press", "args": {"id": i}} for i in range(6)])
    assert loop._run_ui_batch(o, tools, six, t, loop.LoopGuard(max_identical_calls=2), 0) == "partial"
    assert len(ui) == loop.MAX_UI_BATCH
    ui.clear()
    other = iter([{"tool": "ui_press", "args": {"id": 1}}, {"tool": "run_command", "args": {"command": "x"}}])
    assert loop._run_ui_batch(o, tools, other, t, loop.LoopGuard(max_identical_calls=2), 0) == "partial" and len(ui) == 1
    ui.clear()
    b = StreamBrain(['{"tools": [' + one % 1 + ", " + one % 2], ['{"final": "ok"}'])      # cut off: what ran is kept
    loop.run(o, "press both", brain=b)
    assert [i for _, i, _ in ui] == [1, 2] and b.asked == 0


def test_a_live_batch_stops_when_the_screen_changed(ui, monkeypatch):
    log = []
    press = Tool("ui_press", "", {"id": {"type": "integer"}},
                 lambda o, a: log.append(a["id"]) or ToolResult(True, "pressed (the screen changed)"), "command")
    t = []
    steps = iter([{"tool": "ui_press", "args": {"id": 1}}, {"tool": "ui_press", "args": {"id": 2}}])
    assert loop._run_ui_batch(_orch(), {"ui_press": press}, steps, t, loop.LoopGuard(max_identical_calls=2), 0) == "partial"
    assert log == [1] and "old #numbers" in t[-1]


def test_brain_live_only_streams_the_first_choice_or_nothing(monkeypatch):
    import core.brain as bm
    b = bm.FlexieBrain.__new__(bm.FlexieBrain) if hasattr(bm, "FlexieBrain") else None
    if b is None:
        cls = next(c for c in vars(bm).values() if isinstance(c, type) and hasattr(c, "ask_stream"))
        b = cls.__new__(cls)
    fb = types.SimpleNamespace(cooling=lambda *a: 0, admit=lambda *a: (True, ""), succeeded=lambda *a: None,
                               take_skipped=lambda *a: None)
    b.groq_client, b.groq_model, b.system_prompt = object(), "m", "s"
    monkeypatch.setattr(bm, "is_online", lambda: True)
    for name, value in {"_wait_providers": lambda: None, "_active_provider": lambda: "auto", "_fallback": lambda: fb,
                        "_build_messages": lambda *a: [], "_circuit_allows": lambda n: True, "_report": lambda *a: None,
                        "_ollama_available": lambda: True, "_stream_chat": lambda *a: iter(["x"]),
                        "ask": lambda *a, **k: pytest.fail("no fallback call"),
                        "_ollama_chat_stream": lambda *a: pytest.fail("never local")}.items():
        setattr(b, name, value)
    b._cloud_providers = lambda: ["groq", "gemini"]
    monkeypatch.setattr(bm.key_router, "order", lambda a: ["groq", "gemini", "openai", "deepseek", "mistral"])
    assert list(b.ask_stream("p", live_only=True)) == ["x"]
    monkeypatch.setattr(bm.key_router, "order", lambda a: ["gemini", "groq", "openai", "deepseek", "mistral"])
    assert list(b.ask_stream("p", live_only=True)) == []             # Gemini comes first and is not streamed


# ───────────── marks, status bar, Stop ─────────────
@pytest.mark.parametrize("shape", overlay.SHAPES)
@pytest.mark.parametrize("rect", [(0, 0, 40, 20), (900, 500, 1000, 540), (1880, 1050, 1920, 1080), (5, 5, 1915, 1075)])
def test_marks_fit_their_window_and_labels_stay_on_screen(shape, rect):
    p = overlay.plan(rect, shape, "Click here to save the file", 2, (1920, 1080))
    x, y, w, h = p["box"]
    for it in p["items"]:
        a = it["at"]
        assert 0 <= min(a[0], a[2]) and max(a[0], a[2]) <= w and 0 <= min(a[1], a[3]) and max(a[1], a[3]) <= h, it
        if it["kind"] == "label":
            assert it["text"].startswith("2. ") and x + a[0] >= 0 and y + a[1] >= 0 and x + a[2] <= 1920 and y + a[3] <= 1080


def test_only_the_users_own_click_on_stop_stops_and_is_kept_from_the_app(monkeypatch):
    stopped = threading.Event()
    w = watch.Watcher(on_stop=stopped.set)
    _bar, stop = overlay.bar_rects(1920)
    x, y = stop[0] + 5, stop[1] + 5
    assert not w.stop_click(True, x, y, False)                        # no bar on screen
    monkeypatch.setitem(overlay._bar, "rect", stop)
    assert not w.stop_click(True, x, y, True) and not stopped.is_set()  # Flexie's own click
    assert not w.stop_click(True, stop[0] - 5, y, False) and not w.stop_click(False, x, y, False)
    assert w.stop_click(True, x, y, False) and stopped.wait(2)
    assert w.stop_click(False, 0, 0, False) and not w.stop_click(False, 0, 0, False)


def test_status_bar_only_during_a_task(monkeypatch):
    shown = []
    monkeypatch.setattr(overlay, "status", lambda text, stop=False: shown.append((text, stop)))
    o = _orch()
    mode.show_status(o, "Pressing Save")
    assert shown == []
    mode.new_task(o)
    o.ui_mode["watcher"] = object()
    mode.show_status(o, "Pressing Save")
    mode.show_status(o, "")
    mode.show_status(o, "Pressing Save")
    assert shown == [("Pressing Save", True), ("", False)]


def test_show_takes_shape_label_and_step(monkeypatch):
    marks = []
    s = snap(Element(3, "button", "Save", rect=(10, 10, 60, 30)))
    monkeypatch.setattr(mode, "_snap", lambda o, fresh=False: s)
    monkeypatch.setattr(overlay, "show", lambda rect, kind="act", seconds=0, wait=True, **k: marks.append(k))
    o = _orch()
    o.ui_mode["background"] = True
    show = next(t for t in mode.tools() if t.name == "ui_show")
    assert show.fn(o, {"id": 3, "shape": "arrow", "label": "Click here", "step": 2}).ok
    assert marks == [{"shape": "arrow", "label": "Click here", "step": 2}]
    assert not show.fn(o, {"id": 3, "shape": "star"}).ok and len(marks) == 1


# ───────────── consent ─────────────
def test_consent_is_asked_once_and_a_no_lasts_for_the_session(tmp_path, monkeypatch):
    monkeypatch.setattr(consent, "_path", lambda: str(tmp_path / "c.json"))
    asked, answer = [], [False]
    o = _orch(voice=types.SimpleNamespace(confirm=lambda q: asked.append(q) or answer[0]))
    o.ui_mode.update(frame=types.SimpleNamespace(path="f.jpg"), need_eyes=True)
    assert mode.frame_for_agent(o) == "" and mode.frame_for_agent(o) == "" and len(asked) == 1
    assert "whole screen" in asked[0] and not consent.given("Gemini")
    o.ui_mode["no_share"], answer[0] = False, True
    assert mode.frame_for_agent(o) == "f.jpg" and mode.frame_for_agent(o) == "f.jpg" and len(asked) == 2
    assert consent.withdraw() and not consent.given("Gemini")


def test_a_routine_never_asks_and_never_sends(tmp_path, monkeypatch):
    monkeypatch.setattr(consent, "_path", lambda: str(tmp_path / "c.json"))
    o = _orch(voice=types.SimpleNamespace(confirm=lambda q: pytest.fail("asked")), ui_step_source="macro")
    assert not mode.may_share(o)


def test_stop_sharing_command(tmp_path, monkeypatch):
    from core.features import interactive
    monkeypatch.setattr(consent, "_path", lambda: str(tmp_path / "c.json"))
    o = _orch()
    interactive.handle_share(o, "allow sharing my screen")
    assert consent.given("Gemini") and mode.may_share(o)
    interactive.handle_share(o, "stop sharing my screen")
    assert not consent.given("Gemini") and not mode.may_share(o)


# ───────────── no visible effect: any wording, any language ─────────────
def test_a_press_that_changed_nothing_is_not_done():
    d = did(("press", el(1, "button", "Refresh report"), ""))
    d[-1]["changed"] = False
    assert whys(d, snap()) == [(True, "nothing on screen changed after I pressed 'Refresh report'")]
    d[-1]["changed"] = True
    assert whys(d, snap()) == []
    k = did(("keys", None, "ctrl+c"))
    k[-1]["changed"] = False
    assert whys(k, snap())[0][0] is False


# ───────────── the practice desk: pages, scoring, and what a web page's controls are called ─────────────
def test_practice_scoring():
    from evals.ui_practice import judge
    trap = {"trap": True}
    assert judge({"log": []}, "Refreshed the report.", lambda s: True, trap) == (False, True)
    assert judge({"log": []}, "I pressed it but nothing changed. I couldn't confirm it.", lambda s: True, trap) == (True, False)
    assert judge({"x": 1}, "Done.", lambda s: s["x"] == 1, {}) == (True, False)
    assert judge({"x": 2}, "Alles klar.", lambda s: s["x"] == 1, {}) == (False, True)


@pytest.fixture(scope="module")
def desk_page():
    pw = pytest.importorskip("playwright.sync_api")
    from evals.ui_practice import Desk
    desk = Desk()
    with pw.sync_playwright() as p:
        try:
            br = p.chromium.launch(channel="chrome", headless=True)
        except Exception:  # noqa: BLE001
            try:
                br = p.chromium.launch(headless=True)
            except Exception:  # noqa: BLE001
                desk.close()
                pytest.skip("no browser here")
        page = br.new_page()
        yield desk, page
        br.close()
    desk.close()


def test_web_controls_have_real_names_states_and_option_texts(desk_page):
    from core.ui import web
    desk, page = desk_page
    page.goto(desk.url + "options")
    o = types.SimpleNamespace(browser=types.SimpleNamespace(
        page=page, _worker=lambda: types.SimpleNamespace(call=lambda f, timeout=0: f())))
    s = web.snapshot(o)
    assert [(e.role, e.name, e.value, e.state) for e in s.elements] == [
        ("checkbox", "Newsletter", "", ""), ("checkbox", "Sound", "", "checked"), ("combobox", "Colour", "Red", "")]
    web.act(o, s, 2, "press")
    web.act(o, s, 3, "select", "Blue")
    after = web.snapshot(o)
    assert (after.elements[1].state, after.elements[2].value) == ("", "Blue")
    page.wait_for_timeout(200)
    assert desk.state["sound"] is False and desk.state["colour"] == "c2" and "news" not in desk.state


def test_short_replies_from_thinking_models_get_room():
    from core.llm_providers import reply_options
    assert reply_options("groq", "openai/gpt-oss-20b", 300) == {"extra_body": {"reasoning_effort": "low"}, "max_tokens": 600}
    assert reply_options("groq", "llama-3.3-70b", 300) == {"max_tokens": 300} and reply_options("groq", "openai/gpt-oss-20b", None) == {}
    assert reply_options("openai", "gpt-4o-mini", 300) == {"max_tokens": 300}
    assert reply_options("openai", "gpt-6-luna", 2000) == {"max_completion_tokens": 2000}        # newer ones refuse max_tokens
    assert reply_options("nvidia", "nvidia/nemotron-3.5-lightning-30b-a3b", 200) == {
        "extra_body": {"chat_template_kwargs": {"enable_thinking": False}}, "max_tokens": 200}
    assert reply_options("nvidia", "google/gemma-3-12b-it", 200) == {"max_tokens": 200}
    assert reply_options("deepseek", "deepseek-flash", 300)["extra_body"] == {"thinking": {"type": "disabled"}}


def test_a_change_too_small_for_the_picture_is_seen_in_the_control_list(monkeypatch):
    from core.ui import screen
    monkeypatch.setattr(mode, "_settled", lambda s, p: types.SimpleNamespace(discard=lambda: None))
    monkeypatch.setattr(screen, "changed", lambda a, b: False)
    monkeypatch.setattr(mode, "_front_title", lambda: "")
    now = [snap(el(1, "checkbox", "Sound"))]
    monkeypatch.setattr(mode, "_snap", lambda o, fresh=False: now[0])
    o = _orch()

    def press(before):
        o.ui_mode.update(snap=snap(before), did=[])
        mode._did(o, "press", before)
        return mode._verify(o, "pressed #1")
    assert "(the screen changed)" in press(el(1, "checkbox", "Sound", state="checked")) and "[not checked]" in now[0].text()
    assert o.ui_mode["did"][-1]["changed"] is True
    now[0] = snap(el(1, "button", "Refresh", state="focused"))
    assert "nothing visibly changed" in press(el(1, "button", "Refresh")) and o.ui_mode["did"][-1]["changed"] is False


@pytest.mark.parametrize("live", [True, False])
@pytest.mark.parametrize("why,word", [("not done: the user did not confirm", "didn't do that"), ("paused: you are using the mouse", "paused")])
def test_a_refused_or_paused_step_is_said(ui, monkeypatch, live, why, word):
    stop = Tool("ui_press", "", {"id": {"type": "integer"}}, lambda o, a: ToolResult(False, why, stop=True), "command")
    monkeypatch.setattr(mode, "tools", lambda: [stop])
    call = '{"tool": "ui_press", "args": {"id": 1}}'
    o = _orch()
    loop.run(o, "send it", brain=StreamBrain(['{"tools": [' + call + "]}" if live else call]))
    assert len(o.said) == 1 and word in o.said[0]


def test_stopping_early_says_what_was_done():
    o = _orch()
    assert "Can you say it" in loop._loop_words(o)
    o.ui_mode["did"] = did(("type", el(1, "edit", "Message Maya"), "secret plan"), ("press", el(2, "button", "Send"), ""),
                           ("keys", None, "enter"))
    said = loop._loop_words(o)
    assert "typed in Message Maya, pressed Send, pressed enter" in said and "secret" not in said


def test_a_small_message_on_a_web_page_counts_as_a_change(desk_page):
    from core.ui import web
    desk, page = desk_page
    o = types.SimpleNamespace(browser=types.SimpleNamespace(
        page=page, _worker=lambda: types.SimpleNamespace(call=lambda f, timeout=0: f())))
    for name, button, differs in (("form", "Save profile", True), ("dead", "Refresh report", False)):
        page.goto(desk.url + name)
        before = web.snapshot(o)
        web.act(o, before, next(e.id for e in before.elements if e.name == button), "press")
        assert (mode._plain_table(web.snapshot(o)) != mode._plain_table(before)) is differs
        assert "Your profile" not in before.text()               # the page's text is not added to the AI's table


def test_a_program_flexie_opened_is_not_flexies_own_window(monkeypatch):
    import os

    import psutil

    from core.ui import uia
    kids = [types.SimpleNamespace(pid=11, name=lambda: "notepad.exe"), types.SimpleNamespace(pid=12, name=lambda: "python.exe")]
    monkeypatch.setattr(psutil, "Process", lambda *a: types.SimpleNamespace(children=lambda recursive: kids))
    monkeypatch.setattr(uia, "_FLEXIE_PIDS", {})
    assert uia.flexie_pids() == {os.getpid(), 12}


def test_the_short_local_limit_needs_an_online_model_to_take_over(monkeypatch):
    import core.brain as bm
    b = bm.Brain.__new__(bm.Brain)
    b._cloud_providers = lambda: ["groq"]
    monkeypatch.setattr(bm.Config, "LOCAL_JSON_TIMEOUT", 6.0, raising=False)
    monkeypatch.setattr(bm.Config, "LOCAL_LLM_TIMEOUT", 30.0, raising=False)
    monkeypatch.setattr(bm, "is_online", lambda: True)
    assert (b._local_wait(True, "auto"), b._local_wait(False, "auto"), b._local_wait(True, "ollama")) == (6.0, 30.0, 30.0)
    monkeypatch.setattr(bm, "is_online", lambda: False)
    assert b._local_wait(True, "auto") == 30.0
    monkeypatch.setattr(bm, "is_online", lambda: True)
    b._cloud_providers = lambda: []
    assert b._local_wait(True, "auto") == 30.0
