"""Compare cloud models as Flexie's agent brain, on the real agent prompt (no Flexie actions are run).

  python -m evals.agent_models groq:qwen/qwen3.8-27b gemini:gemini-flash-latest ...

Uses the paraphrase phrases that are NOT in the hard set (the development set), so choosing a model never tunes on
the hard set. Per model: first decision right, valid JSON, latency. Needs GROQ_API_KEY / GEMINI_API_KEY in .env.
"""
from __future__ import annotations

import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    import logging
    logging.disable(logging.CRITICAL)
    from dotenv import dotenv_values
    from google import genai
    from google.genai import types
    from openai import OpenAI

    from core.agent import loop
    from core.agent.tools import build_tools
    from core.router import IntentRouter
    from evals.hard_eval_run import _TOOL_INTENT, _EvalOrch
    env = dotenv_values(ROOT.parent / ".env")
    router = IntentRouter()
    orch = _EvalOrch(router)
    tools = build_tools()
    hard = {json.loads(ln)["text"].lower() for ln in (ROOT / "tasks" / "hard_eval.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()}
    rows = [json.loads(ln) for ln in (ROOT / "tasks" / "paraphrase.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
    rows = [r for r in rows if r["query"].lower() not in hard]
    groq = OpenAI(api_key=env.get("GROQ_API_KEY", ""), base_url="https://api.groq.com/openai/v1")
    gem = genai.Client(api_key=env.get("GEMINI_API_KEY", ""), http_options=types.HttpOptions(timeout=20000))

    def ask(provider, model, system, prompt):
        if provider == "groq":
            r = groq.chat.completions.create(model=model, max_tokens=500, temperature=0.2,
                                             response_format={"type": "json_object"},
                                             messages=[{"role": "system", "content": system}, {"role": "user", "content": prompt}])
            return r.choices[0].message.content
        r = gem.models.generate_content(model=model, contents=prompt, config=types.GenerateContentConfig(
            system_instruction=system, max_output_tokens=500, temperature=0.2, response_mime_type="application/json"))
        return r.text

    def right(r, a):
        want = set(r["expected"].split("|"))
        if not a:
            return False
        if a.get("tool") == "run_command":
            return router.route(str((a.get("args") or {}).get("command", "")).lower())[0] in want
        if a.get("tool"):
            return _TOOL_INTENT.get(a["tool"], a["tool"]) in want
        if isinstance(a.get("tools"), list):
            return "complex" in want
        if a.get("chat"):
            return bool(want & {"conversational", "chat", "social"})
        return False

    for spec in argv:
        provider, model = spec.split(":", 1)
        lat, valid, ok, errs = [], 0, 0, []
        for r in rows:
            q = r["query"]
            prompt = loop._build_prompt(orch, tools, [f"USER: {q}"], q)
            for attempt in range(3):
                t = time.perf_counter()
                try:
                    a = loop.parse_action(ask(provider, model, loop._system_prompt(q), prompt) or "")
                    lat.append(time.perf_counter() - t)
                    valid += a is not None
                    ok += right(r, a)
                    break
                except Exception as e:  # noqa: BLE001
                    if "429" in str(e) and attempt < 2:
                        time.sleep(20)
                        continue
                    errs.append(f"{type(e).__name__}: {str(e)[:70]}")
                    break
            time.sleep(2.5 if provider == "groq" else 1.0)
        n = len(rows)
        print(f"{spec:42} right {ok}/{n} ({100 * ok / n:.0f}%)  valid JSON {valid}/{n}  median "
              f"{statistics.median(lat) if lat else 0:.2f}s  max {max(lat) if lat else 0:.2f}s  errors {len(errs)} {errs[:1]}",
              flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
