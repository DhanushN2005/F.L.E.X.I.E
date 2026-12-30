"""Several keys per provider and the provider order (core/key_router.py). Fakes only, no network."""
import os
from types import SimpleNamespace

import pytest

from core import key_router as kr
from tests.test_provider_fallback import Clock, client, make_brain, world  # noqa: F401 - world is an autouse fixture
from utils.config import Config, _is_allowed_env_key

DAY = "Error 429: Rate limit reached for model `m` in organization `{}` on requests per day (RPD): Limit 100. Please try again in 14m24s."


def ring(clock=None, **replies):
    """KeyRing over fake keys; replies: key -> list of texts / exceptions, the last one repeats."""
    calls = []

    def build(key):
        def create(**kw):
            calls.append((key, kw["model"]))
            r = replies[key]
            r = r.pop(0) if len(r) > 1 else r[0]
            if isinstance(r, Exception):
                raise r
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=r))], usage=None)
        return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    k = kr.KeyRing("groq", list(replies), build, clock or Clock())
    return k, calls


def say(k, model="m"):
    return k.chat.completions.create(model=model).choices[0].message.content


def test_next_key_answers_and_the_first_returns_after_its_rest():
    c = Clock()
    k, calls = ring(c, a=[RuntimeError("429 rate limit, try again in 20s"), "from a"], b=["from b"])
    assert say(k) == "from b" and say(k) == "from b"
    assert calls == [("a", "m"), ("b", "m"), ("b", "m")]            # the resting key is not asked again
    c.t += 21
    assert say(k) == "from a"


def test_a_limit_is_per_model():
    k, _ = ring(a=[RuntimeError("429 rate limit"), "from a"], b=["from b"])
    assert say(k, "big") == "from b" and say(k, "small") == "from a"


def test_a_refused_key_rests_for_every_model():
    bad = RuntimeError("Invalid API Key")
    bad.status_code = 401
    k, calls = ring(a=[bad], b=["from b"])
    assert say(k, "x") == "from b" and say(k, "y") == "from b"
    assert [key for key, _m in calls] == ["a", "b", "b"]


def test_all_keys_used_up_reports_a_daily_limit_and_the_shortest_wait():
    from core.security.rate_limiter import FallbackState, retry_after
    k, calls = ring(a=[RuntimeError(DAY.format("org_1"))], b=[RuntimeError("429 rate limit, try again in 40s")])
    with pytest.raises(kr.KeysBusy) as e:
        say(k)
    assert retry_after(e.value) == 40
    with pytest.raises(kr.KeysBusy):
        say(k)
    assert len(calls) == 2                                           # resting keys cost no request
    k, _ = ring(a=[RuntimeError(DAY.format("org_1"))], b=[RuntimeError(DAY.format("org_2"))])
    fb = FallbackState()
    with pytest.raises(kr.KeysBusy) as e:
        say(k)
    fb.failed("groq", "m", e.value)
    assert "Today's free limit" in fb.busy_words()


def test_keys_of_one_account_rest_together():
    k, calls = ring(a=[RuntimeError(DAY.format("org_1"))], b=[RuntimeError(DAY.format("org_1"))], c=["from c"])
    assert say(k, "m1") == "from c"
    calls.clear()
    assert say(k, "m2") == "from c"
    assert [key for key, _m in calls] == ["a", "c"]                   # b shares a's allowance: not worth a request
    assert k.status()["shared"] == 1


@pytest.mark.parametrize("err", [ConnectionError("connection reset"), RuntimeError("503 service unavailable"), TimeoutError("timed out")])
def test_other_faults_are_not_blamed_on_the_key(err):
    k, calls = ring(a=[err], b=["from b"])
    with pytest.raises(type(err)):
        say(k)
    assert len(calls) == 1 and k.status()["resting"] == {}


def test_a_too_large_request_does_not_burn_every_key():
    big = RuntimeError("Request too large, rate_limit_exceeded")
    big.status_code = 413
    k, calls = ring(a=[big], b=["from b"])
    with pytest.raises(RuntimeError):
        say(k)
    assert len(calls) == 1


