"""Live bugs from 18 Dec: '3d rocket' became a coding job, 'open it in edge' / 'status' were web searches,
a typo of 'interactive' opened VS Code, follow-ups about a running job stopped it."""
import types

import pytest


class Orch:
    def __init__(self):
        self.said = []
        from core.router import IntentRouter
        self.router = IntentRouter()

    def speak(self, t, **k):
        self.said.append(t)


@pytest.fixture(autouse=True)
def _features():
    from core import feature_registry as fr
    fr.load_all()


def test_build_3d_rocket_is_the_3d_maker_not_a_coding_job(monkeypatch):
    from core import project_router
    called = []
    monkeypatch.setattr(project_router, "classify", lambda *a, **k: called.append(1) or None)
    assert project_router.route(Orch(), "build 3d rocket") is False and called == []


@pytest.mark.parametrize("text, on", [("interative mode on", True), ("activate interative mode", True),
                                      ("intractive mode off", False)])
def test_typos_of_interactive_switch_the_mode(text, on):
    from core.router import IntentRouter
    from core.ui import mode
    assert IntentRouter().route(text)[0] == "interactive_mode"
    assert bool(mode._ON.match(text)) is on and bool(mode._OFF.match(text)) is not on


def _made_model(tmp_path, monkeypatch):
    from core.features import model3d
    obj = tmp_path / "rocket.obj"
    obj.write_text("v 0 0 0\n")
    (tmp_path / "rocket.html").write_text("<html></html>")
    monkeypatch.setitem(model3d._last, "obj", str(obj))
    monkeypatch.setitem(model3d._last, "name", "rocket")
    monkeypatch.setitem(model3d._last, "at", __import__("time").time())
    opened = []
    monkeypatch.setattr(model3d, "_open_in_browser", lambda path, b: opened.append((path, b)) or True)
    return model3d, opened


@pytest.mark.parametrize("said, browser", [("once build open in edge", "edge"), ("open it in chrome", "chrome"),
                                           ("show the rocket in firefox", "firefox")])
def test_open_the_model_in_the_named_browser(tmp_path, monkeypatch, said, browser):
    model3d, opened = _made_model(tmp_path, monkeypatch)
    o = Orch()
    assert model3d.handle_contextual(o, said) == "executed"
    assert opened and opened[0][1].lower() == browser and "Opening" in o.said[-1]


def test_status_of_the_build_reports_the_model(tmp_path, monkeypatch):
    model3d, _opened = _made_model(tmp_path, monkeypatch)
    o = Orch()
    assert model3d.handle_contextual(o, "status of 3d rocket build") == "executed"
    assert "is built" in o.said[-1]


def test_follow_ups_about_the_running_job_do_not_stop_it():
    from core.orchestrator import FlexieOrchestrator as Orchestrator
    o = Orchestrator.__new__(Orchestrator)
    o.logger = types.SimpleNamespace(info=lambda *a, **k: None)
    o.router = types.SimpleNamespace(route=lambda t: ("conversational", 0.0))
    o.ui_steer, o.ui_task_active, o.is_processing, o.stopped = [], False, True, []
    o.interrupt = lambda reason="", explicit=True: o.stopped.append(reason)
    for said in ("once build open in edge", "status of 3d rocket build", "when it's done open it", "is it ready"):
        assert not o._steer(said)
    assert o.stopped == []
    o._steer("play lofi music on youtube")
    assert o.stopped                                             # a different command still replaces the job


def test_resume_build_goes_to_the_build_job_not_opencode(monkeypatch):
    from core import project_router
    called = []
    monkeypatch.setattr(project_router, "classify", lambda *a, **k: called.append(1) or None)
    assert project_router.route(Orch(), "resume build") is False and called == []

