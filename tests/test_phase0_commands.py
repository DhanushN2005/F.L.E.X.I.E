"""Flexie 3.0, phase 0: no part of a command is ignored, files get exactly the name and folder that was said, local files
open in the browser that was named, and a plain "open notepad" needs no model."""
import os
import types

import pytest

from core import leftover
from core.agent import gate
from core.features import open_with
from core.router import IntentRouter
from utils import browsers, file_names, known_folders
from utils.config import Config

ROUTER = IntentRouter()
KEYS = ("desktop", "downloads", "documents", "music", "pictures", "videos", "d drive", "c drive")


# ───────────── names and folders ─────────────
@pytest.mark.parametrize("text,name,folder", [
    ("save the file in download as Test5.html", "Test5.html", "downloads"),
    ("create a file named test5.html in downloads", "test5.html", "downloads"),
    ("save this as Notes.txt on desktop", "Notes.txt", "desktop"),
    ("create a file called shopping list with milk and eggs", "shopping list", ""),
    ("create a file notes.txt", "notes.txt", ""),
    ("create a file named music ideas.txt on my desktop", "music ideas.txt", "desktop"),
    ("write a file named report.final.md in the downloads folder", "report.final.md", "downloads"),
    ("create a file named diary in june.txt", "diary in june.txt", ""),
    ('create a file called "My Plan v1.2" in documents', "My Plan v1.2", "documents"),
    ("save this as soon as possible", "", ""),
    ("create a document about solar panels", "", ""),
    ("save the output as a text file in downloads", "", "downloads"),
    ("create a file about node.js", "", ""),
])
def test_name_and_folder(text, name, folder):
    got = file_names.wanted_name(text)[0]
    assert got == name
    assert file_names.wanted_folder(file_names.without_name(text, got), KEYS) == folder


@pytest.mark.parametrize("bad,good", [("con", "con_file"), ("aux.txt", "aux_file.txt"), ("a/b:c?.txt", "a-b-c-.txt"),
                                      ("x. ", "x"), ("...", "new_file")])
def test_forbidden_names_become_safe_ones(bad, good):
    assert file_names.safe_name(bad) == (good, True)
    assert file_names.safe_name("Plan 2026.txt") == ("Plan 2026.txt", False)


@pytest.fixture
def fm(tmp_path, monkeypatch):
    import engines.files as ef
    from utils.name_index import NameIndex
    dirs = {n.lower(): tmp_path / n for n in ("Desktop", "Documents", "Downloads", "Music")}
    for d in dirs.values():
        d.mkdir()
    monkeypatch.setattr(Config, "FOLDER_SHORTCUTS", {k: str(v) for k, v in dirs.items()})
    monkeypatch.setattr(Config, "USER_HOME", str(tmp_path))
    monkeypatch.setenv("FLEXIE_DATA_DIR", str(tmp_path / "data"))
    idx = NameIndex(roots=[str(tmp_path)])
    monkeypatch.setattr(ef, "get_shared_index", lambda: idx)
    m = ef.FileManager()
    idx.build()
    m.t = tmp_path
    return m


def _files(d):
    return sorted(p.name for p in d.iterdir())


def test_file_gets_exactly_the_name_and_place(fm):
    said = fm.create_document("save the file in download as Test5.html", "<p>hi</p>")
    assert _files(fm.t / "Downloads") == ["Test5.html"] and "Created" in said
    assert (fm.t / "Downloads/Test5.html").read_text() == "<p>hi</p>"
    fm.create_document("create a file named music ideas.txt on desktop", "x")
    assert _files(fm.t / "Desktop") == ["music ideas.txt"] and _files(fm.t / "Music") == []


def test_unnamed_file_has_no_forced_stamp(fm):
    fm.create_document("create a document about solar panels", "x")
    assert _files(fm.t / "Desktop") == ["solar_panels.txt"]


