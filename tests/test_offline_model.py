"""The model on this PC gets the caller's instructions, and a chat reply never claims work that no tool did."""
import types
from unittest.mock import MagicMock

from core.agent.loop import claims_done
from core.brain import Brain
from core.handlers import dispatcher


def _brain(monkeypatch, online=False):
    b = Brain.__new__(Brain)
    b.system_prompt = "PERSONA"
    b.context_compiler = b.provider_manager = b.groq_client = None
    monkeypatch.setattr("core.brain.is_online", lambda: online)
    monkeypatch.setattr("utils.config.Config.ACTIVE_PROVIDER", "auto", raising=False)
    monkeypatch.setattr(Brain, "_ollama_reasoning", lambda self, *a, **k: None)
    return b


def test_offline_the_local_model_gets_the_callers_instructions(monkeypatch):
    b, seen = _brain(monkeypatch), []

    def local(self, prompt, sys_p, max_tokens, history=None, timeout=None):
        seen.append((sys_p, max_tokens))
        return "" if len(seen) == 1 else '{"steps":[]}'
    monkeypatch.setattr(Brain, "_ask_local_engine", local)
    b._ask_impl("copy it", None, "PLAN IN JSON", False, False, 777)
    assert seen and all(s == ("PLAN IN JSON", 777) for s in seen)


def test_a_caller_that_asks_the_local_model_itself_is_not_answered_by_it_twice(monkeypatch):
    b = _brain(monkeypatch)
    monkeypatch.setattr(Brain, "_ask_local_engine", lambda self, *a, **k: "should not be asked")
    assert b._ask_impl("copy it", None, "PLAN", False, False, skip_local=True, allow_search=False) == ""


def _chat(monkeypatch, reply, undone):
    orch, said = MagicMock(), []
    orch.speak = lambda t, **k: said.append(t)
    orch.current_mode, orch._agent_undone = "standard", undone
    orch.brain.ask_stream = lambda *a, **k: iter(reply)
    orch.ctx = types.SimpleNamespace(update=lambda **k: None, last_response=None)
    monkeypatch.setattr(dispatcher, "_conversation_history", lambda *a: [])
    orch.router = orch.preferences = None
    dispatcher.handle_conversational(orch, "copy every image into pics")
    return " ".join(said)


def test_a_chat_reply_cannot_claim_a_job_that_never_ran(monkeypatch):
    false = ["On it, sir. ", "All images copied to the Pics folder. ", "Done."]
    assert "did nothing" in _chat(monkeypatch, false, "copy every image into pics")
    assert "copied" not in _chat(monkeypatch, false, "copy every image into pics")
    assert "Which folder" in _chat(monkeypatch, ["Which folder do you mean?"], "copy every image into pics")
    assert "copied" in _chat(monkeypatch, false, None)            # an ordinary chat is left alone


def test_claims():
    assert claims_done("Deleting all .txt files") and claims_done("The page is saved.")
    assert not claims_done("Which folder do you mean?")
