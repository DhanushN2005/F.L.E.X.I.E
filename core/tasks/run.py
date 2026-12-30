"""Runs a checked plan: look-ups in parallel, everything that acts one at a time in the user's order, each result kept on disk.

A step counts as done only when its tool proved it. When one fails, steps that need it are skipped, nothing is closed or deleted
after a failure, and the user hears exactly what was and was not done.
"""
from __future__ import annotations

import logging
import re
import secrets
import threading
import time
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field

from core.tasks.journal import Journal
from core.tasks.plan import REF, Plan, Step
from core.tasks.tools import TOOLS, Out, Tool

logger = logging.getLogger("Flexie.Tasks")
PURE = frozenset({"web_answer", "write_text", "make_report"})     # depend on nothing but their arguments: may run early
NEEDS_CLEAN_RUN = frozenset({"notepad_close", "delete_file"})     # throw something away: only after everything before worked
LOOKUP_SECONDS, TOTAL_SECONDS, MAX_ITEMS = 90.0, 900.0, 200


@dataclass
class Ctx:
    orch: object
    results: dict = field(default_factory=dict)
    made: list = field(default_factory=list)
    undo: list = field(default_factory=list)
    goal: str = ""
    item: dict = field(default_factory=dict)      # the file that set off a trigger

    @property
    def sources(self) -> list[dict]:
        return [s for o in self.results.values() if o.ok for s in o.data.get("sources", [])]


@dataclass
class Report:
    status: str                       # done | partial | failed | waiting | stopped
    said: str
    task: int = 0


def _value(ctx: Ctx, sid: str, fact: str, item: dict | None) -> str:
    if sid == "item":
        return str((item or ctx.item).get(fact or "path", ""))
    out: Out = ctx.results[sid]
    return str(out.data.get(fact, "")) if fact else out.text


def fill(ctx: Ctx, args: dict, item: dict | None = None) -> dict:
    return {k: v if k == "notepad" else REF.sub(lambda m: _value(ctx, m[1], m[2] or "", item), v) for k, v in args.items()}


def holds(ctx: Ctx, cond: dict, item: dict | None = None) -> bool:
    if not cond:
        return True
    left = REF.sub(lambda m: _value(ctx, m[1], m[2] or "", item), cond["value"]).strip()
    right, op = REF.sub(lambda m: _value(ctx, m[1], m[2] or "", item), cond.get("than", "")).strip(), cond["op"]
    if op in ("exists", "missing"):
        from core.tasks.tools import locate
        return bool(left and locate(ctx, left)[0]) is (op == "exists")
    if op in ("contains", "not contains"):
        return (right.lower() in left.lower()) is (op == "contains")
    a, b = (re.search(r"-?\d+(?:\.\d+)?", x.replace(",", "")) for x in (left, right))
    if a and b and (op not in ("=", "!=") or left == a[0]):
        x, y = float(a[0]), float(b[0])
        return {">": x > y, "<": x < y, ">=": x >= y, "<=": x <= y, "=": x == y, "!=": x != y}[op]
    if op in ("=", "!="):
        return (left.lower() == right.lower()) is (op == "=")
    raise ValueError(f"I can't compare \"{left[:40]}\" with \"{right[:40]}\"")


def describe(step: Step, args: dict) -> str:
    bits = {"save_file": "save {name} in {folder}", "rename_file": "rename {file} to {new_name}", "move_file": "move {file} to {to}",
            "copy_file": "copy {file} to {to}", "delete_file": "move {file} to the Recycle Bin", "create_folder": "create the folder {name}",
            "open_file": "open {file}", "open_app": "open {name}", "command": "{command}", "mail_draft": "prepare an email to {to}",
            "notepad_open": "open Notepad", "notepad_write": "write into Notepad", "notepad_close": "close Notepad"}

    class _D(dict):
        def __missing__(self, k):
            return "the usual folder"
    short = {k: re.sub(r"^.*\\", "", v) if k in ("file", "name") else v for k, v in args.items()}
    return bits.get(step.do, step.do.replace("_", " ")).format_map(_D(short))


