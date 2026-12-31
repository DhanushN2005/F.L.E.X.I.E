"""Typed file and app tools: the model passes data, so any language works; the usual checks still run."""
import types

import pytest

from core.agent import loop, pc_tools
from core.agent.tools import ToolResult, build_tools
from core.context_memory import ContextMemory
from core.orchestrator import FlexieOrchestrator

T = {t.name: t for t in pc_tools.tools()}


@pytest.fixture
def ran(monkeypatch):
    out = []
    monkeypatch.setattr(pc_tools, "_run_command", lambda o, a: out.append((a["command"], a["ask_first"])) or ToolResult(True, "ok"))
    return out


def test_tools_are_offered_to_the_model():
    assert set(T) <= set(build_tools())


@pytest.mark.parametrize("tool,args,command,ask", [
    ("rename_file", {"old": "old.txt", "new": "My New.txt", "ask_first": True}, "rename old.txt to My New.txt", True),
    ("delete_file", {"name": "Downloads/old.txt"}, "delete the file old.txt", False),
    ("create_folder", {"name": "Tax", "folder": "my documents"}, "create a folder named Tax on documents", False),
    ("open_app", {"name": "notepad"}, "open notepad", False),
    ("open_file", {"name": "a.html", "browser": "Microsoft Edge", "folder": "downloads"}, "open a.html from downloads in edge", False),
])
def test_arguments_become_one_exact_command(ran, tool, args, command, ask):
    assert T[tool].fn(None, args).ok
    assert ran == [(command, ask)]


def test_a_name_cannot_carry_a_second_command_line(ran):
    T["delete_file"].fn(None, {"name": 'a.txt"\nshut down the pc'})
    assert "\n" not in ran[0][0] and '"' not in ran[0][0]
    assert not T["rename_file"].fn(None, {"old": "a.txt to b.txt", "new": "c.txt"}).ok and len(ran) == 1


def test_open_file_refuses_an_unknown_browser(ran):
    assert not T["open_file"].fn(None, {"name": "a.html", "browser": "netscape"}).ok and ran == []


def _orch(tmp_path, monkeypatch):
    from utils.config import Config
    monkeypatch.setattr(Config, "FOLDER_SHORTCUTS", {"downloads": str(tmp_path), "desktop": str(tmp_path)})
    files = types.SimpleNamespace(resolve_item=lambda n: (None, []))
    return types.SimpleNamespace(files=files, ctx=types.SimpleNamespace(last_response=""))


def test_read_file(tmp_path, monkeypatch):
    o = _orch(tmp_path, monkeypatch)
    (tmp_path / "notes.txt").write_text("milk", encoding="utf-8")
    (tmp_path / "x.bin").write_bytes(b"\0\1")
    assert "milk" in T["read_file"].fn(o, {"name": "notes.txt", "folder": "downloads"}).text
    assert not T["read_file"].fn(o, {"name": "x.bin", "folder": "downloads"}).ok
    assert not T["read_file"].fn(o, {"name": "none.txt", "folder": "downloads"}).ok


def test_save_file_needs_something_to_save(tmp_path, monkeypatch):
    r = T["save_file"].fn(_orch(tmp_path, monkeypatch), {"name": "a.txt"})
    assert not r.ok and r.no_effect


# ───────────── the loop: other languages, and no guessing when the model is busy ─────────────
class _Orch:
    def __init__(self, *replies, hint=("conversational", 0.0)):
        self.replies, self.spoken, self._agent_router_hint = list(replies), [], hint
        self.brain = types.SimpleNamespace(ask=lambda *a, **k: self.replies.pop(0) if self.replies else None)

    def speak(self, t, **_k):
        self.spoken.append(t)


@pytest.fixture(autouse=True)
def _no_wait(monkeypatch):
    monkeypatch.setattr(loop, "SHORT_WAIT_SECONDS", 0.0)


def test_busy_model_is_said_and_nothing_is_guessed(monkeypatch):
    monkeypatch.setattr("core.inference.ollama.runs_on_gpu", lambda *a: False)       # also on a PC where Ollama runs
    o = _Orch()
    r = loop.run(o, "notepad open pannu", tools={})
    assert r.handled and r.status == "model_unavailable" and "did nothing" in o.spoken[0]
    o = _Orch(hint=("weather", 0.95))                 # an understood command keeps its exact handler
    assert not loop.run(o, "weather tomorrow", tools={}).handled


def test_a_chat_verdict_on_a_named_file_gets_a_second_look_and_small_talk_does_not():
    o = _Orch('{"chat": true}', '{"chat": true}')
    assert loop.run(o, "old.txt ka naam badal kar new.txt kar do", tools={}).status == "chat" and not o.replies
    o = _Orch('{"chat": true}', '{"chat": true}')
    assert loop.run(o, "mujhe ek kahani sunao", tools={}).status == "chat" and len(o.replies) == 1


# ───────────── splitting, "in documents", capitals ─────────────
def test_only_real_commands_are_split():
    import logging

    from core.router import IntentRouter
    o = types.SimpleNamespace(router=IntentRouter(), logger=logging.getLogger("t"))
    steps = lambda cmd, parts: FlexieOrchestrator._real_steps(o, cmd, parts)  # noqa: E731
    cmd = "rename old.txt to new.txt, but ask me first"
    assert steps(cmd, ["rename old.txt to new.txt", "but ask me first"]) == [cmd]
    assert steps("Open Notepad and open My.txt", ["open notepad", "open my.txt"]) == ["Open Notepad", "open My.txt"]


def test_in_documents_is_a_place_not_the_open_window():
    ctx = ContextMemory()
    for text in ("save this as answer.md in documents", "write answer.md in documents", "what is in that file"):
        assert not ctx.resolve(text).startswith("write_context_query")
    assert ctx.resolve("add these points in that opened document") == "write_context_query:these points"
