"""Per-feature AI provider/key-slot/model routing, live model fetching, API endpoints, and UI studio."""
from __future__ import annotations

import json
import os
import sys
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from core import feature_ai
from core import settings_service as ss
from utils.config import SUPPORTED_PROVIDERS, Config


@pytest.fixture(autouse=True)
def isolated_routes(tmp_path, monkeypatch):
    monkeypatch.setenv("FLEXIE_FEATURE_AI_PATH", str(tmp_path / "feature_ai_routes.json"))
    import utils.config as cfg
    monkeypatch.setattr(cfg, "_env_path", lambda: str(tmp_path / ".env"))
    from core import key_router  # the real keys of this PC stay out of these tests
    monkeypatch.setattr(cfg, "_vault_secret", lambda name: "")
    for pid in SUPPORTED_PROVIDERS:
        first = SUPPORTED_PROVIDERS[pid]["env"]
        monkeypatch.setattr(Config, first, "", raising=False)
        for n in range(1, key_router.MAX_KEYS + 1):
            monkeypatch.delenv(first if n == 1 else f"{first}_{n}", raising=False)
    env, conf = dict(os.environ), {k: v for k, v in vars(Config).items() if k.isupper()}
    yield tmp_path
    for k in set(os.environ) - set(env):            # saving a key also sets it for this process: later tests must not see it
        os.environ.pop(k, None)
    os.environ.update(env)
    for k in [k for k in vars(Config) if k.isupper()]:
        if k not in conf:
            delattr(Config, k)
        elif getattr(Config, k) is not conf[k]:
            setattr(Config, k, conf[k])


def test_supported_free_providers_have_base_urls_and_models():
    for pid in ("groq", "gemini", "openrouter", "cloudflare", "nvidia", "cerebras", "sambanova", "cohere", "custom"):
        assert pid in SUPPORTED_PROVIDERS
        assert SUPPORTED_PROVIDERS[pid]["models"]
    assert SUPPORTED_PROVIDERS["openrouter"]["base_url"] == "https://openrouter.ai/api/v1"
    assert SUPPORTED_PROVIDERS["nvidia"]["base_url"] == "https://integrate.api.nvidia.com/v1"


def test_feature_ai_exact_intent_beats_group_and_deletes_cleanly():
    ok, err = feature_ai.set_route("coding_dev", "openrouter", "qwen/qwen3-coder:free", key_slot=2, strict=False)
    assert ok and not err
    ok2, _ = feature_ai.set_route("code_gen", "groq", "openai/gpt-oss-120b", key_slot=1, strict=True)
    assert ok2

    with feature_ai.feature_scope("dev_build"):
        r = feature_ai.resolve_for()
        assert r["provider"] == "openrouter" and r["key_slot"] == 2 and r["matched_scope"] == "coding_dev"

    with feature_ai.feature_scope("code_gen"):
        r = feature_ai.resolve_for()
        assert r["provider"] == "groq" and r["strict"] is True and r["matched_scope"] == "code_gen"

    assert feature_ai.delete_route("code_gen") is True
    with feature_ai.feature_scope("code_gen"):
        r = feature_ai.resolve_for()
        assert r["matched_scope"] == "coding_dev"


def test_brain_uses_assigned_slot_and_model_for_scoped_feature(monkeypatch):
    import importlib.util
    import pathlib

    spec = importlib.util.spec_from_file_location(
        "tp_fallback", pathlib.Path(__file__).with_name("test_provider_fallback.py")
    )
    tp_mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(tp_mod)
    make_brain = tp_mod.make_brain

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-slot1-000001")
    monkeypatch.setenv("OPENROUTER_API_KEY_2", "sk-or-slot2-000002")
    monkeypatch.setattr(Config, "OPENROUTER_API_KEY", "sk-or-slot1-000001", raising=False)

    created_calls: list[tuple[str, str]] = []

    class FakeOpenAI:
        def __init__(self, api_key="", base_url=None, **kw):
            self.api_key = api_key
            self.base_url = base_url
            self.chat = SimpleNamespace(
                completions=SimpleNamespace(
                    create=lambda **req: (
                        created_calls.append((self.api_key, req["model"]))
                        or SimpleNamespace(
                            choices=[SimpleNamespace(message=SimpleNamespace(content=f"from:{req['model']}"))],
                            usage=None,
                        )
                    )
                )
            )

    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=FakeOpenAI))
    b = make_brain()
    feature_ai.set_route("coding_dev", "openrouter", "qwen/qwen3-coder:free", key_slot=2, strict=True)

    with feature_ai.feature_scope("code_gen"):
        out = b.ask("write fibonacci", use_rag=False)
    assert out == "from:qwen/qwen3-coder:free"
    assert created_calls == [("sk-or-slot2-000002", "qwen/qwen3-coder:free")]


