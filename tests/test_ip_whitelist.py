"""IP whitelisting routine (core/features/ip_whitelist.py), with a window laid out like the real Chat + Keep page."""
import types

import pytest

from core.features import ip_whitelist as wl
from core.ui import uia

TITLES = ["db whitelist", "whitelist vm"]


def el(i, role, name, rect, value=""):
    return uia.Element(i, role, name, value=value, rect=rect)


def chat_snapshot(extra=()):
    els = [
        el(1, "edit", "Address and search bar", (158, 51, 1276, 76), "mail.google.com/mail/u/0/#chat/space/SPACE1"),
        el(2, "button", "@ ip-whitelist-bot", (376, 461, 468, 475)),             # Rahul's older message
        el(3, "text", "db whitelist", (468, 460, 526, 474)),                     # (in the chat, not the note)
        el(4, "edit", "History is on", (376, 754, 769, 769)),
        el(5, "button", "Send message", (942, 743, 972, 780)),
        el(6, "document", "Keep", (1254, 169, 1495, 804)),
        el(7, "text", "KEEP", (1266, 180, 1408, 190)),
        el(8, "text", "Notes", (1266, 190, 1408, 205)),
        el(9, "text", "db whitelist", (1278, 266, 1330, 278)),
        el(10, "text", "targetIp:203.0.113.45,203.0.113.208, 198.51.100.203", (1278, 278, 1466, 314)),
        el(11, "text", "developerIp:", (1278, 314, 1330, 326)),
        el(12, "text", "cloud: azure", (1278, 326, 1330, 338)),
        el(13, "text", "whitelist vm", (1278, 367, 1335, 379)),
        el(14, "text", "targetip: 198.51.100.104,198.51.100.39", (1278, 379, 1402, 403)),
        el(15, "text", "developerip:", (1278, 403, 1330, 415)),
        el(16, "text", "cloud: azure", (1278, 415, 1330, 427)),
        *extra,
    ]
    return uia.Snapshot("Whitelisting Access - ADYA Mail", "chrome.exe", 1, els)


def test_reads_each_note_from_the_keep_panel_not_the_chat():
    s = chat_snapshot()
    assert wl.read_note(s, "db whitelist") == ["targetIp:203.0.113.45,203.0.113.208, 198.51.100.203", "developerIp:",
                                               "cloud: azure"]
    assert wl.read_note(s, "whitelist vm") == ["targetip: 198.51.100.104,198.51.100.39", "developerip:", "cloud: azure"]
    assert wl.read_note(s, "missing note") is None


def test_developer_ip_is_filled_and_everything_else_kept():
    lines = wl.fill_developer_ip(["targetIp:203.0.113.45, 20.1.1.1", "developerIp:", "cloud: azure"], "192.0.2.144")
    assert lines == ["targetIp:203.0.113.45, 20.1.1.1", "developerIp: 192.0.2.144", "cloud: azure"]
    assert wl.fill_developer_ip(["targetip: 1.2.3.4", "developerip: 9.9.9.9", "cloud: azure"], "5.6.7.8")[1] == \
        "developerip: 5.6.7.8"                                     # an old IP in the note is replaced, key kept
    with pytest.raises(ValueError):
        wl.fill_developer_ip(["targetIp: 1.2.3.4", "cloud: azure"], "5.6.7.8")
    with pytest.raises(ValueError):
        wl.fill_developer_ip(["developerIp:", "cloud: azure"], "5.6.7.8")


@pytest.mark.parametrize("words, want", [
    ("db", ["db whitelist"]), ("the database", ["db whitelist"]), ("vm", ["whitelist vm"]),
    ("virtual machines", ["whitelist vm"]), ("both", TITLES), ("db and vm", TITLES), ("all", TITLES),
    ("", None), ("tomorrow", None),
])
def test_which_notes(words, want):
    assert wl.which_notes(words, TITLES) == want


@pytest.mark.parametrize("text, which, dry", [
    ("whitelist my ip", None, False), ("whitelist my ip for db", "db", False),
    ("whitelist my public ip for both, dry run", "both", True), ("do the ip whitelisting", None, False),
    ("ip whitelist for vm test", "vm", True),
])
def test_trigger_phrases(text, which, dry):
    m = wl._TRIGGER.match(text)
    assert m and (m.group("which") or None) == which and bool(m.group("dry")) is dry


def test_composer_is_the_box_next_to_send():
    box, send = wl.composer(chat_snapshot())
    assert box.name == "History is on" and send.name == "Send message"