# ------------------------------------------------------------------ through the brain
def test_brain_second_groq_key_then_gemini(monkeypatch):
    b = make_brain()
    b.groq_client, calls = ring(a=[RuntimeError("429 rate limit")], b=["from key two", RuntimeError("429 rate limit")])
    gem = []
    b.gemini_new_client = SimpleNamespace(models=SimpleNamespace(
        generate_content=lambda **kw: gem.append(kw["model"]) or SimpleNamespace(text="from gemini", usage_metadata=None)))
    assert b.ask("q1", use_rag=False) == "from key two" and gem == []
    assert b.ask("q2", use_rag=False) == "from gemini"
    assert "Groq has 2 keys, 2 resting" in b.describe_fallback()


def test_single_provider_mode_never_switches(monkeypatch):
    monkeypatch.setattr(Config, "ACTIVE_PROVIDER", "groq", raising=False)
    b = make_brain()
    b.groq_client, b.openai_client = client(RuntimeError("503")), client("from openai")
    assert b.ask("q", use_rag=False) == "ddg-fallback" and b.openai_client.calls == []


def test_local_only_never_calls_the_cloud(monkeypatch):
    monkeypatch.setattr(Config, "ACTIVE_PROVIDER", "ollama", raising=False)
    b = make_brain()
    b.groq_client = client("cloud")
    b.ask("q", use_rag=False)
    assert b.groq_client.calls == []


def test_the_users_order(monkeypatch):
    assert kr.order()[:2] == ["groq", "openai"] and kr.order("gemini")[:2] == ["gemini", "groq"]
    monkeypatch.setenv("FLEXIE_AI_ORDER", "openai, nonsense, groq")
    assert kr.order()[:2] == ["openai", "groq"] and kr.order("gemini")[:3] == ["gemini", "openai", "groq"]
    b = make_brain()
    b.groq_client, b.openai_client = client("from groq"), client("from openai")
    assert b.ask("q", use_rag=False) == "from openai"


def test_gemini_tries_its_next_model_when_one_hangs():
    b, asked = make_brain(), []

    def gen(model, **kw):
        asked.append(model)
        if model != "gemini-flash-lite-latest":
            raise RuntimeError("504 DEADLINE_EXCEEDED")
        return SimpleNamespace(text="ok", usage_metadata=None)
    b.gemini_new_client = SimpleNamespace(models=SimpleNamespace(generate_content=gen))
    b.gemini_model_name = "gemini-flash-latest"
    assert b._ask_gemini("q", "", None, None, None) == "ok" and asked[-1] == "gemini-flash-lite-latest"
    asked.clear()
    b._ask_gemini("q", "", None, None, None)
    assert asked == ["gemini-flash-lite-latest"]                      # remembered


# ------------------------------------------------------------------ saving
@pytest.fixture
def saved(monkeypatch):
    for n in range(2, 6):
        monkeypatch.setenv(f"GROQ_API_KEY_{n}", "")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_first_key_000001")
    monkeypatch.setattr(Config, "GROQ_API_KEY", "gsk_first_key_000001", raising=False)


def test_add_and_remove_through_the_dashboard(saved):
    from core import settings_service as ss
    assert ss.apply({"add_keys": {"groq": "gsk_second_key_00002"}}) == (1, [])
    assert os.environ["GROQ_API_KEY_2"] == "gsk_second_key_00002"
    assert kr.provider_keys("groq") == ["gsk_first_key_000001", "gsk_second_key_00002"]
    row = next(p for p in ss.snapshot()["providers"] if p["id"] == "groq")
    assert row["more_keys"][0]["n"] == 2 and "second" not in str(row)            # only the last characters are shown
    changed, problems = ss.apply({"add_keys": {"groq": "gsk_second_key_00002"}})
    assert changed == 0 and "already saved" in problems[0]
    ss.apply({"remove": ["groq:1"]})
    assert kr.provider_keys("groq") == ["gsk_second_key_00002"] and Config.GROQ_API_KEY == "gsk_second_key_00002"
    ss.apply({"remove": ["groq"]})
    assert kr.provider_keys("groq") == []


def test_one_key_keeps_the_plain_client_and_several_get_a_ring(saved, monkeypatch):
    assert kr.client_for("groq", lambda k: k) == "gsk_first_key_000001"
    monkeypatch.setattr(Config, "GROQ_API_KEY", "gsk_one_00001, gsk_two_00002", raising=False)      # pasted into one field
    assert isinstance(kr.client_for("groq", lambda k: k), kr.KeyRing)
    assert _is_allowed_env_key("GROQ_API_KEY_2") and not _is_allowed_env_key("GROQ_API_KEY_2X")
