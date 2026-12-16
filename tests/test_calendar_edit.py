"""Move / rename / delete events already on the calendar (core/features/calendar_edit.py), local .ics backend."""
from datetime import datetime, timedelta

import pytest

from core.connectors.ics_calendar import CalEvent, IcsCalendar
from core.features import calendar as cal
from core.features import calendar_edit as ce

NOW = datetime(2026, 12, 16, 10, 0)


class Orch:
    def __init__(self):
        self.said = []

    def speak(self, t, **k):
        self.said.append(t)


@pytest.fixture
def backend(monkeypatch):
    b = IcsCalendar(None)
    b.add_event(CalEvent("Meeting with Ravi", NOW + timedelta(hours=7), NOW + timedelta(hours=7, minutes=30),
                         attendees=["Ravi"]))
    b.add_event(CalEvent("Dentist", NOW + timedelta(days=2, hours=1), NOW + timedelta(days=2, hours=2)))
    monkeypatch.setattr(cal, "get_backend", lambda: b)
    monkeypatch.setattr(ce, "get_backend", lambda: b)
    monkeypatch.setattr(cal, "_now", lambda: NOW)
    monkeypatch.setattr(ce, "_now", lambda: NOW)
    ce._PENDING.clear()
    return b


def titles(b):
    return [(e.title, e.start.strftime("%d %H:%M")) for e in b.all_events()]


def test_move_is_read_back_then_applied(backend):
    o = Orch()
    ce.handle_change(o, "move my meeting with ravi to 6 pm")
    assert "move Meeting with Ravi" in o.said[-1] and ("Meeting with Ravi", "16 17:00") in titles(backend)
    ce.handle_confirm(o, "confirm change")
    assert ("Meeting with Ravi", "16 18:00") in titles(backend)


def test_keep_it_changes_nothing(backend):
    o = Orch()
    ce.handle_change(o, "delete the dentist appointment")
    ce.handle_keep(o, "keep it")
    ce.handle_confirm(o, "confirm change")
    assert len(backend.all_events()) == 2


def test_delete_and_rename(backend):
    o = Orch()
    ce.handle_change(o, "rename my meeting with ravi to design review")
    ce.handle_confirm(o, "confirm change")
    assert any(t == "Design review" for t, _ in titles(backend))
    ce.handle_change(o, "delete the dentist appointment")
    ce.handle_confirm(o, "confirm change")
    assert [t for t, _ in titles(backend)] == ["Design review"]


def test_unknown_event_is_not_guessed(backend):
    o = Orch()
    ce.handle_change(o, "move my meeting with priya to 6 pm")
    assert "couldn't find" in o.said[-1] and not ce.pending()


def test_routing():
    from core import feature_registry as fr
    fr.load_all()
    assert fr.match("move my meeting with ravi to 6 pm")[0] == "calendar_change"
    assert fr.match("delete my meeting with ravi tomorrow")[0] == "calendar_change"
    assert fr.match("confirm change")[0] == "calendar_change_confirm"
    assert fr.match("cancel event")[0] == "calendar_discard"          # the pending NEW event, unchanged
    assert fr.match("schedule a meeting with ravi tomorrow at 5")[0] == "calendar_event"