def test_same_content_is_reused(fm):
    fm.create_document("save this as a.txt in downloads", "one\ntwo")
    said = fm.create_document("save this as a.txt in downloads", "one\ntwo", on_exists=lambda p: pytest.fail("asked"))
    assert _files(fm.t / "Downloads") == ["a.txt"] and "already" in said


@pytest.mark.parametrize("answer,files,first", [("keep", ["a (2).txt", "a.txt"], "old"), ("replace", ["a.txt"], "new"),
                                                ("cancel", ["a.txt"], "old")])
def test_taken_name_asks(fm, answer, files, first):
    d = fm.t / "Downloads"
    (d / "a.txt").write_text("old")
    said = fm.create_document("save this as a.txt in downloads", "new", on_exists=lambda p: answer)
    assert _files(d) == files and (d / "a.txt").read_text() == first
    if answer == "replace":
        (copy,) = (fm.t / "data/replaced_files").iterdir()
        assert copy.read_text() == "old" and str(copy) in said


def test_replace_in_the_sentence_needs_no_question_and_nobody_answering_keeps_both(fm):
    d = fm.t / "Downloads"
    (d / "a.txt").write_text("old")
    fm.create_document("save this as a.txt in downloads", "new")
    assert _files(d) == ["a (2).txt", "a.txt"]
    fm.create_document("save this as a.txt in downloads and replace the old one", "newer")
    assert (d / "a.txt").read_text() == "newer"


def test_no_overwrite_when_the_backup_fails(fm, monkeypatch):
    d = fm.t / "Downloads"
    (d / "a.txt").write_text("old")
    monkeypatch.setattr(type(fm), "_backup", staticmethod(lambda p: ""))
    fm.create_document("overwrite a.txt, save this as a.txt in downloads", "new")
    assert (d / "a.txt").read_text() == "old" and len(_files(d)) == 2


def test_text_is_never_saved_as_a_fake_pdf(fm):
    said = fm.create_document("save this as report.pdf in downloads", "x")
    assert _files(fm.t / "Downloads") == ["report.txt"] and "not a real .pdf" in said


def test_scripts_are_opened_for_editing_never_run(fm, monkeypatch):
    opened = []
    monkeypatch.setattr(os, "startfile", lambda *a: opened.append(a), raising=False)
    fm.create_document("create a file named go.bat in downloads", "echo hi")
    assert opened and opened[0][1:] == ("edit",)


def test_absolute_path_with_a_file_name(fm):
    target = fm.t / "work"
    fm.create_document(f"create a file at {target}\\a.txt", "x")
    assert (target / "a.txt").is_file()


def test_protected_names_are_refused_before_any_folder_is_made(fm):
    said = fm.create_document(f"create a file at {fm.t}\\new\\.env", "x")
    if "protected" in said:
        assert not (fm.t / "new").exists()
    assert not (fm.t / "new/.env").exists()


def test_save_file_keeps_html(fm):
    assert "'page.html'" in fm.save_file("x", "page.html")


def test_handler_keeps_capitals_and_asks_by_typing(fm, monkeypatch):
    from core import answer_box
    from core.handlers.files import handle_file_save
    (fm.t / "Downloads/My Notes.txt").write_text("old")
    monkeypatch.setattr(answer_box, "listen_or_type", lambda *a, **k: "keep both")
    said = []
    ctx = types.SimpleNamespace(last_response="the answer", last_query=None, last_path=None, update=lambda **k: None)
    orch = types.SimpleNamespace(files=fm, ctx=ctx, voice=None, speak=said.append,
                                 _raw_command="Save this as My Notes.txt in Downloads")
    handle_file_save(orch, "save this as my notes.txt in downloads")
    assert _files(fm.t / "Downloads") == ["My Notes (2).txt", "My Notes.txt"] and "keep both" in said[0]


