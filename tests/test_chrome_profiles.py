"""Chrome profiles: matching a description to a profile, windows to profiles, and the voice commands."""
import json
import types

import pytest

from core.ui import chrome_profiles as cp

LOCAL_STATE = {"profile": {"info_cache": {
    "Default": {"name": "Person 1"},
    "Profile 2": {"name": "Dhanush(personal)", "shortcut_name": "Dhanush (Dhanush(personal))", "user_name": "d@gmail.com"},
    "Profile 48": {"name": "kce.ac.in", "shortcut_name": "NAVEEN RAJ K (kce.ac.in)", "user_name": "naveen@kce.ac.in"},
    "Profile 52": {"name": "kce.ac.in", "shortcut_name": "DHANUSH N (kce.ac.in)", "user_name": "dhanush@kce.ac.in"},
    "Profile 50": {"name": "Dhanu(Adya.ai)", "shortcut_name": "Dhanush (Dhanu(Adya.ai))", "user_name": "x@adya.ai"},
}}}


@pytest.fixture
def profiles(tmp_path):
    (tmp_path / "Local State").write_text(json.dumps(LOCAL_STATE), encoding="utf-8")
    return cp.load_profiles(str(tmp_path))


@pytest.mark.parametrize("query, folder", [
    ("adya", "Profile 50"), ("my personal chrome", "Profile 2"), ("naveen@kce.ac.in", "Profile 48"),
    ("profile 52", "Profile 52"), ("naveen kce", "Profile 48"),
])
def test_one_profile_matches(profiles, query, folder):
    assert [p.folder for p in cp.match(query, profiles)] == [folder]


def test_ambiguous_description_returns_all_candidates(profiles):
    assert {p.folder for p in cp.match("kce", profiles)} == {"Profile 48", "Profile 52"}
    assert cp.match("chrome", profiles) == []


def test_windows_are_attached_by_their_taskbar_id(profiles, monkeypatch):
    ids = {1: "Profile50", 2: "Profile50", 3: "Profile2", 4: ""}
    monkeypatch.setattr(cp, "_window_profile_id", lambda hwnd: ids[hwnd])
    wins = [types.SimpleNamespace(hwnd=h, title="t", process="chrome.exe") for h in ids]
    got = {p.folder: len(p.windows) for p in cp.open_windows(profiles, wins)}
    assert got == {"Profile 50": 2, "Profile 2": 1, "Default": 1}


class Orch:
    def __init__(self, confirm):
        self.said, self.commands = [], []
        self.voice = types.SimpleNamespace(confirm=lambda q: confirm)

    def speak(self, t, **k):
        self.said.append(t)

    def handle_command(self, cmd, **k):
        self.commands.append(cmd)
        return True


@pytest.fixture
def chrome(profiles, monkeypatch):
    from core.features import chrome_profiles as feat
    closed = []
    monkeypatch.setattr(feat.cp, "load_profiles", lambda: profiles)
    monkeypatch.setattr(feat.cp, "_window_profile_id", lambda hwnd: {1: "Profile50", 2: "Profile48", 3: "Profile52"}[hwnd])
    from core.ui import uia
    monkeypatch.setattr(uia, "list_windows", lambda limit=60: [
        types.SimpleNamespace(hwnd=h, title="t", process="chrome.exe") for h in (1, 2, 3)])
    monkeypatch.setattr(feat.cp, "close_windows", lambda p: closed.append(p.folder) or len(p.windows))
    return feat, closed


def test_close_one_profile_after_yes(chrome):
    feat, closed = chrome
    feat.handle(Orch(True), "close my adya chrome")
    assert closed == ["Profile 50"]


def test_close_needs_confirmation(chrome):
    feat, closed = chrome
    o = Orch(False)
    feat.handle(o, "close chrome for x@adya.ai")
    assert closed == [] and "left it open" in o.said[-1]


def test_close_ambiguous_asks_which(chrome):
    feat, closed = chrome
    o = Orch(True)
    feat.handle(o, "close the kce chrome")
    assert closed == [] and "several" in o.said[-1]


def test_close_without_a_profile_is_the_normal_close(chrome):
    feat, _closed = chrome
    o = Orch(True)
    feat.handle(o, "close all chrome")
    assert o.commands == ["close chrome"]


def test_routing():
    from core import feature_registry as fr
    from core.router import IntentRouter
    fr.load_all()
    r = IntentRouter()
    assert r.route("close my adya chrome")[0] == "chrome_profile"
    assert r.route("open gmail in my personal chrome")[0] == "chrome_profile"
    assert r.route("which chrome profiles are open")[0] == "chrome_profile"
    assert r.route("close chrome")[0] == "app_op" and r.route("close google chrome")[0] == "app_op"


def test_whole_words_only_and_email_name_wins(profiles):
    assert cp.match("and", profiles) == []                       # never a fragment of another word
    assert [p.folder for p in cp.match("naveen gmail", profiles)] == ["Profile 48"]


def test_open_then_site(chrome, monkeypatch):
    feat, _closed = chrome
    opened = []
    monkeypatch.setattr(feat.cp, "open_profile", lambda p, url="": opened.append((p.folder, url)) or True)
    feat.handle(Orch(True), "open chrome in my adya profile and open gemail in that")
    assert opened == [("Profile 50", "mail.google.com")]


def test_this_chrome_means_the_window_in_front(chrome, monkeypatch):
    feat, closed = chrome
    opened = []
    monkeypatch.setattr(feat.cp, "front_profile", lambda ps: next(p for p in ps if p.folder == "Profile 50"))
    monkeypatch.setattr(feat.cp, "open_profile", lambda p, url="": opened.append((p.folder, url)) or True)
    feat.handle(Orch(True), "open gmail in this chrome")
    assert opened == [("Profile 50", "mail.google.com")]
    monkeypatch.setattr(feat.cp, "front_profile", lambda ps: None)
    o = Orch(True)
    feat.handle(o, "open gmail in this chrome")
    assert "isn't the window in front" in o.said[-1]
