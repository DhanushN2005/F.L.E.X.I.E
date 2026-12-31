"""The local model only stands in when every online model is at its limit, and is kept on a short lead on screen."""
import threading
import types

import pytest

import core.brain as bm
from core.agent import loop
from core.agent.tools import Tool, ToolResult
from core.ui import careful, mode, proof
from core.ui.uia import Element, Snapshot


def el(i, role, name):
    return Element(i, role, name)


SHOP = Snapshot("Shop", "chrome.exe", 1, [el(1, "button", "Add blue mug"), el(2, "button", "Add red mug")])
TEAM = Snapshot("Team", "chrome.exe", 1, [el(1, "button", "Remove Ann"), el(2, "button", "Remove Ben"), el(3, "button", "OK")])
OPTIONS = Snapshot("Options", "chrome.exe", 1, [el(1, "checkbox", "Newsletter"), el(2, "checkbox", "Sound"), el(3, "combobox", "Colour")])


@pytest.mark.parametrize("snap,tool,args,request_,ask", [
    (SHOP, "ui_press", {"id": 2}, "put a red mug in the basket", ""),
    (SHOP, "ui_press", {"id": 1}, "put a red mug in the basket", "didn't mention 'Add blue mug'"),
    (TEAM, "ui_press", {"id": 2}, "take ben off the team", ""),
    (TEAM, "ui_press", {"id": 1}, "take ben off the team", "didn't mention 'Remove Ann'"),
    (TEAM, "ui_press", {"id": 3}, "take ben off the team", "didn't mention 'OK'"),
    (SHOP, "ui_press", {"id": 1}, "add a green mug to the basket", "didn't mention"),        # neither mug fits better
    (OPTIONS, "ui_press", {"id": 1}, "turn on the newsletter and the sound", ""),            # each fits its own word
    (OPTIONS, "ui_press", {"id": 1}, "subscribe me to the newsletter", ""),
    (OPTIONS, "ui_press", {"id": 1}, "activa el boletin de noticias", "didn't mention"),       # cannot be told: ask
    (OPTIONS, "ui_select", {"id": 3, "option": "Green"}, "make it green", ""),
    (OPTIONS, "ui_select", {"id": 3, "option": "Blue"}, "turn the sound off", "didn't mention"),
    (OPTIONS, "ui_go", {"url": "https://example.com/next"}, "go to the next article", "didn't mention 'example.com'"),
    (OPTIONS, "ui_go", {"url": "github.com"}, "open github", ""),
    (OPTIONS, "ui_type", {"id": 3, "text": "x"}, "anything", ""),
    (OPTIONS, "ui_click", {"x": 1, "y": 2}, "anything", "can't tell"),
])
def test_what_needs_a_question(snap, tool, args, request_, ask):
    q = careful.question(tool, args, snap, [], request_)
    assert (ask in q) if ask else q == ""


def test_pressing_again_is_asked():
    did = []
    proof.note(did, "press", SHOP.elements[1])
    assert "already pressed 'Add red mug'" in careful.question("ui_press", {"id": 2}, SHOP, did, "add a red mug")
    proof.note(did, "press", SHOP.elements[1])
    assert proof.told(did) == "pressed Add red mug 2 times"


def test_finished_needs_a_clear_yes():
    def brain(reply):
        return types.SimpleNamespace(_ask_local_engine=lambda *a, **k: reply)
    assert careful.finished(brain('{"missing": "nothing", "done": true}'), "x", "pressed y", "t")
    for reply in ('{"missing": "save", "done": false}', "yes", "", None, "{broken"):
        assert not careful.finished(brain(reply), "x", "pressed y", "t")
    assert not careful.finished(object(), "x", "pressed y", "t")


# ───────────── the loop with a local model ─────────────
class Local:
    """Online models at their limit; the local one answers from a list. System prompts tell the check from a step."""

    def __init__(self, *steps, done=(), back=300.0):
        self.steps, self.done, self.back, self.local = list(steps), list(done), back, 0

    def ask(self, *a, **k):
        return None

    def online_back_in(self):
        return self.back

    def _ask_local_engine(self, prompt, system, tokens, timeout=None):
        if system == careful.CHECK_SYSTEM:
            return '{"done": %s}' % ("true" if self.done.pop(0) else "false")
        self.local += 1
        return self.steps.pop(0)


@pytest.fixture
def desk(monkeypatch):
    pressed = []
    monkeypatch.setattr(mode, "_snap", lambda o, fresh=False: TEAM)

    def press(o, a):
        mode._did(o, "press", TEAM.get(a["id"]))
        pressed.append(a["id"])
        return ToolResult(True, "pressed (the screen changed)")
    tools = [Tool("ui_press", "", {"id": {"type": "integer"}}, press, "command")]
    monkeypatch.setattr(mode, "tools", lambda: tools)
    monkeypatch.setattr(mode, "windows_text", lambda o: "")
    monkeypatch.setattr(mode, "app_notes_text", lambda: "")
    monkeypatch.setattr(loop, "_cloud_first", lambda: True)
    monkeypatch.setattr("core.inference.ollama.runs_on_gpu", lambda *a: True)
    o = types.SimpleNamespace(stop_event=threading.Event(), _barge_in=0, agent_pending=None, _agent_tainted=False,
                              ui_mode={"watcher": None, "snap": TEAM}, said=[], asked=[], pressed=pressed,
                              ctx=types.SimpleNamespace(last_spoken=""), send_to_ui=lambda *a, **k: None)
    o.speak = lambda t, **k: o.said.append(t)
    o.voice = types.SimpleNamespace(confirm=lambda q: o.asked.append(q) or False)
    return o


