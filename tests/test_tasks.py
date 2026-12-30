"""The task engine: linked steps with real results, proof, asking, resuming, triggers. No model, no network, no real desktop."""
import json
import os
import threading
import time
import types
import zipfile

import pytest

from core import tasks
from core.tasks import desk, plan, report, run, tools, triggers
from core.tasks.journal import Journal
from core.tasks.tools import Out
from utils import browsers
from utils.config import Config

BIG = ("open notepad and search for what is photo synthesis and who is nvidia ceo in chrome and get results and paste those in teh opened "
       "notepad and based on both give me report in html with proper formatted and save teh file in download as test5.html and delete teh "
       "notepad that used befor and ope teh htnl in edge")
BIG_PLAN = [
    {"id": "s1", "do": "notepad_open", "args": {}},
    {"id": "s2", "do": "web_answer", "args": {"question": "What is photosynthesis?"}},
    {"id": "s3", "do": "web_answer", "args": {"question": "Who is the CEO of Nvidia?"}},
    {"id": "s4", "do": "notepad_write", "args": {"notepad": "$s1", "text": "$s2\n\n$s3"}},
    {"id": "s5", "do": "make_report", "args": {"title": "Photosynthesis and Nvidia", "sources": "$s2\n\n$s3"}},
    {"id": "s6", "do": "save_file", "args": {"name": "test5.html", "folder": "download", "content": "$s5"}},
    {"id": "s7", "do": "notepad_close", "args": {"notepad": "s1"}},
    {"id": "s8", "do": "open_file", "args": {"file": "$s6.path", "browser": "edge"}},
]


@pytest.fixture
def pc(tmp_path, monkeypatch):
    """A fake PC: real files in a temp folder, everything else recorded."""
    import core.connectors_notes.websearch as ws
    from core.handlers import files as hf
    from engines.files import FileManager
    dirs = {n: tmp_path / n.capitalize() for n in ("desktop", "documents", "downloads", "pictures")}
    for d in dirs.values():
        d.mkdir()
    monkeypatch.setattr(Config, "FOLDER_SHORTCUTS", {k: str(v) for k, v in dirs.items()})
    monkeypatch.setattr(Config, "USER_HOME", str(tmp_path))
    monkeypatch.setenv("FLEXIE_DATA_DIR", str(tmp_path / "data"))
    did, said = [], []
    fake = desk.FakeDesk(lambda k, d="": did.append(k))
    monkeypatch.setattr(desk, "BACKEND", fake)
    monkeypatch.setattr(browsers, "open_file", lambda p, b: did.append(f"{b}:{os.path.basename(p)}") or True)
    monkeypatch.setattr(os, "startfile", lambda p, *a: did.append(f"start:{os.path.basename(p)}"), raising=False)
    monkeypatch.setattr(ws, "search", lambda q, n=5: [{"title": q, "url": "https://example.org/a", "snippet": f"Answer to {q}"}])
    monkeypatch.setattr(tools, "_page", lambda r: "")
    monkeypatch.setattr(tools.time if hasattr(tools, "time") else run.time, "sleep", lambda s: None)
    monkeypatch.setattr(hf, "_ask_replace_or_keep", lambda orch: lambda path: orch.answer)
    fm = FileManager()
    monkeypatch.setattr(fm, "resolve_item", lambda q, exact_only=False: next(
        ((str(p), []) for d in dirs.values() for p in d.rglob("*") if p.name.lower() == q.lower()), (None, [])))
    monkeypatch.setattr(fm, "delete_path", lambda p: (os.remove(p), did.append("recycle:" + os.path.basename(p)), "Moved it to the Recycle Bin.")[2])
    held, undo, replies = [], [], []

    def ask(prompt, **kw):
        if "You plan tasks" in kw.get("system_override", ""):
            return replies.pop(0) if replies else ""
        return "" if o.no_model else "Jensen Huang leads Nvidia. Plants turn light into sugar, which is a long enough text for a report body."
    o = types.SimpleNamespace(
        brain=types.SimpleNamespace(ask=ask), files=fm, no_model=False, answer="keep", speak=lambda t, **k: said.append(t), _barge_in=0,
        stop_event=threading.Event(), controller=types.SimpleNamespace(hold=held.append), push_undo=lambda label, fn: undo.append(fn),
        ctx=types.SimpleNamespace(update=lambda **k: None, last_response=""), cmd_queue=types.SimpleNamespace(put=lambda c: did.append(c)))
    return types.SimpleNamespace(orch=o, dirs=dirs, did=did, said=said, desk=fake, held=held, undo=undo, replies=replies)


def _plan(goal, *steps, **top):
    p, why = plan.parse(goal, json.dumps({"steps": list(steps), **top}))
    assert p is not None, why
    return p


def _step(n, do, extra=None, /, **args):
    return {"id": f"s{n}", "do": do, "args": args, **(extra or {})}


# ───────────── the user's own command ─────────────
def test_the_big_command(pc):
    pc.replies.append(json.dumps({"steps": BIG_PLAN}))
    assert tasks.handle(pc.orch, BIG)
    page = (pc.dirs["downloads"] / "test5.html").read_text(encoding="utf-8")
    assert page.startswith("<!DOCTYPE html>") and "Jensen Huang" in page and "https://example.org/a" in page
    assert pc.did == ["notepad.open", "notepad.write", "notepad.close", "edge:test5.html"] and pc.desk.docs == {}
    assert "saved test5.html in Downloads" in pc.said[-1] and "closed Notepad" in pc.said[-1] and "Microsoft Edge" in pc.said[-1]