def test_fetch_provider_models_with_live_mock(monkeypatch):
    from core.llm_providers import fetch_provider_models

    class FakeOpenAI:
        def __init__(self, api_key="", base_url=None, **kw):
            assert api_key == "sk-or-live-test-key"
            assert base_url == "https://openrouter.ai/api/v1"
            self.models = SimpleNamespace(
                list=lambda: SimpleNamespace(data=[SimpleNamespace(id="z/free-model"), SimpleNamespace(id="a/coder:free")])
            )

    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=FakeOpenAI))
    res = fetch_provider_models("openrouter", api_key="sk-or-live-test-key")
    assert res["ok"] is True
    assert "a/coder:free" in res["models"] and "z/free-model" in res["models"]
    assert "sk-or-live-test-key" not in json.dumps(res)


def test_settings_apply_saves_base_url_and_feature_routes_without_secret_leaks():
    changed, problems = ss.apply({
        "keys": {"custom": "sk-custom-secret-key-9999"},
        "base_urls": {"custom": "http://127.0.0.1:1234/v1"},
        "models": {"custom": "local-coder-7b"},
        "feature_routes": {
            "agent_planner": {"provider": "custom", "model": "local-coder-7b", "key_slot": 1, "strict": False},
        },
    })
    assert changed == 4 and problems == []
    snap = ss.snapshot()
    dumped = json.dumps(snap)
    assert "sk-custom-secret-key-9999" not in dumped
    custom_row = next(p for p in snap["providers"] if p["id"] == "custom")
    assert custom_row["base_url"] == "http://127.0.0.1:1234/v1"
    assert snap["feature_ai"]["routes"]["agent_planner"]["model"] == "local-coder-7b"


def test_api_server_ai_assign_and_bridge_studio_route(monkeypatch):
    import interface.web_ui_bridge as br
    from interface.api_server import create_app
    from utils import udp_auth

    html_page = br._render_html(br.HTML_FILE_AI).decode("utf-8")
    assert br.AUTH_TOKEN in html_page and "{{AUTH_TOKEN}}" not in html_page
    assert "Assign API Key + Model to a Specific Feature" in html_page

    import interface.api_server as api_mod
    monkeypatch.setattr(udp_auth, "get_token", lambda: "test-bearer-token")
    monkeypatch.setattr(api_mod, "get_token", lambda: "test-bearer-token")
    app = create_app(orch=None)
    client = TestClient(app)
    hdr = {"Authorization": "Bearer test-bearer-token"}

    r = client.post("/api/flexie/ai/assign", headers=hdr, json={
        "feature": "deep_research",
        "provider": "nvidia",
        "model": "nvidia/llama-3.3-nemotron-super-49b-v1",
        "api_key": "nvapi-secret-key-12345678",
        "strict": True,
    })
    assert r.status_code == 200
    body = r.json()
    assert body["problems"] == [] and body["key_slot"] == 1
    assert body["feature_ai"]["routes"]["deep_research"]["provider"] == "nvidia"
    assert "nvapi-secret-key-12345678" not in json.dumps(body)

    r2 = client.post("/api/flexie/ai/unassign", headers=hdr, json={"feature": "deep_research"})
    assert r2.status_code == 200 and r2.json()["removed"] is True


# ───────────── the assigned AI keeps to the limits, to "local only" and to its own address ─────────────
def _brain(monkeypatch, active="auto", cooling=0, reply="cloud answer"):
    import core.brain as bm
    b = bm.Brain.__new__(bm.Brain)
    b.system_prompt, b.calls, b.outcomes = "s", [], []
    fb = SimpleNamespace(admit=lambda p, m: (not cooling, "limit"), cooling=lambda p, m: cooling,
                         succeeded=lambda p, m: b.outcomes.append(("ok", p, m)), failed=lambda p, m, e: b.outcomes.append(("bad", p, m)) or 0)

    def create(**k):
        b.calls.append(k)
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(usage=None, choices=[SimpleNamespace(message=SimpleNamespace(content=reply))])
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    b._active_provider, b._fallback, b._client_for_slot = (lambda: active), (lambda: fb), (lambda p, s: client)
    monkeypatch.setattr(bm, "is_online", lambda: True)
    monkeypatch.setattr(Config, "ENGINE", "auto", raising=False)
    return b


def _ask_route(b, route=None):
    return b._ask_feature_route(route or feature_ai.resolve_for("general_chat"), "hi", None, "s", 300, None, bool, False)


def test_local_only_beats_an_assigned_online_ai(monkeypatch):
    feature_ai.set_route("general_chat", "groq", "m1")
    assert _brain(monkeypatch)._feature_route("general_chat")["provider"] == "groq"
    assert _brain(monkeypatch, active="ollama")._feature_route("general_chat") is None
    b = _brain(monkeypatch)
    monkeypatch.setattr(Config, "ENGINE", "ollama", raising=False)
    assert b._feature_route("general_chat") is None
    feature_ai.set_route("general_chat", "ollama", "qwen")
    assert b._feature_route("general_chat")["model"] == "qwen"


