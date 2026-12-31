"""Shared test isolation.

Build jobs create a workspace folder (and run ``git init`` in it) under
``Config.CODE_OUTPUT_DIR``, which defaults to the user's Downloads folder. Without this
fixture every test run left new ``full-stack-web-app-<id>`` folders there.
"""
import os

import pytest

# The developer's real API keys never reach a test. This has to happen before the first import of utils.config: a value that
# is already set, even an empty one, wins over the .env file.
for _pid in ("GROQ", "GEMINI", "OPENAI", "DEEPSEEK", "ANTHROPIC", "MISTRAL", "OPENROUTER", "CLOUDFLARE", "NVIDIA", "CEREBRAS",
             "SAMBANOVA", "COHERE", "TOGETHER", "CUSTOM_AI"):
    for _n in range(1, 21):
        os.environ[f"{_pid}_API_KEY" + (f"_{_n}" if _n > 1 else "")] = ""


@pytest.fixture(autouse=True)
def _isolated_code_output_dir(tmp_path_factory, monkeypatch):
    from utils.config import Config
    out = tmp_path_factory.mktemp("code_output")
    monkeypatch.setattr(Config, "CODE_OUTPUT_DIR", str(out), raising=False)
    monkeypatch.setenv("FLEXIE_CODE_OUTPUT_DIR", str(out))
    monkeypatch.setattr(Config, "JOB_BUSY_RETRY_WAIT", 0.0, raising=False)    # no real one-minute waits in tests
    monkeypatch.setenv("FLEXIE_JOB_BROWSER_CHECK", "0")                      # no real browser in build tests
    monkeypatch.setenv("FLEXIE_OLLAMA_AUTOSTART", "0")                       # never start the user's real Ollama
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")


@pytest.fixture(autouse=True)
def _coding_agent_gate_off_by_default(monkeypatch):
    """The coding-agent gate depends on which CLIs are installed; tests opt in explicitly."""
    monkeypatch.setenv("FLEXIE_CODING_AGENT_ENABLED", "0")


@pytest.fixture(autouse=True)
def _agent_layer_off_by_default(monkeypatch):
    """The agent layer calls a language model; tests of the keyword path must stay hermetic. Agent tests opt in."""
    monkeypatch.setenv("FLEXIE_AGENT", "off")


@pytest.fixture(autouse=True)
def _laya_off_by_default(monkeypatch):
    """Laya runs as a localhost sidecar; tests of everything else must not depend on it. Decision tests opt in."""
    monkeypatch.setenv("FLEXIE_LAYA", "off")
    monkeypatch.setenv("FLEXIE_TRANSLATOR", "off")


@pytest.fixture(autouse=True)
def _no_extra_keys(monkeypatch):
    """The user's second, third... API key and provider order must not change what a test sees."""
    import os
    import re
    for name in [n for n in os.environ if re.fullmatch(r"[A-Z]+_API_KEY_\d{1,2}", n) or n == "FLEXIE_AI_ORDER"]:
        monkeypatch.delenv(name)


@pytest.fixture(autouse=True)
def _never_write_the_real_env(tmp_path_factory, monkeypatch):
    """Settings writes (mute, keys, models) go to a temp .env in tests, never the user's real one."""
    import utils.config as cfg
    env = tmp_path_factory.mktemp("envfile") / ".env"
    env.write_text("", encoding="utf-8")
    monkeypatch.setattr(cfg, "_env_path", lambda: str(env))


