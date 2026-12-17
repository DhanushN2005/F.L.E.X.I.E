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
    monkeypatch.setattr(screen, "grab", lambda **k: types.SimpleNamespace(discard=lambda: None))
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
