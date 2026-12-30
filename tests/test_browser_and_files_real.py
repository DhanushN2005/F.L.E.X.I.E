"""The browser engine on a real (headless) page, and the file engine's open / create rules on a temporary PC."""
import types

import pytest

from engines import files as files_mod
from utils.config import Config

PAGE = """<title>Shop</title><body><h1>Shop</h1>
<button id=go onclick="document.body.append('Bought ')">Buy now</button><button>Dead "x"</button>
<input placeholder="Your name"><label>City <input id=city></label>
<select id=size><option>Small</option><option>Large</option></select>
<a href="https://a.example/">Link A</a><table></table></body>"""


@pytest.fixture(scope="module")
def eng():
    api = pytest.importorskip("playwright.sync_api")
    from engines.browser import BrowserEngine
    e = BrowserEngine(None)

    def begin():
        e.playwright = api.sync_playwright().start()
        try:
            e.browser = e.playwright.chromium.launch(headless=True)
        except Exception as err:  # noqa: BLE001
            e.playwright.stop()
            return str(err)
        e.context = e.browser.new_context()
        e.page = e.context.new_page()
        return ""
    why = e._worker().call(begin)
    if why:
        pytest.skip("no Chromium for Playwright: " + why[:80])
    e._visual_click_fallback = e._visual_fill_fallback = lambda *a: False              # never touch the real mouse
    yield e
    b = e.browser
    e._worker().call(b.close)
    e.cleanup()


@pytest.fixture
def page(eng):
    eng._worker().call(eng.page.set_content, PAGE)
    return eng


def _js(e, script):
    return e._worker().call(e.page.evaluate, script)


def test_click_is_proven_by_a_change(page):
    assert page.click_element("Buy now").startswith("Successfully") and "Bought" in page.extract_page_data()
    assert not str(page.click_element('Dead "x"')).startswith("Successfully")          # nothing happened, so no "done"


def test_a_name_with_quotes_is_text_not_script(page):
    page.highlight_element('"); document.title = "hacked"; ("')
    assert _js(page, "document.title") == "Shop"
    assert page.highlight_element('Dead "x"') and "red" in _js(page, "document.querySelectorAll('button')[1].style.outline")


def test_fill_by_placeholder_label_and_selector(page):
    assert page.fill_field("Your name", "Asha").startswith("Successfully") and page.fill_field("City", "Pune").startswith("Successfully")
    assert _js(page, "[document.querySelector('input').value, city.value]") == ["Asha", "Pune"]
    assert "couldn't fill" in page.fill_field("#nothing", "x")


def test_dropdown_pick_and_an_honest_miss(page):
    assert page.select_dropdown("#size", "Large").startswith("Successfully") and _js(page, "size.value") == "Large"
    assert page.select_dropdown("#nothing", "Huge").startswith("I couldn't select")


def test_reading_a_page_and_tabs(page):
    assert "Buy now" in page.extract_interactive_elements() and page.extract_page_data("links") == "https://a.example/"
    assert "1 tables" in page.extract_page_data("tables") and "Unknown" in page.extract_page_data("x")
    assert "1: Shop" in page.list_tabs() and "Switched to tab 1" in page.switch_tab(1) and "Invalid" in page.switch_tab(9)
    assert page.scroll() == "Scrolled down."


def test_research_without_a_readable_source_makes_no_report(monkeypatch, tmp_path):
    from engines.browser import BrowserEngine
    monkeypatch.setattr("utils.paths.data_file", lambda n: str(tmp_path / n))
    good = [False]

    def tab():
        def goto(*a, **k):
            if not good[0]:
                raise RuntimeError("refused")
        return types.SimpleNamespace(goto=goto, evaluate=lambda js: "facts", close=lambda: None, is_closed=lambda: False)
    e = BrowserEngine(None)
    e._ensure_session = lambda: True
    e.page = types.SimpleNamespace(goto=lambda *a, **k: None, eval_on_selector_all=lambda *a: ["https://a.example"])
    e.context = types.SimpleNamespace(new_page=tab)
    brain = types.SimpleNamespace(ask=lambda p: "report")
    assert "no report" in e.multi_tab_research("x", brain) and not (tmp_path / "research").exists()
    good[0] = True
    e.multi_tab_research("x", brain)
    e.multi_tab_research("x", brain)
    assert len(list((tmp_path / "research").iterdir())) == 2


# ───────────── files ─────────────
@pytest.fixture
def pc(monkeypatch, tmp_path):
    dirs = {n: tmp_path / n for n in ("desktop", "downloads", "music")}
    for d in dirs.values():
        d.mkdir()
    monkeypatch.setattr(Config, "FOLDER_SHORTCUTS", {n: str(p) for n, p in dirs.items()})
    monkeypatch.setattr(Config, "APPS", {"notepad": str(tmp_path / "notepad.exe")})
    monkeypatch.setattr(files_mod, "find_executable", lambda app, path: path)
    (tmp_path / "notepad.exe").write_text("")
    opened = []
    monkeypatch.setattr(files_mod.os, "startfile", opened.append, raising=False)
    fm = files_mod.FileManager()
    monkeypatch.setattr(fm, "_find_item_path", lambda q: None)
    return types.SimpleNamespace(fm=fm, dirs=dirs, opened=opened)


def test_an_app_name_opens_the_app_not_a_folder_that_contains_it(pc):
    (pc.dirs["desktop"] / "notepad_clone").mkdir()
    (pc.dirs["desktop"] / "a").mkdir()
    assert pc.fm.open_item("open notepad") == "Opening notepad." and pc.opened[-1].endswith("notepad.exe")
    assert "notepad_clone" in pc.fm.open_item("open notepad clone") and pc.opened[-1].endswith("notepad_clone")
    assert pc.fm.open_item("open downloads") == "Opening downloads."
    assert "couldn't find" in pc.fm.open_item("open the xyz") and "didn't catch" in pc.fm.open_item("open the app")


@pytest.mark.parametrize("said,where", [("create a folder called music on desktop", "desktop/music"),
                                        ("create a folder called music", "desktop/music"),
                                        ("create folder called trip in my downloads", "downloads/trip"),
                                        ("make a downloads folder called trip", "downloads/trip"),
                                        ("create a folder in music called rock", "music/rock")])
def test_the_folder_name_is_not_mistaken_for_the_place(pc, said, where):
    pc.fm.create_folder(said)
    base, name = where.split("/")
    assert (pc.dirs[base] / name).is_dir()
