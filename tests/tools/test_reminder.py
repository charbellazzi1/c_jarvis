"""Tests for the reminder tool and the watcher that announces reminders."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from openjarvis.tools import reminder, timer
from openjarvis.tools.reminder import ReminderTool, ReminderWatcher


@pytest.fixture
def clock(monkeypatch, tmp_path):
    """A clock that tests can move, an empty config folder, and what rang."""

    class Clock:
        now = datetime(2026, 12, 28, 16, 0).astimezone()
        rang: list[str] = []

    Clock.rang = []
    monkeypatch.setattr(reminder, "_now", lambda: Clock.now)
    monkeypatch.setattr(reminder, "get_config_dir", lambda: tmp_path)
    monkeypatch.setattr(timer, "_ring", lambda label, title: Clock.rang.append(label))
    return Clock


def _set(**args):
    return ReminderTool().execute(action="set", text="call Marc", **args)


def test_a_reminder_survives_a_restart_and_is_said_once(clock):
    result = _set(at="2026-12-29T17:00")
    assert result.content == "Reminder 1 set for tomorrow at 5 PM: call Marc"

    watcher = ReminderWatcher(spoken=True)  # nothing is shared but the file
    watcher.check()
    assert not clock.rang and not watcher.ready.is_set()

    clock.now += timedelta(days=1, hours=1)
    watcher.check()
    watcher.check()  # rings only once while it waits to be said
    assert clock.rang == ["Reminder: call Marc."] and watcher.ready.is_set()
    assert watcher.take() == ["Reminder: call Marc."]
    assert not watcher.ready.is_set()
    assert ReminderTool().execute(action="list").content == "No reminders are set."


def test_a_missed_reminder_is_kept_until_it_was_said(clock):
    _set(in_minutes=30)
    clock.now += timedelta(days=1)
    late = "You had a reminder for yesterday at 4:30 PM: call Marc."

    ReminderWatcher(spoken=True).check()  # stopped before it could be said
    watcher = ReminderWatcher(spoken=True)
    watcher.check()

    assert clock.rang == [late, late]
    assert watcher.take() == [late]


def test_without_a_voice_ringing_is_enough(clock):
    _set(in_minutes=1)
    clock.now += timedelta(minutes=2)
    ReminderWatcher(spoken=False).check()
    assert len(clock.rang) == 1
    assert ReminderTool().execute(action="list").content == "No reminders are set."


def test_cancelling(clock):
    tool = ReminderTool()
    _set(in_minutes=60)
    tool.execute(action="set", text="buy milk", in_minutes=5)
    assert tool.execute(action="list").content.splitlines() == [
        "Reminder 2: today at 4:05 PM, buy milk",
        "Reminder 1: today at 5 PM, call Marc",
    ]
    assert not tool.execute(action="cancel").success  # which one?
    assert not tool.execute(action="cancel", reminder_id=9).success

    clock.now += timedelta(minutes=6)
    watcher = ReminderWatcher(spoken=True)
    watcher.check()
    assert "buy milk" in tool.execute(action="cancel", reminder_id=2).content
    assert watcher.take() == []  # cancelled after it rang
    assert "call Marc" in tool.execute(action="cancel").content


@pytest.mark.parametrize(
    "when",
    [
        {},
        {"at": "2026-12-29"},  # no time
        {"at": "2026-12-28T09:00"},  # past
        {"at": "tomorrow"},
        {"in_minutes": -5},
        {"in_minutes": float("nan")},
        {"at": "2026-12-29T17:00", "in_minutes": 5},
    ],
)
def test_unclear_times_are_rejected(clock, when):
    assert not _set(**when).success
    assert ReminderTool().execute(action="list").content == "No reminders are set."


def test_a_full_disk_does_not_silence_or_repeat_a_reminder(clock, monkeypatch):
    _set(in_minutes=1)
    clock.now += timedelta(minutes=2)

    def full(items):
        raise OSError("disk full")

    monkeypatch.setattr(reminder, "_save", full)
    watcher = ReminderWatcher(spoken=True)
    watcher.check()
    assert watcher.take() == ["Reminder: call Marc."]
    watcher.check()
    assert len(clock.rang) == 1 and not watcher.ready.is_set()


def test_a_damaged_file_is_not_overwritten(clock, tmp_path):
    path = tmp_path / "reminders.json"
    path.write_text('[{"id": 1, "text": "call')
    result = _set(in_minutes=5)
    assert not result.success and "damaged" in result.content
    assert path.read_text() == '[{"id": 1, "text": "call'