@pytest.fixture(autouse=True)
def _no_real_windows(monkeypatch, request):
    """Tests must never open Explorer, an IDE or a browser on the user's screen (a fake snake-game project did)."""
    import os
    import webbrowser
    monkeypatch.setenv("FLEXIE_IDE_CMD", os.path.join(os.sep, "no-ide-in-tests", "none.exe"))   # ide_command() -> None
    monkeypatch.setattr(os, "startfile", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(webbrowser, "open", lambda *a, **k: False)
    monkeypatch.setattr(webbrowser, "open_new_tab", lambda *a, **k: False)
    if "open_url" in request.node.name:
        return                         # tests of the browser opener itself mock its launch step themselves
    try:
        import utils.helpers as _helpers
        monkeypatch.setattr(_helpers, "open_url_in_chrome", lambda *a, **k: False, raising=False)
    except Exception:  # noqa: BLE001
        pass


@pytest.fixture(autouse=True)
def _no_real_speech(monkeypatch):
    """The in-process SAPI voice would really talk through the speakers (and the mic then hears the test)."""
    monkeypatch.setenv("FLEXIE_TTS_INPROC", "0")
    monkeypatch.setenv("FLEXIE_NO_SOUNDS", "1")                 # and the popup chimes must stay silent


@pytest.fixture(autouse=True)
def _no_marks_on_the_real_screen(tmp_path_factory, monkeypatch):
    """Overlay marks and the status bar stay off, and the screen-sharing consent is a temporary, given one."""
    monkeypatch.setenv("FLEXIE_UI_OVERLAY", "off")
    from core.ui import consent
    path = tmp_path_factory.mktemp("consent") / "consent.json"
    path.write_text('{"Gemini": "test"}', encoding="utf-8")
    monkeypatch.setattr(consent, "_path", lambda: str(path))


@pytest.fixture(autouse=True)
def _keyword_index_in_tmp(tmp_path_factory, monkeypatch):
    """Hybrid search keeps a keyword index next to the memory; tests must never write the real one."""
    monkeypatch.setenv("FLEXIE_KEYWORD_INDEX_DB", str(tmp_path_factory.mktemp("kw") / "kw.db"))
    monkeypatch.setenv("FLEXIE_TURNS_LOG", str(tmp_path_factory.mktemp("turns") / "turns.jsonl"))   # dashboard step history


@pytest.fixture(autouse=True)
def _security_files_in_tmp(tmp_path_factory, monkeypatch):
    """The audit log and key vault (core/security) must never touch the real data files. The subprocess sandbox is
    off by default because many tests replace subprocess.run with fakes; sandbox tests opt in with FLEXIE_SANDBOX=1."""
    sec = tmp_path_factory.mktemp("security")
    monkeypatch.setenv("FLEXIE_AUDIT_LOG", str(sec / "flexie_audit.jsonl"))
    monkeypatch.setenv("FLEXIE_VAULT_PATH", str(sec / "flexie_vault.bin"))
    monkeypatch.setenv("FLEXIE_SANDBOX", "0")


@pytest.fixture
def flexie_ui(monkeypatch):
    """The floating UI, offscreen: no tray, no global hotkeys, fake popup settings, UDP sends recorded."""
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PyQt6")
    from PyQt6.QtWidgets import QApplication

    from interface import ui
    app = QApplication.instance() or QApplication([])
    sent = []
    monkeypatch.setattr(ui.FlexieUI, "_send_udp", lambda self, m: sent.append(m) or True)
    monkeypatch.setattr(ui.HotkeyListener, "start", lambda self: None)
    monkeypatch.setattr(ui.FlexieUI, "_setup_tray", lambda self: None)
    import PyQt6.QtCore as qtcore

    class FakeSettings:                              # never read or write the user's real popup settings
        store: dict = {}

        def __init__(self, *a):
            pass

        def value(self, key, default=None):
            return self.store.get(key, default)

        def setValue(self, key, val):
            self.store[key] = val
    monkeypatch.setattr(qtcore, "QSettings", FakeSettings)
    w = ui.FlexieUI()
    w.move(-5000, -5000)
    yield w, sent, app
    w.close()
    w.panel.close()


@pytest.fixture(autouse=True)
def _no_real_keystrokes(monkeypatch):
    """No test may type into the real desktop: interactive mode's typing goes to a recorder unless a test opts out
    with its own stub. (A test once typed an address into whatever window was in front.)"""
    typed = []
    try:
        from core.ui import uia
    except Exception:  # noqa: BLE001
        yield typed
        return
    monkeypatch.setattr(uia, "type_text", lambda text, interval=0.0, newline="enter": typed.append(text))
    monkeypatch.setattr(uia, "_click", lambda el: typed.append(("click", el.id)) or "clicked its centre")
    monkeypatch.setattr(uia, "bring_to_front", lambda win: True)
    try:                                   # what is open on the real screen must never change a test's result
        from core.ui import mode
        monkeypatch.setattr(mode, "_browser_in_front", lambda: False)
        monkeypatch.setattr(mode, "_any_browser", lambda: False)
    except Exception:  # noqa: BLE001
        pass
    try:
        from core.handlers import context
        monkeypatch.setattr(context, "_paste_target", lambda: ("notepad", False))
    except Exception:  # noqa: BLE001
        pass
    try:                                   # nobody types an answer in a test: do not wait 20 seconds for one
        from core import answer_box
        monkeypatch.setattr(answer_box, "TYPED_WAIT", 0.3)
    except Exception:  # noqa: BLE001
        pass
    try:                                   # no real keys, clicks or mouse moves either (tests may stub their own)
        import pyautogui
        for name in ("hotkey", "press", "click", "write", "typewrite", "keyDown", "keyUp", "moveTo", "scroll",
                     "hscroll", "doubleClick", "rightClick", "dragTo", "mouseDown", "mouseUp"):
            monkeypatch.setattr(pyautogui, name, lambda *a, _n=name, **k: typed.append((_n, a)))
    except Exception:  # noqa: BLE001
        pass
    yield typed
