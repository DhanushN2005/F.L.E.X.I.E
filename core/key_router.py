"""Several API keys per AI provider, and the order in which providers are tried.

Keys: ``GROQ_API_KEY``, ``GROQ_API_KEY_2``, ``GROQ_API_KEY_3`` ... (the same for every provider). ``KeyRing`` looks like one
SDK client. A key that is rate limited rests for as long as the server says, a key that is refused rests for an hour, and the
next key answers the same request. Any other error (no connection, a server fault) is not the key's fault and goes to the
caller, who tries the next model or provider.

Limits belong to the account, not to the key (Groq: per organization, Gemini: per project): two keys of one account share one
allowance. Groq names the organization when it refuses, so keys found to share one rest together.

    python -m core.key_router list | add groq | remove groq 2 | test
"""
from __future__ import annotations

import logging
import os
import re
import threading
import time

from core.security.rate_limiter import _DAILY, _status, classify_error, retry_after

logger = logging.getLogger("Flexie.Keys")
MAX_KEYS = 20
REFUSED_REST = 3600.0
LONGEST_REST = 3600.0
DEFAULT_ORDER = (
    "groq", "openai", "deepseek", "mistral", "gemini", "anthropic",
    "openrouter", "nvidia", "cerebras", "sambanova", "cloudflare", "cohere", "together", "custom",
)
_REFUSED = re.compile(r"invalid[ _]api[ _]key|api[ _]key not valid|API_KEY_INVALID|incorrect api key|api key (?:has )?expired|"
                      r"organization has been restricted", re.I)
_ORG = re.compile(r"\borg_[A-Za-z0-9]+")


# ------------------------------------------------------------------------------------------------ the saved keys
def _env(pid: str) -> str:
    from utils.config import SUPPORTED_PROVIDERS
    return SUPPORTED_PROVIDERS[pid]["env"]


def split_keys(text: str) -> list[str]:
    return [k for k in re.split(r"[\s,;]+", text or "") if k]


def slots(pid: str) -> list[tuple[int, str, str]]:
    """[(number, setting name, key)] of the saved keys, first one first."""
    from utils.config import Config, _vault_secret
    name, out = _env(pid), []
    first = getattr(Config, name, None) or ""
    for n in range(1, MAX_KEYS + 1):
        setting = name if n == 1 else f"{name}_{n}"
        value = first if n == 1 else (os.environ.get(setting, "") or _vault_secret(setting))
        out += [(n, setting, k) for k in split_keys(value) if k not in {x[2] for x in out}]
    return out


def provider_keys(pid: str) -> list[str]:
    return [k for _n, _s, k in slots(pid)]


def slot_key(pid: str, slot: int = 1) -> str | None:
    """Return the key at 1-based ``slot`` (falls back to first available key if slot is missing)."""
    found = slots(pid)
    if not found:
        return None
    for n, _s, k in found:
        if n == slot:
            return k
    return found[0][2]


def adding(pid: str, key: str) -> dict[str, str]:
    """The settings to write so that ``key`` joins the saved ones. {} when it is already there or there is no room."""
    have = slots(pid)
    if key in {k for _n, _s, k in have}:
        return {}
    used = {n for n, _s, _k in have}
    free = next((n for n in range(1, MAX_KEYS + 1) if n not in used), None)
    return {} if free is None else {_env(pid) if free == 1 else f"{_env(pid)}_{free}": key}


def removing(pid: str, number: int = 0) -> dict[str, str]:
    """The settings to write to forget key ``number`` (0: all of them). The next key takes the place of a removed first one."""
    have = slots(pid)
    if number == 0:
        return {setting: "" for _n, setting, _k in have}
    out = {setting: "" for n, setting, _k in have if n == number}
    rest = [(setting, k) for n, setting, k in have if n > 1]
    if out and number == 1 and rest:
        out.update({_env(pid): rest[0][1], rest[0][0]: ""})
    return out