def test_draft_check():
    msg = ["@ip-whitelist-bot db whitelist", "targetIp:203.0.113.45, 20.1.1.1", "developerIp: 5.6.7.8", "cloud: azure"]
    assert wl.matches_draft(msg, "@ip-whitelist-bot  db whitelist\ntargetIp:203.0.113.45, 20.1.1.1\ndeveloperIp: 5.6.7.8\n"
                                 "cloud: azure")
    assert not wl.matches_draft(msg, "@ip-whitelist-bot db whitelist\ntargetIp:203.0.113.45\ndeveloperIp: 5.6.7.8")
    assert not wl.matches_draft(msg, "")


class Orch:
    def __init__(self, yes=True):
        self.ui_mode = None
        self.said = []
        self.voice = types.SimpleNamespace(confirm=lambda q: self.said.append("ASK " + q) or yes,
                                           listen=lambda timeout=6: "")

    def speak(self, text, **k):
        self.said.append(text)


@pytest.fixture
def fake_run(monkeypatch):
    """The routine with the screen replaced: records typing, sending and clearing."""
    log = []
    monkeypatch.setenv("FLEXIE_IPWL_URL", "https://mail.google.com/mail/u/0/#chat/space/SPACE1")
    monkeypatch.setattr(wl, "public_ip", lambda: "192.0.2.144")
    from core.ui import mode
    monkeypatch.setattr(mode, "start", lambda orch: setattr(orch, "ui_mode", {"dry_run": False}) or "on")
    monkeypatch.setattr(mode, "stop", lambda orch: setattr(orch, "ui_mode", None) or "off")
    monkeypatch.setattr(mode, "_paused", lambda orch: False)
    monkeypatch.setattr(wl.Runner, "open_space", lambda self: setattr(self, "hwnd", 1))
    monkeypatch.setattr(wl.Runner, "snap", lambda self: chat_snapshot())
    typed = {}

    def type_message(self, lines):
        typed["text"] = "\n".join(lines)
        log.append(("type", lines))
    monkeypatch.setattr(wl.Runner, "type_message", type_message)
    monkeypatch.setattr(wl.Runner, "draft_texts", lambda self: [typed.get("text", "")])
    wl._job.clear()
    monkeypatch.setattr(wl.Runner, "clear_box", lambda self: log.append(("clear",)))
    monkeypatch.setattr(wl.Runner, "send_and_wait",
                        lambda self, title, ip: log.append(("send", title)) or f"{title}: Operation Complete")
    return log


def test_full_run_types_asks_and_sends_each_note(fake_run):
    o = Orch(yes=True)
    wl.handle(o, "whitelist my ip for both")
    assert [x[0] for x in fake_run] == ["type", "send", "type", "send"]
    assert fake_run[0][1] == ["@ip-whitelist-bot db whitelist", "targetIp:203.0.113.45,203.0.113.208, 198.51.100.203",
                              "developerIp: 192.0.2.144", "cloud: azure"]
    assert sum(s.startswith("ASK ") for s in o.said) == 2
    assert o.ui_mode is None                                        # interactive mode switched back off


def test_no_yes_means_nothing_is_sent(fake_run):
    o = Orch(yes=False)
    wl.handle(o, "whitelist my ip for db")
    assert ("send", "db whitelist") not in fake_run and "not sent" in o.said[-1]


def test_dry_run_types_nothing(fake_run):
    o = Orch()
    wl.handle(o, "whitelist my ip for vm dry run")
    assert fake_run == [] and "Dry run: I would send: @ip-whitelist-bot whitelist vm" in o.said[-1]
    assert "developerip: 192.0.2.144" in o.said[-1]


def test_a_box_that_does_not_show_the_message_is_cleared_not_sent(fake_run, monkeypatch):
    monkeypatch.setattr(wl.Runner, "draft_texts", lambda self: ["@ip-whitelist-bot db whitelist"])
    o = Orch()
    wl.handle(o, "whitelist my ip for db")
    assert ("clear",) in fake_run and not any(x[0] == "send" for x in fake_run) and "cleared" in o.said[-1]


def test_without_an_answer_it_asks_which_note(fake_run):
    o = Orch()
    wl.handle(o, "whitelist my ip")
    assert "Which one" in o.said[-1] and fake_run == []


def test_no_space_address_set(monkeypatch):
    monkeypatch.delenv("FLEXIE_IPWL_URL", raising=False)
    o = Orch()
    wl.handle(o, "whitelist my ip for db")
    assert "FLEXIE_IPWL_URL" in o.said[-1]


def test_no_public_ip_does_nothing(fake_run, monkeypatch):
    monkeypatch.setattr(wl, "public_ip", lambda: None)
    o = Orch()
    wl.handle(o, "whitelist my ip for db")
    assert fake_run == [] and "public IP" in o.said[-1]