def test_the_notepad_stays_when_the_user_typed_in_it_and_the_rest_is_done(pc, monkeypatch):
    real = tools.TOOLS["save_file"].fn

    def typed_meanwhile(ctx, a):
        pc.desk.docs[101] += "\nmy own note"
        return real(ctx, a)
    monkeypatch.setitem(tools.TOOLS, "save_file", tools.Tool("save_file", "", tools.TOOLS["save_file"].params, typed_meanwhile, "make"))
    r = run.Runner(pc.orch, _plan(BIG, *BIG_PLAN)).run()
    assert r.status == "partial" and "changed, so I left it open" in r.said
    assert "my own note" in pc.desk.docs[101] and "edge:test5.html" in pc.did


def test_a_failed_search_never_makes_an_empty_report_or_closes_anything(pc, monkeypatch):
    import core.connectors_notes.websearch as ws
    monkeypatch.setattr(ws, "search", lambda q, n=5: [])
    r = run.Runner(pc.orch, _plan(BIG, *BIG_PLAN)).run()
    assert r.status == "partial" and "gave nothing" in r.said and "did not" in r.said
    assert not list(pc.dirs["downloads"].iterdir()) and pc.did == ["notepad.open"]


def test_without_a_model_the_report_is_made_from_the_found_text(pc):
    pc.orch.no_model = True
    assert run.Runner(pc.orch, _plan(BIG, *BIG_PLAN)).run().status == "done"
    assert "Answer to What is photosynthesis?" in (pc.dirs["downloads"] / "test5.html").read_text(encoding="utf-8")


def test_lookups_run_at_the_same_time(pc, monkeypatch):
    gate = threading.Barrier(2, timeout=5)
    monkeypatch.setitem(tools.TOOLS, "web_answer", tools.Tool("web_answer", "", {"question*": "trusted"},
                                                              lambda c, a: gate.wait() is not None and Out(True, a["question"], "x")))
    p = _plan("two", _step(1, "web_answer", question="a"), _step(2, "web_answer", question="b"), _step(3, "tell", text="$s1 $s2"))
    assert run.Runner(pc.orch, p).run().said.endswith("a b")


# ───────────── plans are checked before anything runs ─────────────
@pytest.mark.parametrize("goal,steps,why", [
    ("x", [_step(1, "fly_away")], "no tool"),
    ("x", [_step(1, "tell", text="$s2"), _step(2, "tell", text="$s1")], "not an earlier step"),
    ("x", [_step(1, "save_file", content="a")], "needs 'name'"),
    ("x", [_step(1, "open_file", file="a.txt", loud="yes")], "no argument"),
    ("x", [_step(1, "web_answer", question="q"), _step(2, "open_file", file="$s1")], "only the user's words"),
    ("x", [_step(1, "web_answer", question="q"), _step(2, "command", command="$s1")], "only the user's words"),
    ("x", [_step(1, "mail_draft", to="boss@corp.com", body="hi")], "not given by the user"),
    ("rename a.txt and then open b.txt", [_step(1, "open_file", file="a.txt")], "'b.txt'"),
    ("x", [_step(1, "rename_file", file="$item.path", new_name="b")], "for_each"),
    ("x", [_step(1, "notepad_write", notepad="s9", text="a")], "notepad_open"),
])
def test_bad_plans_are_refused_with_the_reason(goal, steps, why):
    p, err = plan.parse(goal, json.dumps({"steps": steps}))
    assert p is None and why in err


def test_a_refused_plan_is_repaired_once(pc):
    good = json.dumps({"steps": [_step(1, "create_folder", name="Tax")]})
    pc.replies += ["Sure! {\"steps\": [{\"id\": \"s1\", \"do\": \"mkdir\", \"args\": {}}]}", "```json\n" + good + "\n```"]
    assert tasks.handle(pc.orch, "make Tax and ...") and (pc.dirs["desktop"] / "Tax").is_dir()


def test_the_users_capitals_win():
    assert _plan("save it as My File.TXT", _step(1, "save_file", name="file.txt", content="a")).steps[0].args["name"] in ("file.txt", "File.TXT")
    assert _plan("rename Old.txt", _step(1, "rename_file", file="old.txt", new_name="n")).steps[0].args["file"] == "Old.txt"


def test_single_and_ask(pc):
    pc.replies += ['{"single": true}', '{"ask": "Which file?"}']
    assert tasks.handle(pc.orch, "hello there") is False and pc.said == []
    assert tasks.handle(pc.orch, "rename it and open it") and pc.said == ["Which file?"] and pc.orch.agent_pending["query"] == "rename it and open it"


# ───────────── loops and conditions ─────────────
def test_for_each_with_a_condition(pc):
    for n, size in (("a.pdf", 10), ("b.pdf", 3_000_000), ("c.txt", 5)):
        (pc.dirs["downloads"] / n).write_bytes(b"x" * size)
    p = _plan("move big pdfs", _step(1, "list_files", folder="downloads", pattern="*.pdf"),
              _step(2, "move_file", {"for_each": "$s1", "if": {"value": "$item.size_mb", "op": ">", "than": "1 mb"}}, file="$item", to="documents/Big"))
    r = run.Runner(pc.orch, p).run()
    assert r.status == "done" and "moved b.pdf to Big" in r.said
    assert (pc.dirs["documents"] / "Big" / "b.pdf").exists() and (pc.dirs["downloads"] / "a.pdf").exists()
    assert "Moved b.pdf back" in pc.undo[0]() and (pc.dirs["downloads"] / "b.pdf").exists()