# ------------------------------------------------------------------------------------------------ which provider first
def order(active: str = "auto") -> list[str]:
    """Provider names, first choice first: the chosen one, then FLEXIE_AI_ORDER, then the rest."""
    wanted = [active] if active in DEFAULT_ORDER else []
    wanted += [p for p in split_keys(os.environ.get("FLEXIE_AI_ORDER", "").lower()) if p in DEFAULT_ORDER]
    return list(dict.fromkeys([*wanted, *DEFAULT_ORDER]))


# ------------------------------------------------------------------------------------------------ one client, many keys
class KeysBusy(RuntimeError):
    """Every key rests. The text carries "429" and the wait, so the fallback chain parks this provider and model."""


class _Path:
    """ring.chat.completions.create(...) -> the same call on the client of a key that may answer."""

    def __init__(self, ring: KeyRing, names: tuple[str, ...]):
        self._ring, self._names = ring, names

    def __getattr__(self, name: str):
        if name.startswith("__"):
            raise AttributeError(name)
        return _Path(self._ring, (*self._names, name))

    def __call__(self, *args, **kwargs):
        def run(client):
            for name in self._names:
                client = getattr(client, name)
            return client(*args, **kwargs)
        return self._ring.call(str(kwargs.get("model") or ""), run)


class KeyRing:
    def __init__(self, name: str, keys: list[str], build, clock=time.monotonic):
        self._name, self._keys, self._build, self._clock = name, list(keys), build, clock
        self._clients: dict[int, object] = {}
        self._rest: dict[tuple[int, str], tuple[float, str]] = {}      # (key, model or "" for all) -> (until, why)
        self._org: dict[int, str] = {}
        self._lock = threading.RLock()

    def __getattr__(self, name: str):
        if name.startswith("_"):
            raise AttributeError(name)
        return _Path(self, (name,))

    def _client(self, i: int):
        with self._lock:
            if i not in self._clients:
                self._clients[i] = self._build(self._keys[i])
            return self._clients[i]

    def _wait(self, i: int, model: str) -> tuple[float, str]:
        now = self._clock()
        with self._lock:
            return max((self._rest.get(k, (0.0, "")) for k in ((i, model), (i, ""))), key=lambda r: r[0] - now)

    def _park(self, i: int, model: str, seconds: float, why: str) -> None:
        with self._lock:
            self._rest[(i, model)] = (self._clock() + seconds, why)

    def _limited(self, i: int, model: str, exc) -> None:
        daily = bool(_DAILY.search(str(exc)))
        seconds = min(LONGEST_REST, max(1.0, retry_after(exc) or (900.0 if daily else 30.0)))
        m = _ORG.search(str(exc))
        with self._lock:
            if m:
                self._org[i] = m[0]
            same = [j for j in range(len(self._keys)) if j == i or (m and self._org.get(j) == m[0])]
        for j in same:
            self._park(j, model, seconds, "daily limit" if daily else "rate limit")
        logger.warning("[Keys] %s key %s rests %.0f s for %s (%s)", self._name, "+".join(str(j + 1) for j in same), seconds, model,
                       "daily limit" if daily else "rate limit")

    def call(self, model: str, run):
        last = None
        for i in range(len(self._keys)):
            if self._wait(i, model)[0] > self._clock():
                continue
            try:
                client = self._client(i)
                if client is None:
                    raise RuntimeError(f"{self._name} client could not be built")
                return run(client)
            except Exception as e:  # noqa: BLE001 - sorted out below; everything that is not about the key is raised again
                if _status(e) in (401, 403) or _REFUSED.search(str(e)):
                    self._park(i, "", REFUSED_REST, "refused")
                    logger.warning("[Keys] %s key %d was refused; not used for an hour", self._name, i + 1)
                elif classify_error(e) == "rate_limit" and _status(e) != 413:      # 413: the request itself is too large
                    self._limited(i, model, e)
                else:
                    raise
                last = e
        waits = [(until - self._clock(), why) for until, why in (self._wait(i, model) for i in range(len(self._keys)))]
        limited = [w for w in waits if w[1] != "refused"]
        if not limited and last is not None:
            raise last
        seconds, why = min(limited or waits)
        raise KeysBusy(f"429 rate limit{' per day' if why == 'daily limit' else ''}: all {len(self._keys)} {self._name} keys are "
                       f"resting for {model}, try again in {max(1.0, seconds):.0f}s") from last

    def status(self) -> dict:
        now, resting = self._clock(), {}
        with self._lock:
            for (i, model), (until, why) in self._rest.items():
                if until > now:
                    resting.setdefault(i + 1, []).append({"model": model, "seconds_left": round(until - now), "why": why})
            orgs = list(self._org.values())
        return {"keys": len(self._keys), "resting": resting, "shared": len(orgs) - len(set(orgs))}