@pytest.mark.parametrize("text, targets, which", [
    ("whitelist 203.0.113.192 to my ip using db whitelist", ["203.0.113.192"], "db whitelist"),
    ("whitelist this 20.1.1.1 and 20.2.2.2 to my ip use vm whitelist", ["20.1.1.1", "20.2.2.2"], "vm whitelist"),
    ("please whitelist target ip 4.1.1.1, 4.2.2.2 for my public ip with db", ["4.1.1.1", "4.2.2.2"], "db"),
])
def test_user_target_ips(text, targets, which):
    m = wl._TARGETS.match(text)
    assert m and m.group("which") == which
    assert [t for t in __import__("re").findall(r"\d{1,3}(?:\.\d{1,3}){3}", m.group("targets"))] == targets


def test_target_ips_replace_the_notes_targets(fake_run):
    o = Orch()
    wl.handle(o, "whitelist 203.0.113.192 to my ip using db whitelist")
    lines = fake_run[0][1]
    assert lines[1] == "targetIp: 203.0.113.192" and lines[2] == "developerIp: 192.0.2.144"


def test_bad_target_is_refused(fake_run):
    o = Orch()
    wl.handle(o, "whitelist 999.1.1.1 to my ip using db whitelist")
    assert fake_run == [] and "don't look like IP" in o.said[-1]


def test_long_spoken_request_goes_to_the_routine():
    from core import feature_registry as fr
    from core.router import IntentRouter
    fr.load_all()
    t = "open chrome in adya gmail and go to whitelist bot and whitelist my ip for the db that mentioned in notes of that side bar"
    assert IntentRouter().route(t)[0] == "ip_whitelist"
    assert wl.which_notes(wl._which_words(t), ["db whitelist", "whitelist vm"]) == ["db whitelist"]


def test_my_pi_is_my_ip():
    from core.router import IntentRouter
    assert IntentRouter().route("what is my pi")[0] == "ip_lookup"



# ───────────── live bugs: the box looked full when it was empty; follow-ups were not understood
def _box_and_send(send_enabled, box_value=""):
    s = chat_snapshot()
    box = s.get(4)
    box.value = box_value
    send = s.get(5)
    send.enabled = send_enabled
    return s, box, send


def test_empty_box_is_read_from_the_grey_send_button():
    s, box, send = _box_and_send(False, box_value="Whitelisting 192.0.2.46 for dev-db")   # Chrome misreport
    assert not wl.box_has_text(s, box, send)
    s, box, send = _box_and_send(True)
    assert wl.box_has_text(s, box, send)


def test_without_send_button_a_message_on_screen_is_not_the_box():
    s = chat_snapshot([el(30, "text", "Whitelisting 192.0.2.46 for dev-db", (376, 700, 800, 715))])
    box = s.get(4)
    box.value = "Whitelisting 192.0.2.46 for dev-db"
    assert not wl.box_has_text(s, box, None)


@pytest.mark.parametrize("text", ["now whitelist my ip for teh db", "whitelist my ip for the db please"])
def test_typos_still_pick_the_db_note(text):
    assert wl.which_notes(wl._which_words(text), ["db whitelist", "whitelist vm"]) == ["db whitelist"]


def test_which_question_is_answered_by_the_next_short_reply(fake_run):
    o = Orch()
    wl.handle(o, "whitelist my ip")
    assert o.said[-1].startswith("Which one") and sum(x.startswith("Which one") for x in o.said) == 1
    assert wl.handle_contextual(o, "db whitelist") == "executed"
    assert [x[0] for x in fake_run] == ["type", "send"] and fake_run[0][1][0] == "@ip-whitelist-bot db whitelist"


def test_stopped_job_continues_after_i_cleared_the_chat(fake_run, monkeypatch):
    o = Orch()
    calls = {"n": 0}
    real = wl.Runner.type_message

    def flaky(self, lines):
        calls["n"] += 1
        if calls["n"] == 1:
            raise wl.Abort("the message box already has text in it")
        return real(self, lines)
    monkeypatch.setattr(wl.Runner, "type_message", flaky)
    wl.handle(o, "whitelist my ip for db")
    assert "try again" in o.said[-1]
    assert wl.handle_contextual(o, "i cleared teh chat") == "executed"
    assert ("send", "db whitelist") in fake_run


def test_follow_up_with_target_ip_and_clear_it(fake_run, monkeypatch):
    o = Orch()
    monkeypatch.setattr(wl.Runner, "type_message", lambda self, lines: (_ for _ in ()).throw(wl.Abort("box busy")))
    wl.handle(o, "whitelist my ip for db")
    monkeypatch.undo()
    assert wl._job.get("waiting") == "retry"