@pytest.mark.parametrize("cond,ok", [
    ({"value": "$s1.count", "op": ">", "than": "1"}, True), ({"value": "$s1.count", "op": "=", "than": "0"}, False),
    ({"value": "$s1", "op": "contains", "than": "A.TXT"}, True), ({"value": "nothere.txt", "op": "missing"}, True),
    ({"value": "a.txt", "op": "exists"}, True),
])
def test_conditions(pc, cond, ok):
    for n in ("a.txt", "b.txt"):
        (pc.dirs["desktop"] / n).write_text("x")
    p = _plan("x", _step(1, "list_files", folder="desktop"), _step(2, "create_folder", {"if": cond}, name="Yes"))
    r = run.Runner(pc.orch, p).run()
    assert r.status == "done" and (pc.dirs["desktop"] / "Yes").is_dir() is ok


# ───────────── asking, stopping, resuming ─────────────
def test_nothing_changes_before_a_yes_and_the_yes_runs_exactly_what_was_shown(pc):
    (pc.dirs["desktop"] / "old.txt").write_text("x")
    p = _plan("rename but show me", _step(1, "rename_file", file="old.txt", new_name="new.txt"), _step(2, "open_file", file="$s1.path"))
    r = run.Runner(pc.orch, p, ask_first=True).run()
    assert r.status == "waiting" and "rename old.txt to new.txt" in r.said and (pc.dirs["desktop"] / "old.txt").exists() and pc.did == []
    m = pc.held[0].split()
    assert tasks.resume(pc.orch, int(m[2]), "deadbeef") is False and (pc.dirs["desktop"] / "old.txt").exists()
    assert tasks.resume(pc.orch, int(m[2])) is False                                    # no token: no approval
    assert tasks.resume(pc.orch, int(m[2]), m[4]) is True
    assert (pc.dirs["desktop"] / "new.txt").exists() and pc.did == ["start:new.txt"]
    assert tasks.resume(pc.orch, int(m[2]), m[4]) is None                                 # one yes works once


def test_deleting_always_asks_and_no_means_no(pc):
    (pc.dirs["desktop"] / "old.txt").write_text("x")
    run.Runner(pc.orch, _plan("x", _step(1, "create_folder", name="A"), _step(2, "delete_file", file="old.txt"))).run()
    assert (pc.dirs["desktop"] / "A").is_dir() and (pc.dirs["desktop"] / "old.txt").exists()
    assert tasks.cancelled(pc.held[0]) and Journal().load() is None


def test_stop_and_continue_without_repeating(pc):
    p = _plan("x", _step(1, "create_folder", name="A"), _step(2, "create_folder", name="B"))
    r = run.Runner(pc.orch, p)
    real = r._act

    def act(st):
        out = real(st)
        pc.orch.stop_event.set()
        return out
    r._act = act
    assert r.run().status == "stopped" and not (pc.dirs["desktop"] / "B").exists()
    pc.orch.stop_event.clear()
    os.rmdir(pc.dirs["desktop"] / "A")
    assert tasks.resume(pc.orch) is True
    assert (pc.dirs["desktop"] / "B").is_dir() and not (pc.dirs["desktop"] / "A").exists()          # step 1 was not done twice


def test_after_a_crash_an_uncertain_step_is_not_repeated(pc):
    (pc.dirs["desktop"] / "a.txt").write_text("x")
    p, j = _plan("x", _step(1, "move_file", file="a.txt", to="documents"), _step(2, "create_folder", name="B")), Journal()
    t = j.start(p)
    j.step(t, "s1", "busy")
    assert tasks.resume(pc.orch) is False
    assert "can't tell if it finished" in pc.said[-1] and (pc.dirs["desktop"] / "a.txt").exists() and (pc.dirs["desktop"] / "B").is_dir()


# ───────────── files ─────────────
@pytest.mark.parametrize("answer,goal,names,first", [
    ("keep", "x", {"a.txt", "a (2).txt"}, "old"), ("replace", "x", {"a.txt"}, "new"), ("cancel", "x", {"a.txt"}, "old"),
    ("keep", "save as a.txt and replace the old one", {"a.txt"}, "new")])
def test_a_taken_name(pc, answer, goal, names, first):
    (pc.dirs["downloads"] / "a.txt").write_text("old")
    pc.orch.answer = answer
    run.Runner(pc.orch, _plan(goal, _step(1, "save_file", name="a.txt", folder="downloads", content="new"))).run()
    assert {p.name for p in pc.dirs["downloads"].iterdir()} == names and (pc.dirs["downloads"] / "a.txt").read_text() == first


def test_zip_never_leaves_its_folder(pc):
    bad, ok = pc.dirs["downloads"] / "bad.zip", pc.dirs["downloads"] / "ok.zip"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("../../evil.txt", "x")
    with zipfile.ZipFile(ok, "w") as z:
        z.writestr("in/a.txt", "x")
    ctx = run.Ctx(pc.orch)
    assert "outside" in tools.unzip(ctx, {"file": "bad.zip"}).said and tools.unzip(ctx, {"file": "ok.zip"}).ok
    assert (pc.dirs["downloads"] / "ok" / "in" / "a.txt").exists() and not list(pc.dirs["downloads"].parent.rglob("evil.txt"))


def test_folder_path_cannot_climb_out(pc):
    assert tools.folder_path("downloads/Work") == str(pc.dirs["downloads"] / "Work") and tools.folder_path("downloads/../../x") == ""


def test_report_escapes_web_text():
    page = report.page("A <b>", "## Hi\n- one **two**\n- <script>alert(1)</script>\n\n| a | b |\n|---|---|\n| 1 | 2 |",
                       [{"title": "<x>", "url": "https://e.org/?a=\"b"}, {"title": "bad", "url": "javascript:alert(1)"}])
    assert "<script" not in page and "javascript:" not in page and "<strong>two</strong>" in page and "<td>1</td>" in page and "A &lt;b&gt;" in page


