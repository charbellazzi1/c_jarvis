"""Tests for the timer tool."""

from __future__ import annotations

import threading

import pytest

from openjarvis.tools import timer
from openjarvis.tools.timer import TimerTool, _spoken


@pytest.fixture
def rung(monkeypatch):
    labels: list[str] = []
    event = threading.Event()

    def ring(label: str) -> None:
        labels.append(label)
        event.set()

    monkeypatch.setattr(timer, "_ring", ring)
    return labels, event


def test_timer_rings_once_and_is_forgotten(rung):
    labels, event = rung
    tool = TimerTool()
    result = tool.execute(action="set", seconds=1, label="pasta")
    assert result.success and "pasta" in result.content
    assert "left" in tool.execute(action="list").content
    assert event.wait(5)
    assert labels == ["pasta"]
    assert tool.execute(action="list").content == "No timers are set."


def test_cancelled_timer_does_not_ring(rung):
    labels, event = rung
    tool = TimerTool()
    tool.execute(action="set", seconds=1)
    assert tool.execute(action="cancel").success
    assert not event.wait(1.3)
    assert labels == []


def test_cancel_needs_an_id_when_several_are_set(rung):
    tool = TimerTool()
    tool.execute(action="set", seconds=600, label="tea")
    tool.execute(action="set", seconds=900, label="pasta")
    assert not tool.execute(action="cancel").success
    assert not tool.execute(action="cancel", timer_id=9).success
    assert "pasta" in tool.execute(action="cancel", timer_id=2).content
    assert "tea" in tool.execute(action="cancel").content
    assert "nothing to cancel" in tool.execute(action="cancel").content


@pytest.mark.parametrize("seconds", [None, 0, -5, 86401, "soon", float("inf")])
def test_bad_durations_are_rejected(rung, seconds):
    assert not TimerTool().execute(action="set", seconds=seconds).success


def test_unknown_action_is_rejected():
    assert not TimerTool().execute(action="snooze").success


def test_spoken_durations():
    assert _spoken(3725) == "1 hour 2 minutes 5 seconds"
    assert _spoken(60) == "1 minute"


@pytest.mark.parametrize(
    ("time_given", "spoken"),
    [
        ({"hours": 1, "minutes": 15}, "1 hour 15 minutes"),
        ({"hours": 1.5}, "1 hour 30 minutes"),
        ({"minutes": 2, "seconds": 30}, "2 minutes 30 seconds"),
    ],
)
def test_hours_and_minutes_are_added_up(rung, time_given, spoken):
    tool = TimerTool()
    assert f"rings in {spoken}." in tool.execute(action="set", **time_given).content
    tool.execute(action="cancel")


def test_negative_parts_are_rejected(rung):
    assert not TimerTool().execute(action="set", hours=1, minutes=-5).success