def test_follow_ups_ignore_unrelated_commands_and_cancel(fake_run):
    o = Orch()
    assert wl.handle_contextual(o, "i cleared teh chat") is None              # nothing waiting: normal routing
    wl.handle(o, "whitelist my ip")
    assert wl.handle_contextual(o, "open notepad and write a poem about the sea") is None
    assert wl.handle_contextual(o, "cancel") == "executed" and wl._job == {}


def test_unreadable_box_asks_the_user_to_look_instead_of_failing(fake_run, monkeypatch):
    monkeypatch.setattr(wl.Runner, "draft_texts", lambda self: ["History is on"])     # Chrome gives no text back
    o = Orch()
    wl.handle(o, "whitelist my ip for db")
    assert any("can't read the box back" in x for x in o.said) and ("send", "db whitelist") in fake_run


# ───────────── live bug: Flexie's own panel in front stopped every run ("another window came to the front")
class _User32:
    def __init__(self, fronts):
        self.fronts = list(fronts)

    def GetForegroundWindow(self):
        return self.fronts[0] if len(self.fronts) == 1 else self.fronts.pop(0)


def _runner_with_front(monkeypatch, fronts, own):
    import ctypes

    from core.ui import uia as u
    fake = _User32(fronts)
    monkeypatch.setattr(ctypes, "windll", types.SimpleNamespace(user32=fake), raising=False)
    brought = []
    monkeypatch.setattr(u, "bring_to_front", lambda w: brought.append(w.hwnd) or True)
    monkeypatch.setattr(u, "_own_window", lambda h: h in own)
    monkeypatch.setattr(wl.time, "sleep", lambda s: None)
    r = wl.Runner(Orch(), wl.settings(), dry=False)
    r.hwnd = 100
    return r, brought


def test_flexies_panel_in_front_is_pushed_back_not_a_stop(monkeypatch):
    r, brought = _runner_with_front(monkeypatch, [555, 100], own={555})
    r.foreground_ok()
    assert brought == [100]


def test_another_app_in_front_still_stops(monkeypatch):
    r, brought = _runner_with_front(monkeypatch, [777], own={555})
    with pytest.raises(wl.Abort, match="another window"):
        r.foreground_ok()
    assert brought == []


def test_windows_refusing_focus_says_click_once(monkeypatch):
    r, _brought = _runner_with_front(monkeypatch, [555], own={555})
    with pytest.raises(wl.Abort, match="click on it once"):
        r.foreground_ok()


@pytest.mark.parametrize("said", ["paste that in teh chat", "do it", "send it", "type it in the chat for real"])
def test_after_a_dry_run_paste_that_does_it_for_real(fake_run, said):
    o = Orch()
    wl.handle(o, "whitelist my ip for db, dry run")
    assert "Say 'do it'" in o.said[-1] and fake_run == []
    assert wl.handle_contextual(o, said) == "executed"
    assert ("send", "db whitelist") in fake_run


# ───────────── live bug (18 Dec): "send it" after an unanswered "Send it?" went to mail / the AI
@pytest.mark.parametrize("said", ["send it", "send teh whitelist", "send the whitelist message", "yes send it", "send"])
def test_send_it_later_sends_the_typed_message(fake_run, monkeypatch, said):
    o = Orch(yes=False)
    wl.handle(o, "whitelist my ip for vm")
    assert "Say 'send it'" in o.said[-1] and not any(x[0] == "send" for x in fake_run)
    assert wl.handle_contextual(o, said) == "executed"
    assert ("send", "whitelist vm") in fake_run and "Operation Complete" in o.said[-1]


def test_send_it_refuses_when_the_box_was_changed(fake_run, monkeypatch):
    o = Orch(yes=False)
    wl.handle(o, "whitelist my ip for vm")
    monkeypatch.setattr(wl.Runner, "draft_texts", lambda self: ["something else"])
    wl.handle_contextual(o, "send it")
    assert not any(x[0] == "send" for x in fake_run) and "did not send" in o.said[-1]


def test_clear_it_after_an_unsent_message(fake_run):
    o = Orch(yes=False)
    wl.handle(o, "whitelist my ip for vm")
    n = len([x for x in fake_run if x[0] == "clear"])
    wl.handle_contextual(o, "clear it")
    assert len([x for x in fake_run if x[0] == "clear"]) == n + 1 and "Cleared" in o.said[-1]


@pytest.mark.parametrize("said", ["i cleared the chat", "done", "no", "clear it", "try again"])
def test_nothing_but_a_clear_send_word_sends_a_waiting_message(fake_run, said):
    o = Orch(yes=False)
    wl.handle(o, "whitelist my ip for vm")
    wl.handle_contextual(o, said)
    assert not any(x[0] == "send" for x in fake_run)
