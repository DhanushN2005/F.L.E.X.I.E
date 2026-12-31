"""The AI provider page in a real (hidden) browser: every model is listed, and a typed key survives "load models"."""
import json
import pathlib

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
ROOT = pathlib.Path(__file__).parent.parent
LIVE = ["a/default", "b/second:free", "c/third"]
FAKE_SOCKET = """
window.sent = [];
window.WebSocket = class { constructor() { this.readyState = 1; window.sock = this; setTimeout(() => this.onopen(), 0); }
  send(m) { if (m.startsWith('AUTH:')) setTimeout(() => this.onmessage({data: 'AUTH_OK'}), 0); else window.sent.push(m); } close() {} };
"""


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        b = None
        for how in ({"channel": "chrome"}, {"channel": "msedge"}, {}):
            try:
                b = p.chromium.launch(headless=True, **how)
                break
            except Exception:  # noqa: BLE001
                continue
        if b is None:
            pytest.skip("no browser on this PC")
        yield b
        b.close()


@pytest.fixture
def page(browser):
    snap = {"active": "auto", "active_choices": ["auto"], "ollama": {"url": "", "model": "q"},
            "providers": [{"id": "openrouter", "label": "OpenRouter", "has_key": False, "hint": "", "more_keys": [], "model": "a/default",
                           "models": ["a/default"], "help": "", "placeholder": "", "free_tier": True}],
            "feature_ai": {"routes": {}, "catalog": [{"id": "general_chat", "label": "Chat", "kind": "group"}]}}
    html = (ROOT / "interface" / "ai_providers.html").read_text(encoding="utf-8").replace("{{AUTH_TOKEN}}", "t")
    pg = browser.new_page()
    pg.add_init_script(FAKE_SOCKET)
    pg.route("**/*", lambda r: r.fulfill(body=html, content_type="text/html"))
    pg.goto("http://flexie.test/")
    pg.wait_for_function("window.sent.includes('GET_SETTINGS')")
    pg.push = lambda tag, val: pg.evaluate("m => window.sock.onmessage({data: m})", f"{tag}:{json.dumps(val)}")
    pg.push("SETTINGS", snap)
    yield pg
    pg.close()


def test_all_models_are_listed_and_the_typed_key_is_kept_until_it_is_saved(page):
    card = page.locator("#provGrid article").first
    card.locator("input[type=password]").fill("sk-or-typed")
    card.get_by_text("Check & Load Models").click()
    assert json.loads(page.evaluate("window.sent.at(-1)").split(":", 1)[1])["api_key"] == "sk-or-typed"
    page.push("AI_MODELS_LIST", {"ok": True, "provider": "openrouter", "models": LIVE, "ms": 5, "error": ""})
    options = card.locator("select option").all_text_contents()
    assert options[0] == "Choose from 3 models…" and options[1:] == LIVE            # not only the default one
    assert page.locator("#fPick option").count() == 4
    assert card.locator("input[type=password]").input_value() == "sk-or-typed" and "not saved yet" in card.inner_text()
    card.locator("select").select_option("b/second:free")
    card.get_by_text("Save Key & Model").click()
    assert json.loads(page.evaluate("window.sent.at(-1)").split(":", 1)[1]) == {
        "keys": {"openrouter": "sk-or-typed"}, "models": {"openrouter": "b/second:free"}}
    page.push("SETTINGS_SAVED", {"changed": 2, "problems": []})
    page.push("SETTINGS", {
        "active": "auto", "active_choices": ["auto"], "ollama": {}, "feature_ai": {"routes": {}, "catalog": []},
        "providers": [{"id": "openrouter", "label": "OpenRouter", "has_key": True, "hint": "sk-...", "model": "b/second:free", "models": LIVE}]})
    card = page.locator("#provGrid article").first
    assert card.locator("input[type=password]").input_value() == "" and card.locator("select").input_value() == "b/second:free"


def test_a_failed_check_keeps_the_key_and_says_why(page):
    card = page.locator("#provGrid article").first
    card.locator("input[type=password]").fill("sk-or-wrong")
    card.get_by_text("Check & Load Models").click()
    page.push("AI_MODELS_LIST", {"ok": False, "provider": "openrouter", "models": [], "ms": 5, "error": "401 invalid key"})
    assert "401 invalid key" in card.inner_text() and card.locator("input[type=password]").input_value() == "sk-or-wrong"


def test_only_chat_models_known_ones_first_then_free_ones():
    from core.llm_providers import _chat_models
    assert _chat_models(["z/x", "whisper-large-v3", "llama-guard-3", "m/f:free", "good", "text-embedding-3"], ["gone", "good"]) == ["good", "m/f:free", "z/x"]
    assert _chat_models([], ["preset"]) == ["preset"]