def test_an_assigned_ai_at_its_limit_is_not_called(monkeypatch):
    feature_ai.set_route("general_chat", "groq", "m1", key_slot=2)
    b = _brain(monkeypatch, cooling=60)
    assert _ask_route(b) is None and b.calls == []
    b = _brain(monkeypatch)
    assert _ask_route(b) == "cloud answer" and b.outcomes == [("ok", "groq", "m1#2")]
    b = _brain(monkeypatch, reply=RuntimeError("429"))
    assert _ask_route(b) is None and b.outcomes == [("bad", "groq", "m1#2")]


def test_an_answer_from_an_assigned_local_model_counts_as_local(monkeypatch):
    import core.brain as bm
    import core.inference as inf
    monkeypatch.setattr(inf, "OllamaEngine", lambda **k: SimpleNamespace(
        available=lambda: True, generate=lambda *a, **k: SimpleNamespace(text="local", model="q")))
    bm.answered_locally(reset=True)
    assert _ask_route(_brain(monkeypatch), {"provider": "ollama", "model": "q"}) == "local"
    assert bm.answered_locally(reset=True)


def test_only_one_allowed_ai_means_no_local_stand_in(monkeypatch):
    assert _brain(monkeypatch, active="groq").online_back_in() == 0
    feature_ai.set_route("agent_planner", "groq", "m1", strict=True)
    with feature_ai.feature_scope("agent_planner"):
        assert _brain(monkeypatch, cooling=99).online_back_in() == 0


def test_limits_know_the_model_of_every_provider(monkeypatch):
    b = _brain(monkeypatch)
    for pid in SUPPORTED_PROVIDERS:
        assert all(b._models_of(pid)), pid


def test_a_saved_key_is_never_sent_to_another_address(monkeypatch):
    from core import key_router
    from core.llm_providers import fetch_provider_models
    used = []
    monkeypatch.setattr(key_router, "slot_key", lambda p, n=1: used.append(p) or "saved")
    for pid in ("groq", "openai"):
        assert "type the API key" in fetch_provider_models(pid, base_url="http://other.example/v1")["error"]
        assert "type the API key" in ss.test_provider(SimpleNamespace(), pid, base_url="http://other.example/v1")["error"]
    assert used == []


def test_moving_a_custom_address_needs_the_key_again():
    ss.apply({"keys": {"custom": "sk-custom-key-0001"}, "base_urls": {"custom": "http://127.0.0.1:1234/v1"}})
    changed, problems = ss.apply({"base_urls": {"custom": "http://other.example/v1"}})
    assert changed == 0 and "enter the API key again" in problems[0]
    assert ss.apply({"keys": {"custom": "sk-custom-key-0002"}, "base_urls": {"custom": "http://other.example/v1"}}) == (2, [])


def test_bad_key_numbers_and_refused_keys_assign_nothing():
    changed, problems = ss.apply({"feature_routes": {"general_chat": {"provider": "groq", "model": "m", "key_slot": "abc"}}})
    assert changed == 0 and "must be a number" in problems[0]
    changed, problems = ss.apply({"keys": {"openrouter": "bad key!"}, "feature_routes": {"general_chat": {"provider": "openrouter", "model": "m"}}})
    assert changed == 0 and any("not assigned" in p for p in problems) and feature_ai.list_routes() == {}


def test_the_route_gets_the_number_the_new_key_really_has(monkeypatch):
    monkeypatch.setattr(Config, "OPENROUTER_API_KEY", "sk-or-key-000001", raising=False)
    monkeypatch.setenv("OPENROUTER_API_KEY_3", "sk-or-key-000003")           # number 2 is free
    ss.apply({"add_keys": {"openrouter": "sk-or-key-000002"},
              "feature_routes": {"general_chat": {"provider": "openrouter", "model": "m", "key_slot": 4}}})
    assert feature_ai.list_routes()["general_chat"]["key_slot"] == 2


def test_default_models_are_in_their_own_list():
    from core.llm_providers import LLMProviderManager
    for pid, meta in SUPPORTED_PROVIDERS.items():
        assert meta["default_model"] in meta["models"], pid
    for p in LLMProviderManager.DEFAULT_PROVIDERS:
        assert p.model == SUPPORTED_PROVIDERS[p.name]["default_model"], p.name


def test_local_only_never_reaches_the_backup_list_of_online_providers(monkeypatch):
    """The provider list reads ACTIVE_PROVIDER from the environment; a mode that changes it only in memory must hold too."""
    import core.brain as bm
    b = _brain(monkeypatch, active="ollama")
    b.vector_store = b.context_compiler = b.memory_manager = None
    b.groq_client = object()
    asked = []
    b.provider_manager = SimpleNamespace(query=lambda *a, **k: asked.append(1) or ("online answer", "groq"), allow=lambda n: True, report=lambda *a: None)
    monkeypatch.setattr(b, "_ask_local_engine", lambda *a, **k: "")
    monkeypatch.setattr(bm.Brain, "_ddg_search", lambda self, p: "", raising=False)
    assert b._local_first_enabled("ollama") and not b._local_first_enabled("auto")
    assert "online answer" not in str(b._ask_impl("hi", None, "s", False, False, allow_search=False)) and asked == []