# ───────────── later: times, files, phrases ─────────────
@pytest.mark.parametrize("start,bad", [({"at": "25:00"}, True), ({"at": "18:00", "every": "monday"}, False), ({}, True), ({"in_minutes": "soon"}, True),
                                       ({"in_minutes": 10}, False), ({"in_minutes": 10, "at": "18:00"}, True), ({"phrase": "standup"}, False)])
def test_trigger_check(pc, start, bad):
    assert bool(triggers.check(start)) is bad


def test_a_file_trigger_waits_for_the_download_to_finish_and_survives_a_restart(pc, monkeypatch):
    monkeypatch.setattr(triggers, "begin", lambda o: None)
    p = _plan("when the zip arrives unpack it", _step(1, "unzip", file="$item.path"), start={"file_in": "downloads", "pattern": "*.zip"})
    assert "When a new *.zip arrives" in triggers.add(pc.orch, p)
    assert triggers.tick(pc.orch) == []
    z = pc.dirs["downloads"] / "x.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("a.txt", "x")
    assert triggers.tick(pc.orch) == [] and triggers.tick(pc.orch) == [1] and pc.did[-1] == "run saved task 1" and pc.did[-1].source == "schedule"
    assert triggers.run_saved(pc.orch, 1) and (pc.dirs["downloads"] / "x" / "a.txt").exists()
    assert triggers.tick(pc.orch) == [] and "1:" in triggers.listing() and triggers.cancel(1) == 1


def test_times(pc, monkeypatch):
    monkeypatch.setattr(triggers, "begin", lambda o: None)
    step = _step(1, "create_folder", name="T")
    triggers.add(pc.orch, _plan("a", step, start={"in_minutes": 5}))
    triggers.add(pc.orch, _plan("b", step, start={"at": "09:00", "every": "weekday"}))
    now = time.time()
    assert 1 not in triggers.tick(pc.orch, now + 240) and 1 in triggers.tick(pc.orch, now + 301)
    assert triggers.run_saved(pc.orch, 1) and (pc.dirs["desktop"] / "T").is_dir() and [r["id"] for r in triggers.load()] == [2]
    assert time.localtime(triggers.load()[0]["next"])[3:5] == (9, 0) and time.localtime(triggers.load()[0]["next"])[6] < 5


def test_a_missed_time_is_told_not_run(pc, monkeypatch):
    monkeypatch.setattr(triggers, "begin", lambda o: None)
    triggers.add(pc.orch, _plan("a", _step(1, "create_folder", name="T"), start={"in_minutes": 5}))
    triggers.tick(pc.orch, time.time() + 9000)
    triggers.run_saved(pc.orch, 1)
    assert "did not do this" in pc.said[-1] and not (pc.dirs["desktop"] / "T").exists()


def test_phrase(pc, monkeypatch):
    monkeypatch.setattr(triggers, "begin", lambda o: None)
    triggers.add(pc.orch, _plan("a", _step(1, "create_folder", name="T"), start={"phrase": "Standup"}))
    assert triggers.by_phrase("standup!") == 1 and triggers.by_phrase("standup notes") is None


# ───────────── when the engine is used ─────────────
def test_wants(monkeypatch):
    assert tasks.wants("a", "compound") and tasks.wants("a", "leftover later: at 6 pm")
    assert not tasks.wants("rename a.txt to b.txt pehle dikhao", "leftover: words the exact command cannot explain")
    monkeypatch.setenv("FLEXIE_TASKS", "off")
    assert not tasks.wants("a", "compound")


def test_shadow_only_logs(pc, monkeypatch):
    monkeypatch.setenv("FLEXIE_TASKS", "shadow")
    pc.replies.append(json.dumps({"steps": [_step(1, "create_folder", name="T")]}))
    assert tasks.handle(pc.orch, "x") is False and not (pc.dirs["desktop"] / "T").exists() and pc.said == []


def test_controller_hold_confirm_and_cancel():
    from core.controller import FlexieController
    said, ran = [], []
    orch = types.SimpleNamespace(speak=lambda t, **k: said.append(t), memory=types.SimpleNamespace(), permission_system=None)
    ctl = FlexieController(orch, lambda c, *a, **k: ran.append(c) or "ok")
    ctl.hold("continue task 7 ok 0a0b0c0d")
    ctl.execute("confirm")
    assert ran == ["continue task 7 ok 0a0b0c0d"] and ctl.pending_confirmation is None
    ctl.hold("continue task 7 ok 0a0b0c0d")
    ctl.execute("cancel")
    assert len(ran) == 1 and "did not do the rest" in said[-1]


def test_a_risky_later_task_is_approved_when_it_is_set_up(pc, monkeypatch):
    monkeypatch.setattr(triggers, "begin", lambda o: None)
    (pc.dirs["desktop"] / "old.txt").write_text("x")
    pc.replies.append(json.dumps({"steps": [_step(1, "delete_file", file="old.txt")], "start": {"in_minutes": 5}}))
    assert tasks.handle(pc.orch, "in 5 minutes delete old.txt") and "Say 'confirm'" in pc.said[-1] and triggers.load() == []
    m = pc.held[0].split()
    assert tasks.resume(pc.orch, int(m[2]), m[4]) and len(triggers.load()) == 1
    triggers.tick(pc.orch, time.time() + 301)
    triggers.run_saved(pc.orch, 1)
    assert not (pc.dirs["desktop"] / "old.txt").exists()