def test_known_folders_ask_windows_only_for_the_real_profile(monkeypatch, tmp_path):
    fake = {"profile": r"C:\Users\Sam", "desktop": r"D:\OneDrive\Desktop"}
    monkeypatch.setattr(known_folders, "_ask_windows", fake.get)
    assert known_folders.folder("desktop", r"C:\Users\Sam") == r"D:\OneDrive\Desktop"
    assert known_folders.folder("downloads", r"C:\Users\Sam") == os.path.join(r"C:\Users\Sam", "Downloads")
    assert known_folders.folder("desktop", str(tmp_path)) == str(tmp_path / "Desktop")


# ───────────── unread words ─────────────
@pytest.mark.parametrize("text,kind,rest", [
    ("rename a.txt to b.txt but show me first", "caution", "rename a.txt to b.txt"),
    ("rename a.txt to b.txt, ask me before you do it", "caution", "rename a.txt to b.txt"),
    ("show me first then rename a.txt to b.txt", "caution", "rename a.txt to b.txt"),
    ("close all apps except chrome", "exception", "close all apps"),
    ("shut down the pc when the download finishes", "condition", "shut down the pc"),
    ("lock the screen if i am away", "condition", "lock the screen"),
    ("rename every file in downloads", "each", None),
])
def test_unread_words_are_found(text, kind, rest):
    left = leftover.find(text, ROUTER.route(text)[0])
    assert left and left.kind == kind and (rest is None or left.rest == rest)


@pytest.mark.parametrize("text", [
    "open notepad", "open preview", "rename a.txt to b.txt", "play if i were a boy", "play until i found you",
    "create a file about what happens if the sun dies", "open chrome and search for what if i sleep less",
    "remind me after 10 min to call mom", "run routine work mode every weekday at 9", "set volume to 40",
    'rename "ask me first.txt" to b.txt', "create a file named if the rain stops.txt", "take a note ask me first",
])
def test_normal_sentences_have_no_unread_words(text):
    assert leftover.find(text, ROUTER.route(text)[0]) is None


def _gate(text):
    i, c = ROUTER.route(text)
    return gate.should_use_agent(text, i, c, False, 0, "user", mode="on")


def test_gate(monkeypatch):
    monkeypatch.setattr(gate, "llm_available", lambda: True)
    assert _gate("rename a.txt to b.txt but show me first")[0]
    assert not _gate("rename a.txt to b.txt")[0]
    for t in ("open notepad", "please open chrome", "launch the calculator app for me"):
        assert not _gate(t)[0], t
    assert _gate("open my thesis draft")[0] and _gate("open notepad and type hello")[0]


class _Ctl:
    def __init__(self):
        self.calls, self._force_confirm_next = [], False

    def execute(self, cmd, **kw):
        self.calls.append((cmd, self._force_confirm_next))
        self._force_confirm_next = False
        return "awaiting_confirmation"


@pytest.mark.parametrize("text,ran", [("rename a.txt to b.txt but show me first", [("rename a.txt to b.txt", True)]),
                                      ("shut down the pc when the download finishes", [("shut down the pc", True)]),
                                      ("close all apps except chrome", [])])
def test_without_a_planner_nothing_runs_before_a_yes(text, ran):
    import logging

    from core.orchestrator import FlexieOrchestrator as O
    said = []
    orch = types.SimpleNamespace(logger=logging.getLogger("t"), controller=_Ctl(), speak=lambda t, **k: said.append(t))
    left = O._leftover(orch, "Hey Flexie, " + text, ROUTER.route(text)[0])
    status = O._handle_leftover(orch, left, False, False, "user", 0)
    assert orch.controller.calls == ran and said and status == ("awaiting_confirmation" if ran else "blocked")


def test_agent_changes_wait_for_a_yes_when_asked_to(monkeypatch):
    from core.agent.tools import build_tools
    ctl = _Ctl()
    orch = types.SimpleNamespace(controller=ctl, _resolve_route=lambda c: ("file_rename", 0.95, False), agent_ask_first=True)
    build_tools()["run_command"].fn(orch, {"command": "rename a.txt to b.txt"})
    assert ctl.calls == [("rename a.txt to b.txt", True)]
    orch.agent_ask_first = False
    build_tools()["run_command"].fn(orch, {"command": "rename a.txt to b.txt"})
    assert ctl.calls[-1][1] is False