def client_for(pid: str, build):
    """The plain SDK client for one key, a KeyRing for several, None without a key."""
    keys = provider_keys(pid)
    if not keys:
        return None
    return build(keys[0]) if len(keys) == 1 else KeyRing(pid, keys, build)


# ------------------------------------------------------------------------------------------------ command line
def _test_one(pid: str, key: str) -> str:
    from core.security.credential_stripper import strip
    from utils.config import Config
    model, t0 = Config.get_model(pid), time.monotonic()
    try:
        if pid == "gemini":
            from core.llm_providers import build_gemini_client, gemini_generate
            gemini_generate(build_gemini_client(key, 15), model, "Say OK", None, 64)
        elif pid == "anthropic":
            import anthropic
            anthropic.Anthropic(api_key=key, max_retries=0, timeout=15).messages.create(
                model=model, max_tokens=16, messages=[{"role": "user", "content": "Say OK"}])
        else:
            from openai import OpenAI
            base = {"groq": "https://api.groq.com/openai/v1", "deepseek": "https://api.deepseek.com",
                    "mistral": "https://api.mistral.ai/v1"}.get(pid)
            raw = OpenAI(api_key=key, base_url=base, max_retries=0, timeout=15).chat.completions.with_raw_response.create(
                model=model, max_tokens=64, messages=[{"role": "user", "content": "Say OK"}])
            left = raw.headers.get("x-ratelimit-remaining-requests")
            return f"works ({time.monotonic() - t0:.1f} s{f', {left} requests left' if left else ''}) with {model}"
        return f"works ({time.monotonic() - t0:.1f} s) with {model}"
    except Exception as e:  # noqa: BLE001
        return f"failed with {model}: {strip(str(e)).splitlines()[0][:160] if str(e) else type(e).__name__}"


def main(argv: list[str] | None = None) -> int:
    import getpass
    import sys

    from core.settings_service import _KEY_RE
    from utils.config import SUPPORTED_PROVIDERS, Config, _mask_key
    args = list(sys.argv[1:] if argv is None else argv) or ["list"]
    what, pid = args[0], (args[1].lower() if len(args) > 1 else "")
    if what in ("list", "test"):
        for p in order(Config.get_active_provider()):
            for n, _setting, key in slots(p):
                print(f"{SUPPORTED_PROVIDERS[p]['label']} key {n}: {_mask_key(key)}" + (f"  {_test_one(p, key)}" if what == "test" else ""))
        return 0
    if pid not in DEFAULT_ORDER or what not in ("add", "remove"):
        print("Use: list | test | add <provider> | remove <provider> <number>   providers: " + ", ".join(DEFAULT_ORDER))
        return 2
    if what == "add":
        key = getpass.getpass(f"Paste the {pid} key (it is not shown): ").strip()
        if not _KEY_RE.match(key) or "," in key:
            print("That does not look like one API key.")
            return 1
        updates = adding(pid, key)
        if not updates:
            print("That key is already saved, or there is no room for another.")
            return 1
    else:
        number = int(args[2]) if len(args) > 2 and args[2].isdigit() else 0
        updates = removing(pid, number) if number else {}
        if not updates:
            print("There is no key with that number.")
            return 1
    if not Config.set_many_keys(updates):
        print("I could not write the .env file.")
        return 1
    print("Saved. Restart Flexie, or press Save in its settings, to use the change.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