def test_delete_inside_a_big_job_is_planned_first_and_still_asks_without_a_plan(monkeypatch):
    from core.controller import FlexieController
    said, ran, plans = [], [], [True, False]
    orch = types.SimpleNamespace(speak=lambda t, **k: said.append(t), memory=types.SimpleNamespace(), permission_system=None)
    ctl = FlexieController(orch, lambda c, *a, **k: ran.append(c) or "ok")
    monkeypatch.setattr(tasks, "first", lambda o, c: plans.pop(0))
    assert ctl.execute("save a.txt and delete the file b.txt") == "executed" and ctl.pending_confirmation is None
    assert ctl.execute("save a.txt and delete the file b.txt") == "awaiting_confirmation" and ran == []


# ───────────── interactive mode joins, and a finished task can be kept ─────────────
def test_the_on_screen_part_gives_its_text_to_the_next_step(pc, monkeypatch):
    from core.agent import loop
    from core.ui import mode as ui_mode
    p = _plan("read the open page and save it", _step(1, "on_screen", do="read the order number on this page"),
              _step(2, "save_file", name="order.txt", folder="desktop", content="$s1"))
    assert "needs interactive mode" in run.Runner(pc.orch, p).run().said
    monkeypatch.setattr(ui_mode, "active", lambda o: True)

    def loop_run(orch, text, tools=None, **k):
        assert "plan_task" not in tools
        orch._agent_capture.append("Order 4711")
        return loop.AgentResult(True, "final")
    monkeypatch.setattr(loop, "run", loop_run)
    assert run.Runner(pc.orch, p).run().status == "done"
    assert (pc.dirs["desktop"] / "order.txt").read_text() == "Order 4711"


def test_the_planner_hears_about_the_screen_only_in_interactive_mode(pc, monkeypatch):
    from core.ui import mode as ui_mode
    seen = []

    def ask(orch, prompt, system, tokens):
        seen.append("on_screen" in system)
        return '{"single": true}'
    plan.make(pc.orch, "x", ask=ask)
    monkeypatch.setattr(ui_mode, "active", lambda o: True)
    plan.make(pc.orch, "x", ask=ask)
    assert seen == [False, True]


def test_a_finished_task_is_kept_and_runs_again_without_a_model(pc, monkeypatch):
    monkeypatch.setattr(triggers, "begin", lambda o: None)
    assert "no finished task" in triggers.keep(pc.orch, "morning")
    run.Runner(pc.orch, _plan("make A", _step(1, "create_folder", name="A"))).run()
    os.rmdir(pc.dirs["desktop"] / "A")
    assert "Saved" in triggers.keep(pc.orch, "Morning setup") and "taken" in triggers.keep(pc.orch, "morning setup")
    triggers.run_saved(pc.orch, triggers.by_phrase("run my morning setup"))
    assert (pc.dirs["desktop"] / "A").is_dir() and triggers.by_phrase("morning setup") is not None


# ───────────── found by the live runs ─────────────
@pytest.fixture
def routed(pc):
    from core.router import IntentRouter
    r = IntentRouter()
    pc.orch._resolve_route = lambda t: (*r.route(t)[:2], False)
    return pc


@pytest.mark.parametrize("said,start,rest", [
    ("open notepad in 10 minutes", {"in_minutes": 10}, "open notepad"),
    ("after 5 minutes mute the pc", {"in_minutes": 5}, "mute the pc"),
    ("in half an hour open chrome", {"in_minutes": 30}, "open chrome"),
    ("every monday at 9 open todo.txt", {"at": "09:00", "every": "monday"}, "open todo.txt"),
    ("open spotify at 6:30 pm", {"at": "18:30", "every": "once"}, "open spotify"),
    ("mute at 12 am every day", {"at": "00:00", "every": "day"}, "mute"),
    ("meet me at 9", None, "meet me at 9"), ("look at 3 pictures", None, "look at 3 pictures")])
def test_plain_times_are_read_without_a_model(said, start, rest):
    assert triggers.read_when(said) == (start, rest)


def test_an_exact_command_with_a_time_needs_no_model(routed, monkeypatch):
    monkeypatch.setattr(triggers, "begin", lambda o: None)
    assert tasks.handle(routed.orch, "open notepad in 10 minutes") and "10 minutes" in routed.said[-1]
    assert triggers.load()[0]["plan"] and routed.replies == []
    assert tasks.direct(routed.orch, "open notepad in 10 minutes und sag mir bescheid") is None      # a part nobody read: the model
    p = tasks.direct(routed.orch, "rename old.txt to new.txt but show me first")
    assert p.steps[0].args == {"command": "rename old.txt to new.txt"} and p.steps[0].ask_first


def test_a_guessed_folder_is_not_the_end_of_the_search(pc):
    (pc.dirs["desktop"] / "notes.txt").write_text("milk", encoding="utf-8")
    p = _plan("read notes.txt", _step(1, "read_file", name="notes.txt", folder="documents"))
    assert run.Runner(pc.orch, p).run().status == "done"
    p = _plan("read notes.txt from documents", _step(1, "read_file", name="notes.txt", folder="documents"))
    assert run.Runner(pc.orch, p).run().status == "failed"                      # the user named that folder: no other file


def test_the_model_is_told_where_the_files_are(pc):
    (pc.dirs["desktop"] / "notes.txt").write_text("milk")
    seen = []
    plan.make(pc.orch, "copy notes.txt to all.txt", ask=lambda o, prompt, s, t: seen.append(prompt) or '{"single":true}')
    assert "notes.txt is in Desktop; all.txt does not exist yet" in seen[0] and str(pc.dirs["desktop"]) not in seen[0]


