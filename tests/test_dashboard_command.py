"""Opening the dashboard, or one page of it, by command."""
import pathlib
import types

import pytest

from core.handlers import system
from core.router import IntentRouter


@pytest.mark.parametrize("text", ["web ui", "the web dashboard", "Web UI.", "open web ui", "open settings in web ui",
                                  "open ai providers in the web ui", "show my usage on the dashboard", "open web ui settings ai providers"])
def test_these_open_the_dashboard(text):
    assert IntentRouter().route(text)[0] == "open_web_ui"


@pytest.mark.parametrize("text", ["what is a web ui", "open settings", "i want a web dashboard about me", "build a web ui for my shop",
                                  "show sales in my dashboard report", "open memory card in file explorer"])
def test_these_do_not(text):
    assert IntentRouter().route(text)[0] != "open_web_ui"


@pytest.mark.parametrize("text,page", [
    ("open web ui", ""), ("web ui", ""), ("open settings in web ui", "settings"),
    ("open web ui settings ai providers", "settings/providers"), ("open web ui api keys", "settings/providers"),
    ("open web ui usage", "usage"), ("open web ui 3d models", "models3d"), ("open web ui settings appearance", "settings/appearance")])
def test_the_right_page_opens(text, page, monkeypatch):
    opened, said = [], []
    monkeypatch.setattr(system, "ensure_web_bridge", lambda o: True)
    monkeypatch.setattr(system.webbrowser, "open", opened.append)
    system.handle_open_web_ui(types.SimpleNamespace(speak=said.append), text)
    assert opened == [system.WEB_UI_URL + (f"/#{page}" if page else "")]
    assert "pened" in said[0]


def test_every_page_address_exists_in_the_dashboard():
    html = (pathlib.Path(__file__).parent.parent / "interface" / "web_ui_v2.html").read_text(encoding="utf-8")
    for page in system.DASHBOARD_PAGES:
        view, _, section = page.partition("/")
        assert f'class="nav" data-v="{view}"' in html, page
        assert not section or f'data-s="{section}"' in html, page