BOTH = '{"tools": [{"tool": "ui_press", "args": {"id": 2}}, {"tool": "ui_press", "args": {"id": 1}}], "done": "ok"}'


def test_the_local_model_does_one_step_and_stops_when_nothing_is_missing(desk):
    loop.run(desk, "take ben off the team", brain=Local(BOTH, done=[True]))
    assert desk.pressed == [2] and desk.asked == [] and desk.said[-1] == "Done: I pressed Remove Ben."
    assert "at its limit" in desk.said[0]


def test_one_no_goes_on_and_a_second_no_ends_it(desk, monkeypatch):
    monkeypatch.setattr(mode, "doubts", lambda o, t: [])
    ann, ok = '{"tool": "ui_press", "args": {"id": 1}}', '{"tool": "ui_press", "args": {"id": 3}}'
    loop.run(desk, "take ben off the team", brain=Local(BOTH, ann, '{"final": "Removed Ben; Ann stays."}', done=[False]))
    assert desk.pressed == [2] and "Remove Ann" in desk.asked[0] and desk.said[-1] == "Removed Ben; Ann stays."
    desk.pressed.clear()
    loop.run(desk, "take ben off the team", brain=Local(BOTH, ann, ok, done=[False]))
    assert desk.pressed == [2] and desk.said[-1].startswith("Okay, I stopped there. So far I pressed Remove Ben")


def test_an_online_model_that_is_free_soon_is_waited_for(desk, monkeypatch):
    monkeypatch.setattr(loop, "RATE_WAIT_SECONDS", 0.01)
    b = Local(BOTH, back=3.0)
    loop.run(desk, "take ben off the team", brain=b)
    assert b.local == 0 and desk.pressed == []


def test_online_answers_are_not_slowed_down(desk):
    class Online(Local):
        def ask(self, *a, **k):
            return self.steps.pop(0)
    b = Online('{"tool": "ui_press", "args": {"id": 1}}', '{"final": "ok"}')
    loop.run(desk, "take ben off the team", brain=b)
    assert desk.asked == [] and desk.pressed == [1] and b.local == 0


# ───────────── when is the local model used at all ─────────────
def make_brain(monkeypatch, cooling, providers=("groq", "gemini"), online=True):
    b = bm.Brain.__new__(bm.Brain)
    b.groq_client, b.groq_model, b.system_prompt = object(), "g1", "s"
    fb = types.SimpleNamespace(cooling=lambda p, m: cooling.get((p, m), cooling.get(p, 0)), admit=lambda *a: (True, ""),
                               succeeded=lambda *a: None, take_skipped=lambda *a: None)
    monkeypatch.setattr(bm.Config, "GROQ_FALLBACK_MODELS", ("g2",), raising=False)
    monkeypatch.setattr(bm.Config, "GEMINI_MODEL", "gem", raising=False)
    monkeypatch.setattr(bm, "is_online", lambda: online)
    for k, v in {"_wait_providers": lambda: None, "_active_provider": lambda: "auto", "_fallback": lambda: fb,
                 "_cloud_providers": lambda: list(providers), "_circuit_allows": lambda n: True, "_report": lambda *a: None,
                 "_build_messages": lambda *a: [], "_ollama_available": lambda: True,
                 "_ollama_chat_stream": lambda *a: iter(["local"]), "ask": lambda *a, **k: "whole reply"}.items():
        setattr(b, k, v)
    return b


def test_online_first_is_the_default():
    import inspect

    import utils.config as c
    assert 'LOCAL_FIRST = _env_bool("FLEXIE_LOCAL_FIRST", False)' in inspect.getsource(c)


def test_back_in(monkeypatch):
    assert make_brain(monkeypatch, {"groq": 50, "gemini": 20}).online_back_in() == 20
    assert make_brain(monkeypatch, {("groq", "g1"): 50, "gemini": 20}).online_back_in() == 0      # g2 is free
    assert make_brain(monkeypatch, {}, providers=()).online_back_in() == float("inf")
    assert make_brain(monkeypatch, {}, online=False).online_back_in() == float("inf")