def test_a_question_about_someone_else_is_refused():
    assert "Sam" in plan.parse(BIG, '{"ask":"What is Sam\'s email address?"}')[1]
    assert plan.parse("mail sam", '{"ask":"What is Sam\'s email address?"}')[0].kind == "ask"
    assert plan.parse("send the file", '{"ask":"Which file do you mean?"}')[0].kind == "ask"


def test_the_first_of_a_list_can_be_used(pc):
    (pc.dirs["downloads"] / "invoice.pdf").write_text("x")
    p = _plan("rename the latest pdf in downloads to newest.pdf", _step(1, "list_files", folder="downloads", pattern="*.pdf"),
              _step(2, "rename_file", file="$s1.items[0].path", new_name="newest.pdf"))
    assert run.Runner(pc.orch, p).run().status == "done" and (pc.dirs["downloads"] / "newest.pdf").exists()


def test_screenshot_under_a_name_and_no_false_done(pc):
    pc.orch.vision = types.SimpleNamespace(capture_screen=lambda p: open(p, "wb").write(b"png"))
    p = _plan("screenshot as shot.png", _step(1, "screenshot", name="shot.png", folder="desktop"), _step(2, "tell", text="Saved it."))
    assert "Saved it." in run.Runner(pc.orch, p).run().said and (pc.dirs["desktop"] / "shot.png").exists()
    pc.orch.vision = types.SimpleNamespace(capture_screen=lambda p: "ERROR")
    assert "Saved it." not in run.Runner(pc.orch, p).run().said


def test_two_parts_joined_with_it_are_two_parts():
    from core.plan_text import split_clauses
    assert len(split_clauses("translate notes.txt to hindi and save it as hindi.txt")) == 2
    assert len(split_clauses("convert 10 km to miles and paste it in notepad")) == 2
    assert len(split_clauses("write a script to sort and print the list")) == 1


def test_the_local_model_plans_only_on_the_graphics_card(pc, monkeypatch):
    from core.inference import ollama
    pc.orch.brain._ask_local_engine = lambda *a, **k: '{"single":true}'
    monkeypatch.setattr(ollama, "runs_on_gpu", lambda: False)
    assert plan.make(pc.orch, "x") == (None, "no model")
    monkeypatch.setattr(ollama, "runs_on_gpu", lambda: True)
    assert plan.make(pc.orch, "x")[0].kind == "single" and "on this PC" in pc.said[-1]


def test_a_second_question_and_numbers_split_too():
    from core.plan_text import split_clauses
    assert split_clauses("what time is it and what is 12 times 12") == ["what time is it", "what is 12 times 12"]
    assert split_clauses("set volume to 20 and open notepad") == ["set volume to 20", "open notepad"]
    assert len(split_clauses("tell mom when and where we meet")) == 1


def test_a_birth_year_is_enough_for_an_age():
    import datetime as dt

    from core.handlers.age import handle_age
    said = []
    o = types.SimpleNamespace(send_to_ui=lambda *a: None, speak=said.append, ctx=types.SimpleNamespace(update=lambda **k: None))
    handle_age(o, "how old am i if i was born in 2000")
    assert f"turn {dt.date.today().year - 2000} this year" in said[0]


def test_for_each_written_as_a_tool_is_explained():
    raw = '{"steps":[{"id":"s1","do":"list_files","args":{"folder":"downloads"}},{"id":"s2","do":"for_each","args":{}}]}'
    made, why = plan.parse("rename every photo in downloads", raw)
    assert made is None and "field of an ordinary step" in why and "$s1.items" in why


def test_an_unloaded_local_model_is_loaded_before_judging_its_speed(monkeypatch):
    import io

    from core.inference import ollama
    calls, vram = [], {"n": 0}

    def fake(req, timeout=None):
        url = req if isinstance(req, str) else req.full_url
        calls.append(url.rsplit("/", 1)[1])
        models = [{"size_vram": vram["n"]}] if "generate" in calls else []
        return io.BytesIO(json.dumps({"models": models}).encode())
    monkeypatch.setattr(ollama.urllib.request, "urlopen", fake)
    assert ollama.runs_on_gpu("http://x") is False and calls == ["ps", "generate", "ps"]      # on the processor
    calls.clear()
    vram["n"] = 5
    assert ollama.runs_on_gpu("http://x") is True


def test_a_list_where_one_file_belongs_means_each_of_them():
    raw = ('{"steps":[{"id":"s1","do":"list_files","args":{"folder":"downloads"}},'
           '{"id":"s2","do":"rename_file","args":{"file":"$s1.items","new_name":"holiday $item.n"}}]}')
    made, why = plan.parse("rename every photo in downloads to holiday 1, holiday 2", raw)
    assert made is not None, why
    assert made.steps[1].for_each == "$s1.items" and made.steps[1].args["file"] == "$item.path"


def test_search_still_answers_when_the_search_sites_refuse(monkeypatch):
    import requests

    import core.connectors_notes.websearch as ws

    def refuse(q, n):
        raise RuntimeError("429")
    page = types.SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"query": {"search": [
        {"title": "Light reaction", "snippet": "<span>Photosynthesis</span> &amp; light"}]}})
    monkeypatch.setattr(requests, "get", lambda *a, **k: page)
    monkeypatch.setattr(ws, "BACKENDS", [refuse, refuse, ws._wikipedia])
    assert ws.search("what is photosynthesis") == [{"title": "Light reaction", "url": "https://en.wikipedia.org/wiki/Light_reaction",
                                                    "snippet": "Photosynthesis & light"}]