# ───────────── open with ─────────────
@pytest.mark.parametrize("text,intent", [
    ("open test5.html in edge", "file_open_with"), ("open the html in edge", "file_open_with"),
    ("show report.pdf from downloads in google chrome", "file_open_with"), ("open youtube.com in chrome", None),
    ("open gmail in edge", None), ("open chrome", None), ("open run.bat in edge", None),
])
def test_open_with_routing(text, intent):
    got = ROUTER.route(text)[0]
    assert got == intent if intent else got != "file_open_with"


@pytest.fixture
def opener(fm, monkeypatch):
    launched = []
    monkeypatch.setattr(browsers, "open_file", lambda p, b: launched.append((os.path.basename(p), b)) or b != "brave")
    said = []
    ctx = types.SimpleNamespace(active_document=None, last_path=None, update=lambda **k: None)
    voice = types.SimpleNamespace(confirm=lambda q: False)
    orch = types.SimpleNamespace(files=fm, ctx=ctx, voice=voice, speak=said.append)
    return orch, launched, said


def test_open_with_named_missing_and_last_made(fm, opener):
    orch, launched, said = opener
    fm.create_document("save this as test5.html in downloads", "<p>x</p>")
    assert open_with.handle(orch, "open test5.html in edge") and open_with.handle(orch, "open the html in firefox")
    assert launched == [("test5.html", "edge"), ("test5.html", "firefox")]
    open_with.handle(orch, "open nothere.html in edge")
    assert "couldn't find" in said[-1] and len(launched) == 2
    open_with.handle(orch, "open test5.html in brave")
    assert "isn't available" in said[-1]


def test_browser_gets_a_file_address_and_no_shell(monkeypatch, tmp_path):
    page = tmp_path / "a b.html"
    page.write_text("x")
    calls = []
    monkeypatch.setattr(browsers, "find", lambda n: r"C:\edge\msedge.exe")
    monkeypatch.setattr(browsers.subprocess, "Popen", lambda a, **k: calls.append((a, k)))
    assert browsers.open_file(str(page), "Edge")
    (args, kw), = calls
    assert args[0].endswith("msedge.exe") and args[1].startswith("file:///") and "a%20b.html" in args[1] and "shell" not in kw


# ───────────── not a keyword list: any wording, any language ─────────────
@pytest.mark.parametrize("text", [
    "rename a.txt to b.txt aber zeig es mir zuerst", "rename a.txt to b.txt pehle mujhe dikhao",
    "rename a.txt to b.txt i wanna eyeball it beforehand", "delete old.txt provided sam already has a copy",
    "delete old.txt solange niemand es braucht", "save this as a.txt in downloads provided there is room",
    "create a file called shopping list with milk and eggs", "rename all my photos by date",
    "delete everything older than last week in downloads",
])
def test_any_unexplained_words_go_to_the_model(text, monkeypatch):
    monkeypatch.setattr(gate, "llm_available", lambda: True)
    intent = text.split()[0].replace("rename", "file_rename").replace("delete", "file_delete").replace("save", "file_save") \
        .replace("create", "file_save")
    assert leftover.unread(text, intent)
    assert gate.should_use_agent(text, intent, 0.95, False, 0, "user", mode="on")[0]


@pytest.mark.parametrize("text,intent", [
    ("rename a.txt to b.txt", "file_rename"), ("please rename the file my plan.txt to Final Plan.txt", "file_rename"),
    ("rename todo.txt to tasks", "file_rename"), ("delete the file report.txt", "file_delete"),
    ("delete old.txt from downloads please", "file_delete"), ("save this as photo facts.txt in downloads", "file_save"),
    ("create a file named calc.py on my desktop", "file_save"), ("create a document about solar panels", "file_save"),
    ("save this as notes.txt in downloads and replace the old one", "file_save"), ("shut down the pc in 30 minutes", "power"),
    ("lock the screen", "power"), ("cancel shutdown", "power"), ('rename "ask me first.txt" to b.txt', "file_rename"),
])
def test_fully_explained_commands_stay_instant(text, intent):
    assert not leftover.unread(text, intent)