class Runner:
    def __init__(self, orch, plan: Plan, journal: Journal | None = None, task: int = 0, ask_first: bool = False):
        self.orch, self.plan, self.ctx = orch, plan, Ctx(orch, goal=plan.goal)
        self.journal = journal or Journal()
        self.task, self.ask_first = task, ask_first
        self.state: dict[str, str] = {s.id: "todo" for s in plan.steps}     # todo | busy | done | failed | skipped
        self.why: dict[str, str] = {}
        self.approved: set[str] = set()
        self.epoch = getattr(orch, "_barge_in", 0)
        self.spoken: set[str] = set()

    # ------------------------------------------------------------------------------------------ resume
    @classmethod
    def resume(cls, orch, saved: dict, journal: Journal, approved: bool) -> Runner:
        r = cls(orch, saved["plan"], journal, saved["id"])
        r.approved = set(saved["approved"]) if approved else set()
        for sid, (status, out) in saved["steps"].items():
            if status == "done" and out is not None:
                r.state[sid], r.ctx.results[sid] = "done", out
                if out.data.get("path") and TOOLS[r.step(sid).do].effect == "make":
                    r.ctx.made.append(out.data["path"])
            elif status == "skipped":
                r.state[sid] = "skipped"
            elif status == "busy":                          # it was in the middle of this one: did it happen?
                st = r.step(sid)
                tool = TOOLS[st.do]
                known = tool.effect == "read"
                if not known and tool.check and not st.for_each:
                    try:
                        known = tool.check(r.ctx, fill(r.ctx, st.args)) is not None        # its own check runs again inside the tool
                    except Exception:  # noqa: BLE001
                        known = False
                if not known:
                    r.state[sid] = "failed"
                    r.why[sid] = f"I was interrupted during \"{describe(st, st.args)}\" and can't tell if it finished, so I did not repeat it"
        return r

    def step(self, sid: str) -> Step:
        return next(s for s in self.plan.steps if s.id == sid)

    # ------------------------------------------------------------------------------------------ run
    def run(self) -> Report:
        self.task = self.task or self.journal.start(self.plan)
        self.journal.status(self.task, "running")
        end = time.monotonic() + TOTAL_SECONDS
        pool = ThreadPoolExecutor(3, thread_name_prefix="flexie-lookup")
        jobs: dict[Future, tuple[str, float]] = {}
        try:
            while True:
                if self._stopped():
                    self.journal.status(self.task, "stopped")
                    return Report("stopped", "Stopped. " + self._summary() + " Say 'continue the task' to go on.", self.task)
                if time.monotonic() > end:
                    break
                self._collect(jobs)
                for st in self.plan.steps:                                     # start every look-up that can run now
                    if st.do in PURE and not st.for_each and self.state[st.id] == "todo" and self._ready(st) == "yes":
                        self._mark(st, "busy")
                        jobs[pool.submit(self._call, st, None)] = (st.id, time.monotonic())
                nxt = next((s for s in self.plan.steps if self.state[s.id] == "todo" and not (s.do in PURE and not s.for_each)), None)
                ready = self._ready(nxt) if nxt else ""
                if ready == "yes":
                    asked = self._needs_yes(nxt)
                    if asked:
                        if jobs:                                               # let look-ups finish: the question shows their result
                            wait(list(jobs), timeout=LOOKUP_SECONDS)
                            self._collect(jobs)
                        return self._ask(nxt)
                    if self._act(nxt):
                        return Report("waiting", self._summary() + self._rest_hint(), self.task)
                    continue
                if ready == "never":
                    continue
                if not jobs:
                    if not any(v == "todo" for v in self.state.values()):
                        break
                    if not self._settle():
                        break
                    continue
                self._beat()
                wait(list(jobs), timeout=0.3, return_when=FIRST_COMPLETED)
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
        return self._finish()

    def _settle(self) -> bool:
        """Mark steps that can never run. False = nothing changed (would loop)."""
        changed = False
        for st in self.plan.steps:
            if self.state[st.id] == "todo" and self._ready(st) == "never":
                changed = True
        return changed

    def _collect(self, jobs: dict) -> None:
        for f, (sid, t0) in list(jobs.items()):
            if f.done():
                del jobs[f]
                self._record(self.step(sid), f.result())
            elif time.monotonic() - t0 > LOOKUP_SECONDS:
                del jobs[f]
                self._record(self.step(sid), Out(False, said="the look-up took too long"))

    def _ready(self, st: Step) -> str:
        """"yes", "wait", or "never" (and then the step is marked skipped with the reason)."""
        for d in st.refs():
            s = self.state.get(d, "failed")
            if s in ("todo", "busy"):
                return "wait"
            if s == "failed" or (s == "skipped" and d not in st.after):
                self._mark(st, "skipped", self.why.get(d) and f"it needed a step that did not work ({self.why[d]})" or "")
                return "never"
        if st.do in NEEDS_CLEAN_RUN or (st.do == "tell" and not st.refs()):      # "saved it on your desktop" must not be said if it wasn't
            before = self.plan.steps[:self.plan.steps.index(st)]
            if any(self.state[b.id] in ("todo", "busy") for b in before):
                return "wait"
            if any(self.state[b.id] == "failed" or (self.state[b.id] == "skipped" and self.why.get(b.id)) for b in before):
                self._mark(st, "skipped", "something before it did not work")
                return "never"
        if st.when and not (st.for_each and "$item" in str(st.when)):
            try:
                ok = holds(self.ctx, st.when)
            except ValueError as e:
                self._mark(st, "failed", str(e))
                return "never"
            if not ok:
                self._mark(st, "skipped")
                return "never"
        return "yes"

    def _mark(self, st: Step, state: str, why: str = "") -> None:
        self.state[st.id] = state
        if why:
            self.why[st.id] = why
        self.journal.step(self.task, st.id, state, self.ctx.results.get(st.id) if state == "done" else None)

    # ------------------------------------------------------------------------------------------ one step
    def _call(self, st: Step, item: dict | None) -> Out:
        tool: Tool = TOOLS[st.do]
        try:
            args = fill(self.ctx, st.args, item)
            if st.do == "command":
                args["approved"] = "yes" if st.id in self.approved else ""
            if self.plan.goal and st.do == "save_file" and _wants_replace(self.plan.goal):
                args["if_exists"] = "replace"
            out = tool.fn(self.ctx, args)
            if not out.ok and tool.name == "web_answer" and not self._stopped():      # only look-ups are repeated
                time.sleep(1.0)
                out = tool.fn(self.ctx, args)
            return out
        except Exception as e:  # noqa: BLE001
            logger.warning("[TASK] %s crashed: %s: %s", st.do, type(e).__name__, e)
            return Out(False, said=f"{st.do.replace('_', ' ')} failed ({type(e).__name__})")

    def _items(self, st: Step) -> list[dict]:
        rows = self.ctx.results[st.for_each[1:].split(".")[0]].data.get("items", [])
        return [{**r, "n": n} for n, r in enumerate(rows, 1)]

    def _act(self, st: Step) -> bool:
        """Run one step on this thread. True = it now waits for the user's own answer (an email draft...)."""
        self._mark(st, "busy")
        self._beat(st)
        if not st.for_each:
            out = self._call(st, None)
            self._record(st, out)
            return bool(out.data.get("waiting"))
        items = self._items(st)
        if len(items) > MAX_ITEMS:
            self._mark(st, "failed", f"{len(items)} files are too many for one go (limit {MAX_ITEMS})")
            return False
        good, bad, rows = [], [], []
        for item in items:
            if self._stopped():
                bad.append("stopped before the rest")
                break
            self._beat(st)
            try:
                if not holds(self.ctx, st.when if "$item" in str(st.when) else {}, item):
                    continue
            except ValueError as e:
                bad.append(str(e))
                continue
            out = self._call(st, item)
            (good if out.ok else bad).append(out)
            if out.ok:
                rows.append({**item, **{k: v for k, v in out.data.items() if isinstance(v, (str, int, float))}, "text": out.text[:8000]})
        said = _group(st, [o.said for o in good]) if good else "found no file that needed it"
        if bad:
            said += f"; {len(bad)} did not work: " + "; ".join((b.said if isinstance(b, Out) else b) for b in bad[:3])
        out = Out(not bad, "\n\n".join(r["text"] for r in rows if r["text"])[:60000], said, {"items": rows, "count": len(rows)},
                  any(o.tainted for o in good))
        self._record(st, out)
        return False

    def _record(self, st: Step, out: Out) -> None:
        self.ctx.results[st.id] = out
        logger.info("[TASK] %s %s: %s", st.id, "ok" if out.ok else "FAILED", out.said[:160])
        if out.ok:
            self._mark(st, "done")
        else:
            self._mark(st, "failed", out.said or "it did not work")
        for owner in self.plan.steps:                                    # a Notepad's text changed: keep that on disk too
            if owner.do == "notepad_open" and st.args.get("notepad") == owner.id and self.state[owner.id] == "done":
                self.journal.step(self.task, owner.id, "done", self.ctx.results[owner.id])
        self._ui(st, "ok" if out.ok else "failed")

    # ------------------------------------------------------------------------------------------ asking
    def _effect(self, st: Step) -> str:
        if st.do != "command":
            return TOOLS[st.do].effect
        try:
            from core.agent.catalogue import Effect, effect_of, needs_confirmation
            text = st.args["command"]
            intent = self.orch._resolve_route(text.lower())[0]
            gate = getattr(getattr(self.orch, "controller", None), "danger_gate", None)
            if needs_confirmation(intent) or (gate is not None and gate.detect(text)):
                return "danger"
            return "read" if effect_of(intent) == Effect.READ else "change"
        except Exception:  # noqa: BLE001
            return "change"

    def _needs_yes(self, st: Step) -> bool:
        if st.id in self.approved:
            return False
        effect = self._effect(st)
        return effect == "danger" or ((self.ask_first or st.ask_first) and effect != "read")

    def _lines(self, st: Step) -> list[str]:
        if not st.for_each:
            return [describe(st, fill(self.ctx, st.args))]
        items = [i for i in self._items(st)
                 if holds(self.ctx, st.when if "$item" in str(st.when) else {}, i)]
        rows = [describe(st, fill(self.ctx, st.args, i)) for i in items]
        return rows if len(rows) <= 8 else rows[:7] + [f"and {len(rows) - 7} more like these ({len(rows)} in all)"]

    def _ask(self, first: Step) -> Report:
        """One question for everything that can already be shown; one yes covers exactly those steps."""
        cover, lines = [], []
        for st in self.plan.steps[self.plan.steps.index(first):]:
            if self.state[st.id] != "todo" or self._effect(st) == "read":
                continue
            unknown = [d for d in st.refs() if self.state.get(d) != "done"]
            if unknown and (self._effect(st) == "danger" or st.for_each):
                break                                                     # cannot be shown yet: it gets its own question
            try:
                rows = self._lines(st) if not unknown else [describe(st, {k: REF.sub("the new file", v) for k, v in st.args.items()})]
            except ValueError as e:
                self._mark(st, "failed", str(e))
                continue
            if rows:
                lines += rows
            cover.append(st.id)
        if not lines:
            for sid in cover:
                self._mark(self.step(sid), "skipped")
            return self.run()
        hold(self.orch, self.journal, self.task, [*self.approved, *cover])
        done = self._summary()
        question = "I would now: " + "; ".join(lines) + ". Say 'confirm' to go on, or 'cancel'."
        return Report("waiting", (done + " " if done else "") + question, self.task)

    # ------------------------------------------------------------------------------------------ talking
    def _stopped(self) -> bool:
        ev = getattr(self.orch, "stop_event", None)
        return bool((ev is not None and ev.is_set() is True) or getattr(self.orch, "_barge_in", 0) != self.epoch)

    def _beat(self, st: Step | None = None) -> None:
        """Real progress: the 90 s watchdog must not kill a long task that is moving."""
        if threading.current_thread().name.startswith("flexie-lookup"):
            return
        try:
            self.orch.last_command_time = time.time()
            if st is not None:
                self._ui(st, "running")
        except Exception:  # noqa: BLE001
            pass

    def _ui(self, st: Step, state: str) -> None:
        try:
            from core import ui_events
            ui_events.step(self.orch, self.plan.steps.index(st) + 1, describe(st, {k: REF.sub("...", v)[:60] for k, v in st.args.items()}), state)
        except Exception:  # noqa: BLE001
            pass

    def _summary(self) -> str:
        used = {d for s in self.plan.steps for d in s.refs()}
        parts, tells = [], []
        for st in self.plan.steps:
            out = self.ctx.results.get(st.id)
            if self.state[st.id] != "done" or out is None or st.id in self.spoken:
                continue
            if out.data.get("tell") or (TOOLS[st.do].effect == "read" and st.id not in used and out.text and out.data.get("kind") != "html"):
                tells.append(out.said if out.data.get("tell") else out.text[:900])
            elif out.said and not (st.do == "command" and out.text):
                parts.append(out.said)
        text = "; ".join(dict.fromkeys(parts))
        return (text[0].upper() + text[1:] + "." if text else "") + ((" " if text else "") + " ".join(tells) if tells else "")

    def _rest_hint(self) -> str:
        left = sum(v == "todo" for v in self.state.values())
        return f" After that, say 'continue the task' for the last {left} step{'s' if left > 1 else ''}." if left else ""

    def _finish(self) -> Report:
        problems = [self.why[s.id] for s in self.plan.steps if self.state[s.id] == "failed" and self.why.get(s.id)]
        missed = [describe(s, {k: REF.sub("it", v) for k, v in s.args.items()}) for s in self.plan.steps
                  if self.state[s.id] == "skipped" and self.why.get(s.id)]
        late = [s for s in self.plan.steps if self.state[s.id] in ("todo", "busy")]
        done = any(v == "done" for v in self.state.values())
        status = "done" if not problems and not missed and not late else "partial" if done else "failed"
        said = self._summary()
        if status == "done" and not said:
            said = "Nothing needed doing: the condition was not met." if any(v == "skipped" for v in self.state.values()) else "Done."
        if problems:
            said += (" But " if said else "") + "; ".join(dict.fromkeys(problems)) + "."
        if missed:
            said += " So I did not " + "; ".join(missed) + "."
        if late:
            said += f" I ran out of time with {len(late)} step{'s' if len(late) > 1 else ''} left; say 'continue the task'."
        if self.plan.cannot:
            said += f" I can't do this part: {self.plan.cannot.rstrip('.')}."
        self.journal.status(self.task, "done" if status == "done" else "failed")
        self._remember()
        return Report(status, said.strip(), self.task)

    def _remember(self) -> None:
        texts = [o.text for s in self.plan.steps if (o := self.ctx.results.get(s.id)) and o.ok and o.text and o.data.get("kind") != "html"
                 and s.do in ("web_answer", "write_text", "read_file", "notepad_write")]
        try:
            if texts:
                self.orch.ctx.update(last_response=texts[-1][:6000])
            if self.ctx.undo and hasattr(self.orch, "push_undo"):
                steps = list(reversed(self.ctx.undo))
                self.orch.push_undo("the last task", lambda: " ".join(fn() for fn in steps))
        except Exception as e:  # noqa: BLE001
            logger.debug("remember: %s", e)


def hold(orch, journal: Journal, task: int, approved: list) -> None:
    """Wait for the user's yes to ``approved``. The random token makes that yes valid once, for this task only."""
    token = secrets.token_hex(4)
    journal.status(task, "waiting", token, approved)
    ctl = getattr(orch, "controller", None)
    if ctl is not None and hasattr(ctl, "hold"):
        ctl.hold(f"continue task {task} ok {token}")


def _wants_replace(goal: str) -> bool:
    from utils.file_names import says_replace
    return bool(says_replace(goal))


def _group(st: Step, said: list[str]) -> str:
    if len(said) <= 3:
        return "; ".join(said)
    verb = said[0].split(" ", 1)[0]
    return f"{verb} {len(said)} files ({said[0].split(' ', 1)[-1]}, ...)"
