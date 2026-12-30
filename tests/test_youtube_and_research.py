"""YouTube says "Now playing" only when it plays; research keeps older files and never sells the model's memory as search results."""
import types

import pytest

from core.connectors_notes import websearch
from core.handlers import research
from engines import youtube_controller as yt


class Page:
    def __init__(self, states=("playing",), boom=False):
        self.states, self.keys, self.muted, self.paused, self.closed, self.boom = list(states), [], False, False, False, boom
        self.url = "https://www.youtube.com/watch?v=abcdefghijk"
        self.keyboard = types.SimpleNamespace(press=self.keys.append)

    def evaluate(self, js, arg=None):
        if self.boom:
            raise RuntimeError("page gone")
        if ".muted = m" in js:
            self.muted = arg
            return arg
        if "v.pause()" in js:
            self.paused = arg
            return arg
        if "Ad Accelerated" in js:
            return self.states[0]
        return self.states.pop(0) if len(self.states) > 1 else self.states[0]

    def focus(self, sel): pass
    def close(self): self.closed = True
    def is_closed(self): return self.closed
    def inner_text(self, sel): return " A song "


def player(page, went="Navigated to x"):
    p = object.__new__(yt.YouTubeController)
    p.page, p.last_query, p.last_video_title, p.opened = page, None, None, []
    p._ensure_session = lambda: page is not None
    p.navigate = lambda url: p.opened.append(url) or went
    p._run = lambda fn, timeout=0: fn()
    return p


HTML = ('"ad":{"title":{"runs":[{"text":"Buy now"}]},"url":"/watch?v=ADADADADADA"},"videoRenderer":{"videoId":"abcdefghijk",'
        '"thumb":{},"title":{"runs":[{"text":"Tom \\u0026 \\"Jerry\\" | Full HD"}]}}')


def _results(monkeypatch, html):
    import io
    import urllib.request
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: io.BytesIO(html.encode()))
    monkeypatch.setattr(yt.time, "sleep", lambda s: None)


def test_title_and_video_come_from_the_same_result():
    assert yt.first_result(HTML) == ("abcdefghijk", 'Tom & "Jerry" | Full HD')
    assert yt.first_result("x watch?v=abcdefghijk") == ("abcdefghijk", "") and yt.first_result("nothing") == ("", "")
    assert yt.short_title("a" * 30 + " " + "b" * 30) == "a" * 30


def test_now_playing_is_said_only_when_it_plays(monkeypatch):
    _results(monkeypatch, HTML)
    p = player(Page(["none", "paused", "playing"]))
    assert p.play_video("tom and jerry") == 'Now playing Tom & "Jerry" on YouTube.' and p.opened[0].endswith("v=abcdefghijk")
    p = player(Page(["paused"]))
    assert "has not started playing" in p._playing("X", wait=0)
    assert player(Page(), went="Navigation failed").play_video("x") == "Navigation failed"
    assert player(None).play_video("x") == "Could not start browser."


def test_mute_is_a_state_not_a_toggle():
    page = Page()
    p = player(page)
    assert p.control_player("mute") == "Muted." == p.control_player("mute") and page.muted
    assert p.control_player("unmute") == "Sound is back on." and not page.muted


@pytest.mark.parametrize("action,key", [("next", "Shift+N"), ("fullscreen", "f"), ("theatre", "t"), ("captions", "c"),
                                        ("speed up", "Shift+."), ("slow down", "Shift+,"), ("forward", "l"), ("backward", "j"),
                                        ("volume up", "ArrowUp"), ("volume down", "ArrowDown")])
def test_player_keys(action, key):
    page = Page()
    player(page).control_player(action)
    assert page.keys == [key]


def test_pause_resume_close_and_errors():
    page = Page()
    p = player(page)
    assert p.control_player("stop") == "Paused." and page.paused and p.control_player("play") == "Playing." and not page.paused
    assert p.control_player("dance") == "Unknown control." and p.is_session_active() and "A song" in p.get_video_info()
    assert p.control_player("close") == "Closed the YouTube tab." and not p.is_session_active()
    assert player(Page(boom=True)).control_player("mute").startswith("Control error")


def test_ads_and_replay():
    assert "Button Clicked" in player(Page(["Button Clicked"])).skip_ad()
    assert player(Page(["Monitoring..."])).skip_ad() == "No skippable ad detected."
    assert "haven't searched" in player(Page()).play_again()


# ───────────── research ─────────────
@pytest.fixture
def orch(monkeypatch):
    o = types.SimpleNamespace(said=[], prompts=[], answer="Facts.", send_to_ui=lambda *a: None)
    o.speak = o.said.append
    o.ctx = types.SimpleNamespace(update=lambda **k: None)
    o.brain = types.SimpleNamespace(ask=lambda prompt, **k: o.prompts.append(prompt) or o.answer)
    monkeypatch.setattr("core.search_query.build", lambda orch, q: q)
    monkeypatch.setattr(websearch, "search", lambda q, n=5: [{"title": "T", "url": "https://a.b", "snippet": "Costs 900 rupees"}])
    return o


def test_research_uses_real_pages(orch):
    assert research.handle_research(orch, "research solar power") and "Costs 900 rupees" in orch.prompts[0]
    assert orch.said[-1] == "Facts."


def test_no_pages_means_no_prices_and_a_clear_warning(orch, monkeypatch):
    monkeypatch.setattr(websearch, "search", lambda q, n=5: [])
    research.handle_research(orch, "research cheapest laptop price")
    assert "can't tell you real prices" in orch.said[-1] and orch.prompts == []
    research.handle_research(orch, "research solar power")
    assert any("out of date" in s for s in orch.said) and "(none: answer" in orch.prompts[0]


def test_saving_research_keeps_the_older_file(orch, monkeypatch, tmp_path):
    monkeypatch.setattr(research.PathResolver, "resolve", lambda self, p: str(tmp_path))
    research.handle_research(orch, "research solar power and save to desktop")
    orch.answer = "Newer."
    research.handle_research(orch, "research solar power and save to desktop")
    files = sorted(p.read_text(encoding="utf-8")[-6:] for p in tmp_path.iterdir())
    assert files == ["Facts.", "Newer."]


def test_no_answer_from_the_ai(orch, monkeypatch):
    orch.answer = ""
    research.handle_research(orch, "research solar power")
    assert "what the pages say" in orch.said[-1] and "900 rupees" in orch.said[-1]
    research.handle_research(orch, "research laptop price")
    assert "couldn't find prices" in orch.said[-1]
    monkeypatch.setattr(websearch, "search", lambda q, n=5: [])
    research.handle_research(orch, "research solar power")
    assert "couldn't find enough" in orch.said[-1]


def test_resume_video_does_not_pause_it():
    from core.handlers.media import handle_youtube
    did = []
    o = types.SimpleNamespace(speak=lambda t: None, ctx=types.SimpleNamespace(last_query=""), voice=None,
                              yt=types.SimpleNamespace(is_session_active=lambda: True, control_player=lambda a: did.append(a) or "ok"))
    for said in ("resume video", "pause video"):
        handle_youtube(o, said)
    assert did == ["resume", "pause"]