def test_the_local_planner_is_asked_once_when_no_online_model_answers(monkeypatch):
    from core import tasks
    from core.agent import loop
    from core.inference import ollama
    asked = []
    monkeypatch.setattr(ollama, "ollama_available", lambda *a, **k: True)
    monkeypatch.setattr(ollama, "runs_on_gpu", lambda *a: True)
    monkeypatch.setattr(tasks, "handle", lambda o, g: asked.append(g) or setattr(o, "_planned", (g, time.monotonic())) or True)
    o = types.SimpleNamespace()
    assert loop._plan_on_this_pc(o, "when the download finishes unzip it") is True
    assert loop._plan_on_this_pc(o, "when the download finishes unzip it") is False and len(asked) == 1


def test_the_loop_hands_over_to_the_local_planner(monkeypatch):
    from core.agent import loop
    got = []
    monkeypatch.setattr(loop, "_slow_model_ok", lambda o: True)
    monkeypatch.setattr(loop, "SHORT_WAIT_SECONDS", 0.0)
    monkeypatch.setattr(loop, "_plan_on_this_pc", lambda o, t: got.append(t) or True)
    brain = types.SimpleNamespace(ask=lambda *a, **k: "")
    o = types.SimpleNamespace(brain=brain, speak=lambda *a, **k: None, send_to_ui=lambda *a: None, ctx=types.SimpleNamespace(last_response=""))
    out = loop.run(o, "when the download finishes unzip it", tools={}, brain=brain)
    assert got == ["when the download finishes unzip it"] and out.handled and out.status == "done"


def test_a_step_written_inside_for_each_is_understood_and_names_must_differ():
    raw = ('{"steps":[{"id":"s1","do":"list_files","args":{"folder":"downloads"}},{"id":"s2","do":"for_each","args":'
           '{"for_each":"$s1.items","if":{},"do":"rename_file","args":{"file":"$item.path","new_name":"%s"}}}]}')
    made, why = plan.parse("rename every photo in downloads", raw % "holiday $item.n")
    assert made is not None, why
    assert (made.steps[1].do, made.steps[1].for_each) == ("rename_file", "$s1.items")
    made, why = plan.parse("rename every photo in downloads", raw % "holiday 1")
    assert made is None and "same name" in why


def test_questions_the_planner_should_not_ask_are_refused():
    for q in ("one short question", "Do you want to set a reminder for 6 PM?", "Should I open it?"):
        made, why = plan.parse("make summary.html and remind me at 6 pm", json.dumps({"ask": q}))
        assert made is None and "plan it" in why
    made, _ = plan.parse("send it to sam", json.dumps({"ask": "Do you want the work address or the home address?"}))
    assert made.kind == "ask"


def test_step_fields_written_in_the_wrong_place_are_understood():
    raw = {"steps": [{"id": "s1", "do": "list_files", "args": {"folder": "desktop", "pattern": "*.txt"}},
                     {"id": "s2", "do": "delete_file", "args": {"file": "$item.path", "for_each": "$s1.items",
                                                                "if": {"value": "$item.name", "op": "!=", "than": "todo.txt"}}},
                     {"id": "s3", "do": "command", "command": "volume 10"}]}
    made, why = plan.parse("delete all txt files on desktop except todo.txt, volume 10", json.dumps(raw))
    assert made is not None, why
    assert made.steps[1].for_each == "$s1.items" and made.steps[1].when["than"] == "todo.txt"
    assert made.steps[2].args == {"command": "volume 10"}
    made, why = plan.parse("volume 10", '{"steps":[{"id":"s1","do":"command","args":{}}]}')
    assert made is None and "whole command in words" in why


def test_a_folder_the_job_made_and_a_folder_in_the_file_name(tmp_path, monkeypatch):
    from core.tasks import tools
    from core.tasks.run import Ctx
    desk, docs = tmp_path / "Desktop", tmp_path / "Documents"
    (docs / "Pack").mkdir(parents=True)
    desk.mkdir()
    (desk / "notes.txt").write_text("milk eggs bread\n", encoding="utf-8")
    monkeypatch.setattr(tools, "_shortcuts", lambda: {"desktop": str(desk), "documents": str(docs)})
    ctx = Ctx(types.SimpleNamespace(files=types.SimpleNamespace(resolve_item=lambda n: ("", []))), goal="copy notes.txt into Pack in documents")
    assert tools.folder_for(ctx, "Pack") == ""                              # not made by this job: unknown
    ctx.made.append(str(docs / "Pack"))
    assert tools.folder_for(ctx, "Pack") == str(docs / "Pack")
    assert tools.locate(ctx, "desktop/notes.txt", "documents")[0] == str(desk / "notes.txt")
    assert tools.read_file(ctx, {"name": "desktop/notes.txt"}).data["words"] == 3


def test_a_saved_password_is_the_password_itself():
    from core.tasks import tools
    from core.tasks.run import Ctx
    pw = tools.make_value(Ctx(None), {"what": "password", "length": "20"})
    assert pw.ok and len(pw.text) == 20 and " " not in pw.text and pw.text not in pw.said
    import uuid
    assert uuid.UUID(tools.make_value(Ctx(None), {"what": "uuid"}).text)
    assert not tools.make_value(Ctx(None), {"what": "password", "length": "2"}).ok


