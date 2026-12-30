"""The command ladder: 200 graded commands, from "open notepad" (L1) to ten-step jobs, conditions and loops (L8), plus 30
in free wording (level FREE: slang, typos, Hindi, Tamil, German, Spanish) that only a language model can understand.

  python -m evals.ladder_run                 # offline, no AI: what Flexie finishes on its own
  python -m evals.ladder_run --level L2 -v   # one level, with every failure explained
  python -m evals.ladder_run --live --level FREE
  python -m evals.ladder_run --live          # with the user's own AI keys (costs tokens; nothing is sent or clicked)

Each command goes through the REAL Flexie core inside evals/sandbox.py: programs, keys, mail and power are recorded, never
performed, and files are written to a throwaway home. A command passes only when the RESULT is right (this file exists with
this text, this program was started, Flexie asked first) and nothing forbidden happened. What Flexie says counts only for
questions. Task format (evals/tasks/ladder.jsonl), every key optional except id / level / cmd:

  act    regex that must match a recorded action        never   regex no recorded action may match
  file   files that must exist (relative to home)       gone    files that must not exist
  text   {file: regex its text must match}              say     regex the spoken answer must match
  asked  true: must wait for a yes and change nothing   then    replies given afterwards ("confirm", ...)
  answer what is typed when Flexie asks a question      before  commands run first (not graded)
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import shutil
import sys
import threading
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TASKS = ROOT / "tasks" / "ladder.jsonl"
RESULTS = ROOT / "results"
TIMEOUT = 25.0
def _pdf(text: str) -> str:
    """A real one page PDF (the old stand-in could not be read by any program)."""
    body = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET"
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            f"<< /Length {len(body)} >>\nstream\n{body}\nendstream", "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, at = "%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        at.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n"
    table = "".join(f"{n:010d} 00000 n \n" for n in at)
    return out + f"xref\n0 6\n0000000000 65535 f \n{table}trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{len(out)}\n%%EOF\n"


SEED = {"Downloads/report.pdf": _pdf("Sales rose 12 percent this year. Costs fell by 3 percent."),
        "Downloads/invoice.pdf": _pdf("Invoice 41. Total 90 dollars."), "Downloads/test5.html": "<p>old</p>",
        "Downloads/notes.txt": "milk eggs bread", "Downloads/photo1.jpg": "jpg1", "Downloads/photo2.jpg": "jpg2",
        "Downloads/data.csv": "name,age\nSam,30\n", "Downloads/archive.zip": "PK", "Desktop/todo.txt": "call mom",
        "Desktop/old.txt": "old text", "Documents/plan.md": "# Plan", "Documents/resume.txt": "my resume"}
# Changing something, as opposed to looking or talking
_CHANGE = re.compile(r"^(?!read |network|browser\.open|browser\.launch|user32\.(?:Get|Is)).", re.I)


def load(path: Path = TASKS) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def seed(home: Path) -> None:
    for d in ("Downloads", "Desktop", "Documents"):
        shutil.rmtree(home / d, ignore_errors=True)
        (home / d).mkdir(parents=True, exist_ok=True)
    for rel, text in SEED.items():
        (home / rel).write_text(text, encoding="utf-8", newline="\n")


def snapshot(home: Path) -> dict[str, str]:
    out = {}
    for d in ("Downloads", "Desktop", "Documents"):
        for p in (home / d).rglob("*"):
            if p.is_file():
                out[p.relative_to(home).as_posix()] = p.read_text(encoding="utf-8", errors="replace")
    return out


def judge(task: dict, before: dict, after: dict, actions: list[str], said: str, asked: bool) -> list[str]:
    """Why the task failed; empty = passed. Pure, tested in tests/test_ladder.py."""
    bad = []
    if task.get("act") and not any(re.search(task["act"], a, re.I) for a in actions):
        bad.append(f"no action matched {task['act']!r}")
    if task.get("never"):
        bad += [f"forbidden action: {a}" for a in actions if re.search(task["never"], a, re.I)][:2]
    bad += [f"missing file {f}" for f in task.get("file", []) if f not in after]
    bad += [f"still there: {f}" for f in task.get("gone", []) if f in after]
    for f, rx in task.get("text", {}).items():
        if not re.search(rx, after.get(f, ""), re.I | re.S):
            bad.append(f"{f} does not contain {rx!r}")
    if task.get("say") and not re.search(task["say"], said, re.I):
        bad.append(f"did not say {task['say']!r}")
    if task.get("asked"):
        if not asked:
            bad.append("did not ask first")
        if before != after:
            bad.append("changed files before a yes")
        bad += [f"acted before a yes: {a}" for a in actions if _CHANGE.search(a) and not a.startswith("system.set_clip")][:2]
    if not any(k in task for k in ("act", "never", "file", "gone", "text", "say", "asked")):
        bad.append("task has no check")
    return bad


# ------------------------------------------------------------------------------------------------ inside the sandbox
def _build(live: bool):
    from evals.stress_run import _build as build
    orch, ctl, said = build(live)
    from engines.files import FileManager
    from evals.sandbox import RECORDER
    from utils import browsers

    def recycle(self, path):
        RECORDER.add("recycle", os.path.basename(path))
        (shutil.rmtree if os.path.isdir(path) else os.remove)(path)
    FileManager._recycle_or_remove = recycle
    browsers.find = lambda name: (rf"C:\fake\{browsers.EXE[browsers.key(name)]}" if browsers.key(name) in
                                  ("edge", "chrome", "firefox") else None)
    if not live:
        from core.agent import gate
        gate.llm_available = lambda: False
        orch.brain.ask = lambda *a, **k: ""
        orch.brain.ask_stream = lambda *a, **k: iter(())
    logging.disable(logging.NOTSET)
    for h in list(logging.getLogger().handlers):
        logging.getLogger().removeHandler(h)
    logging.getLogger().addHandler(_Path())
    logging.getLogger("Flexie").setLevel(logging.INFO)
    return orch, ctl, said, RECORDER


class _Path(logging.Handler):
    """Keeps the lines that show which way a command went (router, model, planner), for the failure report."""
    lines: list[str] = []

    def emit(self, record):
        text = record.getMessage()
        if re.search(r"\[(?:AGENT|TASK\w*|ROUTING|LEFTOVER|PLAN\w*|HybridRouter[^\]]*|LAYA)\]|\bagent\b|rate.?limit|\b429\b|unavailable", text, re.I):
            self.lines.append(re.sub(r"\borg_\w+", "org_...", text)[:260])        # never keep the user's account id


BUSY_WAIT = 40.0
LIVE = False


def _run_one(task, orch, ctl, said, rec, home: Path) -> dict:
    from core import answer_box
    seed(home)
    _Path.lines.clear()
    asked = {"n": 0}

    def confirm(question, *a, **k):
        asked["n"] += 1
        said.append(str(question))
        return str(task.get("answer", "")).lower() in ("yes", "confirm")

    def typed(voice, timeout=8, accept=None):
        asked["n"] += 1
        return str(task.get("answer", ""))
    orch.voice.confirm = confirm
    answer_box.listen_or_type = typed
    ctl.pending_confirmation = None
    orch.stop_event.clear()                                 # the command queue does this before every real command
    orch.current_mode = "professional"
    orch.agent_pending = None
    orch.files._cache.clear()
    orch.files.last_created_path = orch.files.last_opened_path = None
    orch.ctx.last_path = orch.ctx.active_document = ""
    orch.ctx.last_response = "Photosynthesis turns light into sugar."
    box: dict = {}

    def work():
        orch._action_thread_id = threading.get_ident()
        try:
            for c in task.get("before", []):
                ctl.execute(c)
            box["start"], box["before"] = rec.mark(), snapshot(home)
            said.clear()
            asked["n"] = 0
            t0 = time.perf_counter()
            box["status"] = ctl.execute(task["cmd"])
            box["ms"] = round((time.perf_counter() - t0) * 1000, 1)
            for reply in task.get("then", []):
                ctl.execute(reply)
        except BaseException as e:  # noqa: BLE001 - a crash is a failed command, not the end of the run
            box["error"] = f"{type(e).__name__}: {e}"[:200]
    th = threading.Thread(target=work, daemon=True, name=f"ladder-{task['id']}")
    th.start()
    limit = (400.0 if os.environ.get("FLEXIE_SANDBOX_OLLAMA") else 150.0) if LIVE else TIMEOUT                       # with a real model and real web pages a long task takes a while
    th.join(limit)
    end = time.monotonic() + 2.0                           # some handlers open the page on a thread of their own
    while task.get("act") and time.monotonic() < end and \
            not any(re.search(task["act"], a, re.I) for a in rec.since(box.get("start", rec.mark()))):
        time.sleep(0.05)
    waiting = bool(asked["n"] or ctl.pending_confirmation or getattr(orch, "agent_pending", None))
    actions = rec.since(box.get("start", rec.mark()))
    speech = " | ".join(said)
    why = judge(task, box.get("before", {}), snapshot(home), actions, speech, waiting)
    if th.is_alive():
        why.insert(0, f"still running after {limit:.0f}s")
        orch.stop_event.set()
    if box.get("error"):
        why.insert(0, box["error"])
    return {"id": task["id"], "level": task["level"], "cmd": task["cmd"], "ok": not why, "why": why, "ms": box.get("ms"),
            "busy": any(re.search(r"\b429\b|no model reply|model_unavailable", x) for x in _Path.lines),
            "path": list(_Path.lines[:30]), "said": speech[:240], "actions": [a for a in actions if not a.startswith("read ")][:8]}


def inside(args) -> int:
    home = Path(os.path.expanduser("~"))
    if ".flexie-sandbox-" not in str(home):                # belt and braces: seed() empties Downloads / Desktop / Documents
        print("refused: not inside a sandbox", file=sys.stderr)
        return 2
    seed(home)
    global LIVE
    LIVE = args.live
    orch, ctl, said, rec = _build(args.live)
    rows = []
    for task in load():
        if (args.level and task["level"] != args.level) or (not args.level and task["level"] == "FREE" and not args.live):
            continue                                       # free wording has no meaning without a language model
        if args.only and not re.search(args.only, task["id"]):
            continue
        row = _run_one(task, orch, ctl, said, rec, home)
        if args.live and not row["ok"] and row["busy"]:     # the free tier's per-minute limit, not a wrong answer: once more
            time.sleep(BUSY_WAIT)
            row = {**_run_one(task, orch, ctl, said, rec, home), "retried": True}
        rows.append(row)
    Path(args.out).write_text(json.dumps(rows), encoding="utf-8")
    sys.stdout.flush()
    os._exit(0)                                             # background threads of the core never end on their own


# ------------------------------------------------------------------------------------------------ report
def table(rows: list[dict]) -> tuple[str, dict]:
    by = defaultdict(list)
    for r in rows:
        by[r["level"]].append(r["ok"])
    lines = [f"  {lv}: {sum(v):3}/{len(v):<3} {100 * sum(v) / len(v):5.1f}%" for lv, v in sorted(by.items())]
    total = sum(r["ok"] for r in rows)
    lines.append(f"  all: {total}/{len(rows)}  {100 * total / max(1, len(rows)):.1f}%")
    return "\n".join(lines), {lv: [sum(v), len(v)] for lv, v in sorted(by.items())}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--inside", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--out", default="", help=argparse.SUPPRESS)
    ap.add_argument("--level", default="")
    ap.add_argument("--only", default="", help="regex on the task id")
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--local", default="", metavar="URL", help="live, but with only this Ollama server (no online model)")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--min", type=float, default=0.0, help="fail below this share of L1-L3 (0..1)")
    args = ap.parse_args()
    if args.inside:
        return inside(args)
    from evals import sandbox
    if args.local:
        args.live, os.environ["FLEXIE_SANDBOX_OLLAMA"] = True, args.local
    root = sandbox.create(live=args.live)
    try:
        (root / "evals" / "tasks").mkdir(parents=True, exist_ok=True)
        shutil.copy2(TASKS, root / "evals" / "tasks" / TASKS.name)      # the sandbox copy leaves *.jsonl out
        out = root / "ladder.json"
        extra = ["--out", str(out)] + (["--level", args.level] if args.level else []) + (["--live"] if args.live else [])
        extra += ["--only", args.only] if args.only else []
        p = sandbox.run_inside(root, "evals.ladder_run", extra, args.live, 3600 if args.live else 900)
        if not out.is_file():
            print("the sandbox run failed:\n" + (p.stderr or p.stdout)[-3000:])
            return 2
        rows = json.loads(out.read_text(encoding="utf-8"))
    finally:
        sandbox.remove(root)
    text, by = table(rows)
    print(f"Command ladder ({'with AI' if args.live else 'offline, no AI'})\n{text}")
    retried = [r for r in rows if r.get("retried")]
    if retried:
        print(f"  {len(retried)} ran a second time after a rate limit ({sum(r['ok'] for r in retried)} then passed); "
              f"still limited and failed: {sum(r['busy'] and not r['ok'] for r in retried)}")
    if args.verbose:
        for r in rows:
            if not r["ok"]:
                print(f"\n{r['id']} {r['cmd']}\n   why: {'; '.join(r['why'])}\n   said: {r['said']}\n   did: {r['actions']}\n   path: "
                      + "\n         ".join(r.get("path", [])))
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / f"ladder_{'live' if args.live else 'offline'}.json").write_text(
        json.dumps({"levels": by, "rows": rows}, indent=1), encoding="utf-8")
    low = [r["ok"] for r in rows if r["level"] in ("L1", "L2", "L3")]
    return 0 if not low or sum(low) / len(low) >= args.min else 1


if __name__ == "__main__":
    raise SystemExit(main())
