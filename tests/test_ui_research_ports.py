"""Techniques ported from Windows-MCP / Windows-Use / agent-desktop / UFO / OpenSky / Opendive (interactive mode)."""
import types

from core.ui import mode, uia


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