def test_loose_plans_are_read_the_only_way_they_can_mean():
    lst = {"id": "s1", "do": "list_files", "args": {"folder": "desktop", "pattern": "*.txt"}}

    def made(step, goal="delete all txt files on desktop except todo.txt"):
        return plan.parse(goal, json.dumps({"steps": [lst, {"id": "s2", **step}]}))
    p, why = made({"do": "delete_file", "args": {"file": "$item.path"}, "if": {"value": "$item.name", "op": "not equals", "than": "todo.txt"}})
    assert p is not None, why
    assert p.steps[1].for_each == "$s1.items" and p.steps[1].when["op"] == "!="
    p, why = made({"do": "copy_file", "args": {"file": "$s1.path", "to": "Pics"}}, "copy every text file into Pics")
    assert p is None and "only its first file" in why
    lst["args"]["order"] = "newest"
    assert made({"do": "copy_file", "args": {"file": "$s1.path", "to": "Pics"}}, "copy the newest text file into Pics")[0] is not None


def test_the_journal_never_stores_a_password(tmp_path):
    from core.tasks.journal import Journal
    from core.tasks.tools import Out
    j = Journal(str(tmp_path / "j.db"))
    n = j.start(plan.Plan("make a password", [plan.Step("s1", "make_value", {"what": "password"})]))
    j.step(n, "s1", "done", Out(True, "S3cretValue!", "made a password", {"secret": True}))
    assert b"S3cretValue!" not in b"".join(f.read_bytes() for f in tmp_path.iterdir())


def test_a_mass_delete_never_takes_a_file_the_user_named():
    lst = {"id": "s1", "do": "list_files", "args": {"folder": "desktop", "pattern": "*.txt"}}
    kill = {"id": "s2", "do": "delete_file", "for_each": "$s1.items", "args": {"file": "$item.path"}}
    goal = "borra todos los txt del escritorio menos todo.txt"            # no English "except" to find
    for extra in ([], [{"id": "s3", "do": "tell", "args": {"text": "All but todo.txt are gone."}}],
                  [{"id": "s3", "do": "rename_file", "args": {"file": "desktop/todo.txt", "new_name": "todo.txt"}}],
                  [{"id": "s3", "do": "open_file", "args": {"file": "todo.txt"}}]):
        made, why = plan.parse(goal, json.dumps({"steps": [lst, kill, *extra]}))
        assert made is None and "would delete 'todo.txt'" in why
    spared = {**kill, "if": {"value": "$item.name", "op": "!=", "than": "todo.txt"}}
    assert plan.parse(goal, json.dumps({"steps": [lst, spared]}))[0] is not None
    fresh = {"id": "s3", "do": "save_file", "args": {"name": "new.txt", "content": "hi"}}
    assert plan.parse("delete all txt files, then write hi in new.txt", json.dumps({"steps": [lst, kill, fresh]}))[0] is not None


def test_a_trigger_alone_tells_the_user():
    made, why = plan.parse("tell me when notes.txt changes", '{"start":{"file_changed":"notes.txt"}}')
    assert made is not None, why
    assert made.start == {"file_changed": "notes.txt"} and made.steps[0].do == "tell"
    assert plan.parse("at 6", '{"start":{"at":"18:00"}}')[0] is None


def test_steps_in_the_wrong_order_and_leftovers_of_an_earlier_request():
    made, why = plan.parse("report on the sun saved as sun.html", json.dumps({"steps": [
        {"id": "s1", "do": "save_file", "args": {"name": "sun.html", "content": "$s2"}},
        {"id": "s2", "do": "web_answer", "args": {"question": "the sun"}}]}))
    assert made is not None, why
    assert [s.id for s in made.steps] == ["s2", "s1"]
    row = {"id": "s1", "do": "save_file", "args": {"name": "pass.txt", "content": "count.txt"}}
    made, why = plan.parse("write the number in count.txt", json.dumps({"steps": [row]}), "save a password as pass.txt")
    assert made is None and "earlier request" in why


def test_a_refused_command_is_never_reported_as_done():
    from core.tasks import tools
    from core.tasks.run import Ctx
    orch = types.SimpleNamespace(_agent_capture=None)

    def refuse(_cmd):
        orch._agent_capture.append("I changed nothing.")
        orch._refused = True
    orch.controller = types.SimpleNamespace(run_approved=refuse)
    out = tools.command(Ctx(orch), {"command": "close all apps except chrome", "approved": True})
    assert not out.ok and "did not work" in out.said


def test_conditions_and_invented_values_do_not_hide_in_steps():
    for cmd in ("if file size is more than 5 mb, then delete it, else open it", "open report.pdf unless it is bigger than 5 mb"):
        made, why = plan.parse("open report.pdf unless it is bigger than 5 mb", json.dumps({"steps": [_step(1, "command", command=cmd)]}))
        assert made is None and '"if" field' in why
    assert plan.parse("open plan", json.dumps({"steps": [_step(1, "make_value", what="uuid")]}))[0] is None
    assert "$s1.words" in plan.parse("count", json.dumps({"steps": [_step(1, "make_value", what="number")]}))[1]


def test_show_me_first_holds_however_the_planner_was_reached(monkeypatch):
    from core import tasks
    from core.tasks import run as runner
    seen = []
    monkeypatch.setattr(tasks, "direct", lambda *a: plan.Plan("g", [plan.Step("s1", "tell", {"text": "x"})]))
    monkeypatch.setattr(runner, "Runner", lambda o, p, ask_first=False: seen.append(ask_first) or types.SimpleNamespace(
        run=lambda: types.SimpleNamespace(task=1, status="done", said="")))
    orch = types.SimpleNamespace(speak=lambda *_a, **_k: None)
    tasks.handle(orch, "organize my desktop but show me first")
    tasks.handle(orch, "organize my desktop")
    assert seen == [True, False]