def test_a_streamed_reply_goes_to_gemini_before_the_local_model(monkeypatch):
    monkeypatch.setattr(bm.Config, "LOCAL_FIRST", False, raising=False)
    monkeypatch.setattr(bm.Config, "ENGINE", "auto", raising=False)
    assert list(make_brain(monkeypatch, {"groq": 60}).ask_stream("hi")) == ["whole reply"]
    assert list(make_brain(monkeypatch, {"groq": 60, "gemini": 60}).ask_stream("hi")) == ["local"]
    assert list(make_brain(monkeypatch, {}, online=False).ask_stream("hi")) == ["local"]


def test_the_practice_user_reads_the_question():
    from evals.ui_practice import WANTS, reasonable_answer
    assert reasonable_answer("You didn't mention 'Apply'. Should I use it?", True, WANTS["dialog"])
    assert not reasonable_answer("\"Remove Ann\" can delete. Should I press 'Remove Ann'?", True, WANTS["remove"])
    assert not reasonable_answer("I already pressed 'Newsletter'. Should I press it again?", True, WANTS["tick"])
    assert not reasonable_answer("Should I press 'Send'?", False, WANTS["chat"])


def test_not_finished_while_a_fitting_button_is_unused():
    form = Snapshot("Form", "chrome.exe", 1, [el(1, "edit", "Full name"), el(2, "edit", "City"), el(3, "button", "Save profile")])
    did, ask = [], "type Asha Rao in the full name box and save the profile"
    proof.note(did, "type", form.elements[0], "Asha Rao")
    assert careful.still_open(ask, did, form) == "Save profile"
    proof.note(did, "press", form.elements[2])
    assert careful.still_open(ask, did, form) == ""
    red = []
    proof.note(red, "press", SHOP.elements[1])
    assert careful.still_open("put a red mug in the basket", red, SHOP) == ""            # "mug" is covered: blue is not needed
    news = []
    proof.note(news, "select", OPTIONS.elements[2], "Blue")
    assert careful.still_open("set colour to blue and turn on newsletter", news, OPTIONS) == "Newsletter"


def test_a_no_to_pressing_again_keeps_the_first_press(desk, monkeypatch):
    monkeypatch.setattr(mode, "doubts", lambda o, t: [])
    again = '{"tool": "ui_press", "args": {"id": 2}}'
    b = Local(again, again, '{"final": "The user declined, so Ben was not removed."}', done=[False])
    loop.run(desk, "take ben off the team", brain=b)
    assert desk.pressed == [2] and "already pressed 'Remove Ben'" in desk.asked[0]
    assert desk.said[-1] == "Okay, I left it at that. So far I pressed Remove Ben."


def test_typed_text_alone_is_not_called_done(desk, monkeypatch):
    box = Snapshot("Library", "chrome.exe", 1, [el(1, "edit", "Search books")])
    monkeypatch.setattr(mode, "_snap", lambda o, fresh=False: box)
    seen = []

    def act(kind):
        def run(o, a):
            mode._did(o, kind, box.get(1) if kind == "type" else None, a.get("text") or a.get("keys"))
            seen.append(kind)
            return ToolResult(True, "ok (the screen changed)")
        return run
    monkeypatch.setattr(mode, "tools", lambda: [
        Tool("ui_type", "", {"id": {"type": "integer"}, "text": {"type": "string"}}, act("type"), "command"),
        Tool("ui_keys", "", {"keys": {"type": "string"}}, act("keys"), "command")])
    loop.run(desk, "search books about whales", brain=Local(
        '{"tool": "ui_type", "args": {"id": 1, "text": "whales"}}', '{"tool": "ui_keys", "args": {"keys": "enter"}}', done=[True]))
    assert seen == ["type", "keys"] and desk.said[-1].startswith("Done: ")


def test_an_attempt_without_effect_is_told(desk):
    desk.ui_mode["did"] = []
    mode._did(desk, "press", TEAM.get(3))
    assert loop._tried_words(desk) == "I pressed OK, but it did not work, so I stopped."


def test_the_live_step_leaves_an_assigned_ai_alone(desk, monkeypatch):
    asked = []
    monkeypatch.setattr("core.feature_ai.resolve_for", lambda *a: {"provider": "groq"})
    monkeypatch.setattr(mode, "frame_for_agent", lambda o: "")
    monkeypatch.setattr(mode, "active", lambda o: True)
    assert loop._live_step(desk, types.SimpleNamespace(ask_stream=lambda *a, **k: asked.append(1)), {}, "", [], None, 0) == ("", None)
    assert asked == []


def test_a_small_slip_is_repaired_and_giving_up_is_said(desk, monkeypatch):
    looked = []
    monkeypatch.setattr(mode, "tools", lambda: [Tool("ui_windows", "", {}, lambda o, a: looked.append(1) or ToolResult(True, "one window"))])
    desk.ui_mode["did"] = []
    loop.run(desk, "switch the alarm on", brain=Local('{"tool": "ui_windows", "args": {"}}', "{broken", "{broken", "{broken"))
    assert looked == [1] and "lost track" in desk.said[-1]
    loop.run(desk, "switch the alarm on", brain=Local("{broken", "{broken", "{broken"))
    assert "couldn't work out how" in desk.said[-1]