def test_without_a_model_unexplained_words_on_a_risky_command_ask():
    left = leftover.check("rename a.txt to b.txt aber zeig es mir zuerst", "file_rename")
    assert left.kind == "unread" and "not done anything" in leftover.explain(left)
    assert leftover.check("rename a.txt to b.txt", "file_rename") is None


def test_the_model_can_ask_for_a_yes_itself():
    from core.agent.tools import build_tools
    ctl = _Ctl()
    orch = types.SimpleNamespace(controller=ctl, _resolve_route=lambda c: ("file_rename", 0.95, False))
    build_tools()["run_command"].fn(orch, {"command": "rename a.txt to b.txt", "ask_first": True})
    assert ctl.calls == [("rename a.txt to b.txt", True)]


# ───────────── a website or a search in the browser that was named ─────────────
@pytest.mark.parametrize("text,url,browser", [
    ("open youtube.com in edge", "https://youtube.com", "Microsoft Edge"),
    ("search for cats in edge", "https://www.google.com/search?q=cats", "Microsoft Edge"),
    ("search for black cats in firefox", "https://www.google.com/search?q=black+cats", "Firefox"),
    ("go to https://example.org/a?b=1 using microsoft edge please", "https://example.org/a?b=1", "Microsoft Edge"),
])
def test_web_in_the_named_browser(text, url, browser, opener, monkeypatch):
    orch, _launched, said = opener
    got = []
    monkeypatch.setattr(browsers, "open_url", lambda u, b: got.append((u, b)) or True)
    assert ROUTER.route(text)[0] == "web_open_with"
    assert open_with.handle_web(orch, text) and got == [(url, browser)] and browser in said[-1]


def test_a_private_address_from_the_model_is_refused(opener, monkeypatch):
    from core.security.ssrf import model_origin
    orch, _launched, said = opener
    monkeypatch.setattr(browsers, "open_url", lambda u, b: pytest.fail("opened"))
    with model_origin("look at this page"):
        assert open_with.handle_web(orch, "open http://127.0.0.1:8080/admin in edge")
    assert "didn't open" in said[-1]


def test_a_local_file_in_edge_is_still_a_file():
    assert ROUTER.route("open test5.html in edge")[0] == "file_open_with"
    assert ROUTER.route("open readme.md in edge")[0] == "file_open_with"
    assert ROUTER.route("open the file you just made in edge")[0] == "file_open_with"


def test_and_then_does_not_leak_into_a_step():
    from core.workflow_parser import WorkflowParser
    assert WorkflowParser.parse_simple_workflow("mute and then open a.html in edge")[1] == ["mute", "open a.html in edge"]


def test_meeting_words_inside_another_wish_are_read_by_the_model(monkeypatch):
    monkeypatch.setattr(gate, "llm_available", lambda: True)
    assert gate.should_use_agent("silence please, i am in a meeting", "meeting_mode", 0.8, False, 0, "user", mode="on")[0]
    assert not gate.should_use_agent("start meeting mode", "meeting_mode", 0.8, False, 0, "user", mode="on")[0]


def test_a_new_data_folder_is_created(monkeypatch, tmp_path):
    from utils.paths import data_file
    monkeypatch.setenv("FLEXIE_DATA_DIR", str(tmp_path / "new"))
    assert os.path.isdir(os.path.dirname(data_file("a.db")))


@pytest.mark.parametrize("text,youtube", [("search for cats", True), ("search for cats in edge", False), ("search my files for tax", False),
                                          ("research solar panels", False), ("google cats and search images", False)])
def test_only_a_bare_search_follows_an_open_youtube(text, youtube):
    from core.controller import _BARE_SEARCH
    assert bool(_BARE_SEARCH.match(text)) is youtube
