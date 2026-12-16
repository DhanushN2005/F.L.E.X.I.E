"""core/ui/web.py against a real (headless) Chromium page: collecting, re-checking and acting on page controls."""
import types

import pytest

import utils.config  # noqa: F401,E402  (points Playwright at the browsers on E:)

pw = pytest.importorskip("playwright.sync_api")

PAGE = """<html><head><title>Flexie test page</title></head><body>
<button id=compose onclick="document.title='composed'">Compose</button>
<label for=q>Search mail</label><input id=q>
<input type=password aria-label="Password">
<select aria-label="Priority"><option>Low</option><option>High</option></select>
<div role=checkbox aria-checked=false aria-label="Remember me" tabindex=0 style="width:20px;height:20px"
     onclick="this.setAttribute('aria-checked','true')"></div>
<a href="#x">Help</a>
<button style="display:none">Hidden</button>
</body></html>"""


class _Worker:
    def call(self, fn, *a, timeout=None, **k):
        return fn(*a, **k)


@pytest.fixture(scope="module")
def orch():
    try:
        p = pw.sync_playwright().start()
        try:
            browser = p.chromium.launch(headless=True)
        except Exception:  # noqa: BLE001 - bundled Chromium missing: the installed Google Chrome works too
            browser = p.chromium.launch(headless=True, channel="chrome")
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"no headless Chromium or Chrome: {str(e)[:120]}")
    page = browser.new_page()
    page.set_content(PAGE)
    engine = types.SimpleNamespace(page=page, _worker=lambda: _Worker())
    yield types.SimpleNamespace(browser=engine)
    browser.close()
    p.stop()


def test_collects_visible_controls_with_names(orch):
    from core.ui import web
    snap = web.snapshot(orch)
    names = {e.name: e.role for e in snap.elements}
    assert names.get("Compose") == "button" and names.get("Search mail") == "edit"
    assert names.get("Priority") == "combobox" and names.get("Remember me") == "checkbox" and "Help" in names
    assert "Hidden" not in names
    pw_el = next(e for e in snap.elements if e.name == "Password")
    assert pw_el.password and pw_el.value == ""


def test_acts_on_the_page(orch):
    from core.ui import web
    snap = web.snapshot(orch)
    by = {e.name: e.id for e in snap.elements}
    web.act(orch, snap, by["Search mail"], "type", "invoice")
    web.act(orch, snap, by["Priority"], "select", "High")
    web.act(orch, snap, by["Remember me"], "press")
    web.act(orch, snap, by["Compose"], "press")
    page = orch.browser.page
    assert page.input_value("#q") == "invoice" and page.title() == "composed"
    assert page.get_attribute("[role=checkbox]", "aria-checked") == "true"


def test_password_is_refused_and_changed_control_is_stale(orch):
    from core.ui import uia, web
    snap = web.snapshot(orch)
    by = {e.name: e.id for e in snap.elements}
    with pytest.raises(ValueError):
        web.act(orch, snap, by["Password"], "type", "x")
    orch.browser.page.evaluate("document.getElementById('compose').innerText = 'Send'")
    with pytest.raises(uia.Stale):
        web.act(orch, snap, by["Compose"], "press")
