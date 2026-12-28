"""Tests for the calendar tool."""

from __future__ import annotations

import json
import time
from datetime import datetime, timedelta
from unittest.mock import MagicMock

import pytest

from openjarvis.core.types import ToolCall
from openjarvis.tools import calendar
from openjarvis.tools._stubs import Declined, ToolExecutor
from openjarvis.tools.calendar import (
    CalendarAddTool,
    CalendarChangeTool,
    CalendarTool,
)
from openjarvis.tools.unread_email import _Account

_GOOGLE_EVENTS = [
    {
        "id": "d/1",
        "summary": "Dentist",
        "location": "Jounieh",
        "start": {"dateTime": "2026-12-29T08:00:00Z"},
        "end": {"dateTime": "2026-12-29T09:00:00Z"},
    },
    {
        "summary": "Trip",
        "start": {"date": "2026-12-28"},
        "end": {"date": "2026-12-31"},
    },
    {"summary": "Over", "start": {"date": "2026-12-28"}, "end": {"date": "2026-12-29"}},
    {
        "summary": "Skipped",
        "start": {"date": "2026-12-29"},
        "end": {"date": "2026-12-30"},
        "attendees": [{"self": True, "responseStatus": "declined"}],
    },
]
_OUTLOOK_EVENTS = [
    {
        "id": "s=1",
        "type": "occurrence",
        "subject": "Standup",
        "start": {"dateTime": "2026-12-29T07:00:00.0000000"},
        "end": {"dateTime": "2026-12-29T07:15:00.0000000"},
        "isAllDay": False,
        "location": {"displayName": ""},
    },
    {
        "subject": "Dropped",
        "start": {"dateTime": "2026-12-29T07:00:00.0000000"},
        "end": {"dateTime": "2026-12-29T07:15:00.0000000"},
        "isAllDay": False,
        "isCancelled": True,
    },
]


@pytest.fixture
def http(monkeypatch):
    monkeypatch.setenv("TZ", "Asia/Beirut")  # UTC+2 in winter
    time.tzset()
    accounts = [
        _Account("ms_graph", "me@hotmail.com", "/o"),
        _Account("google", "me@gmail.com", "/g"),
    ]
    monkeypatch.setattr(calendar, "_list_accounts", lambda service: accounts)
    monkeypatch.setattr(calendar, "_token", lambda account: "token")

    def get(url, **kwargs):
        if url.endswith("/calendarList"):
            data = {
                "items": [
                    {
                        "id": "a#b",
                        "summary": "Mine",
                        "selected": True,
                        "accessRole": "owner",
                    },
                    {"id": "hidden", "summary": "Hidden"},
                ]
            }
        elif url.endswith("/events"):
            assert "/a%23b/" in url
            data = {"items": _GOOGLE_EVENTS}
        elif url.endswith("/calendarView"):
            data = {"value": _OUTLOOK_EVENTS}
        else:
            data = {"value": [{"id": "x", "name": "Work", "canEdit": True}]}
        return MagicMock(json=lambda: data)

    now = datetime(2026, 12, 28, 16, 40).astimezone()
    monkeypatch.setattr(calendar, "_now", lambda: now)
    fake = MagicMock()
    fake.get.side_effect = get
    monkeypatch.setattr(calendar, "httpx", fake)
    yield fake
    monkeypatch.undo()
    time.tzset()


def test_events_are_merged_in_local_time(http):
    result = CalendarTool().execute(start="2026-12-29")
    assert result.success
    assert result.content.splitlines() == [
        "3 events, Tuesday 29 December 2026:",
        "- Mon 28 Dec to Wed 30 Dec, all day | Trip | Calendar: Mine",
        "- Tue 29 Dec 9 AM to 9:15 AM | Standup | Calendar: Work",
        "- Tue 29 Dec 10 AM to 11 AM | Dentist | At: Jounieh | Calendar: Mine",
        "Free Tue 29 Dec: 12 AM to 9 AM, 9:15 AM to 10 AM, 11 AM to midnight",
    ]
    assert {call[0] for call in http.method_calls} == {"get"}  # never writes


def test_free_time_starts_now_and_handles_overlaps(http):
    def event(start, end, all_day=False):
        times = [datetime(2026, 12, *t).astimezone() for t in (start, end)]
        return calendar._Event(*times, all_day, "x", "", "")

    start, end = (datetime(2026, 12, d).astimezone() for d in (28, 30))
    events = [
        event((28, 0, 0), (28, 7, 30)),  # over
        event((28, 0, 0), (29, 0, 0), all_day=True),  # a holiday is not busy
        event((28, 18, 30), (28, 20, 30)),
        event((28, 19, 0), (28, 19, 30)),  # inside the previous one
        event((28, 23, 0), (29, 7, 0)),  # past midnight
    ]
    assert calendar._free_times(events, start, end) == [
        "Free Mon 28 Dec: now to 6:30 PM, 8:30 PM to 11 PM",
        "Free Tue 29 Dec: 7 AM to midnight",
    ]


def test_an_answer_that_is_not_yes_reaches_the_model(http):
    lunch = {"title": "Lunch", "start": "2099-01-02T13:00"}
    result, _ = _add(http, Declined("No, until three."), **lunch)
    http.request.assert_not_called()
    assert not result.success and "No, until three." in result.content


def test_broken_account_is_reported_not_hidden(http, monkeypatch):
    def signed_out(*args):
        raise RuntimeError("signed out")

    monkeypatch.setitem(calendar._READERS, "ms_graph", signed_out)
    result = CalendarTool().execute(start="2026-12-29")
    assert result.success and "Dentist" in result.content
    assert "Warning: Outlook (hotmail.com) could not be read" in result.content


def _add(http, answer, **args):
    return _run(CalendarAddTool(), answer, args)


def _run(tool, answer, args):
    """Call a tool the way the agent does; return its result and questions."""
    asked = []
    executor = ToolExecutor(
        [tool],
        interactive=True,
        confirm_callback=lambda prompt: asked.append(prompt) or answer,
    )
    call = ToolCall(id="1", name=tool.tool_id, arguments=json.dumps(args))
    return executor.execute(call), asked


def test_event_is_saved_only_after_a_yes(http):
    http.request.return_value = MagicMock(is_error=False)
    lunch = {"title": "Lunch", "start": "2099-01-02T13:00", "place": "Zalka"}

    refused, asked = _add(http, False, **lunch)
    assert not refused.success
    http.request.assert_not_called()
    assert asked == [
        "Add Lunch to your Google calendar on Friday 2 January, 1 PM to 2 PM, at Zalka?"
    ]

    saved, _ = _add(http, True, **lunch)
    assert saved.success and saved.content.startswith("Saved to the Google calendar")
    http.request.assert_called_once()
    assert http.request.call_args.args[1].endswith("/calendars/primary/events")
    assert http.request.call_args.kwargs["json"] == {
        "summary": "Lunch",
        "location": "Zalka",
        "start": {"dateTime": "2099-01-02T13:00:00+02:00"},
        "end": {"dateTime": "2099-01-02T14:00:00+02:00"},
    }


def test_outlook_gets_utc_and_plain_dates(http):
    http.request.return_value = MagicMock(is_error=False)
    _add(http, True, title="Call", start="2099-01-02T13:30", account="outlook")
    timed = http.request.call_args.kwargs["json"]
    assert timed["start"] == {"dateTime": "2099-01-02T11:30:00", "timeZone": "UTC"}

    _, asked = _add(http, True, title="Trip", start="2099-01-02", account="outlook")
    trip = http.request.call_args.kwargs["json"]
    assert asked[0].endswith("on Friday 2 January, all day?")
    assert trip["isAllDay"]
    assert trip["start"]["dateTime"] == "2099-01-02T00:00:00"
    assert trip["end"]["dateTime"] == "2099-01-03T00:00:00"


def test_unusable_events_are_rejected_without_asking(http):
    yesterday = f"{datetime.now() - timedelta(days=1):%Y-%m-%dT%H:%M}"
    for args in (
        {"title": "Lunch", "start": "friday"},
        {"title": "Lunch", "start": yesterday},
        {"title": "", "start": "2099-01-02"},
    ):
        result, asked = _add(http, True, **args)
        assert not result.success and not asked
    http.request.assert_not_called()


def test_failed_saves_are_not_reported_as_saved(http):
    lunch = {"title": "Lunch", "start": "2099-01-02T13:00"}
    http.request.return_value = MagicMock(is_error=True, status_code=403)
    assert "Nothing was saved" in _add(http, True, **lunch)[0].content
    http.request.side_effect = TimeoutError("slow")
    unsure = _add(http, True, **lunch)[0]
    assert not unsure.success and "may or may not" in unsure.content


def _change(answer=True, **args):
    return _run(CalendarChangeTool(), answer, {"start": "2026-12-29", **args})


def test_an_event_is_removed_only_after_a_yes(http):
    http.request.return_value = MagicMock(is_error=False)
    dentist = {"action": "remove", "title": "the dentist"}

    refused, asked = _change(False, **dentist)
    assert not refused.success
    assert refused.content.startswith("NOT DONE")
    http.request.assert_not_called()
    assert asked == [
        "Remove Dentist from your Google calendar, Tuesday 29 December, 10 AM to 11 AM?"
    ]

    done, _ = _change(**dentist)
    assert done.success and done.content.startswith("Removed from the Google calendar")
    method, url = http.request.call_args.args
    assert method == "DELETE" and url.endswith("/calendars/a%23b/events/d%2F1")
    http.request.assert_called_once()


@pytest.mark.parametrize(
    ("change", "start", "end", "question"),
    [
        (  # keeps the length
            {"new_start": "2026-12-29T18:00"},
            "29T18:00",
            "29T19:00",
            "Move Dentist, tomorrow, from 10 AM to 6 PM?",
        ),
        (  # keeps the time
            {"new_start": "2026-12-30"},
            "30T10:00",
            "30T11:00",
            "Move Dentist from tomorrow at 10 AM, to Wednesday 30 December at 10 AM?",
        ),
        (  # keeps the start
            {"minutes": 120},
            "29T10:00",
            "29T12:00",
            "Change Dentist, tomorrow at 10 AM, to end at 12 PM?",
        ),
        (
            {"new_start": "2026-12-29T18:00", "minutes": 120},
            "29T18:00",
            "29T20:00",
            "Move Dentist, tomorrow, from 10 AM to 6 PM, until 8 PM?",
        ),
    ],
)
def test_moving_keeps_what_was_not_mentioned(http, change, start, end, question):
    http.request.return_value = MagicMock(is_error=False)
    result, asked = _change(action="move", title="Dentist", **change)
    assert result.success and asked == [question]
    assert http.request.call_args.args[0] == "PATCH"
    assert http.request.call_args.kwargs["json"] == {
        "start": {"dateTime": f"2026-12-{start}:00+02:00"},
        "end": {"dateTime": f"2026-12-{end}:00+02:00"},
    }


def test_one_day_of_a_repeating_outlook_event_is_moved(http):
    http.request.return_value = MagicMock(is_error=False)
    new = "2026-12-29T09:30"
    _, asked = _change(action="move", title="standup", new_start=new)
    assert asked[0].endswith("It repeats, and only this day will change.")
    assert http.request.call_args.args[1].endswith("/me/events/s%3D1")
    assert http.request.call_args.kwargs["json"]["start"] == {
        "dateTime": "2026-12-29T07:30:00",
        "timeZone": "UTC",
    }


def test_unclear_or_locked_events_are_not_touched(http):
    dentist = _GOOGLE_EVENTS[0]
    evening = {
        **dentist,
        "id": "d2",
        "start": {"dateTime": "2026-12-29T16:00:00Z"},
        "end": {"dateTime": "2026-12-29T17:00:00Z"},
    }
    remove = {"action": "remove", "title": "Dentist"}

    def reason(**args):
        result, asked = _change(**{**remove, **args})
        assert not result.success and not asked
        return result.content

    assert "no event like that" in reason(title="Haircut")
    assert "in the past" in reason(action="move", new_start="2026-12-28T09:00")
    _GOOGLE_EVENTS.append(evening)
    try:
        assert "2 events match, starting at 10 AM, 6 PM" in reason()
        _, asked = _change(**{**remove, "start": "2026-12-29T18:00"})
        assert "6 PM to 7 PM" in asked[0]  # a time settles it
        evening["attendees"] = [{"email": "a@b.c", "responseStatus": "accepted"}]
        http.request.reset_mock()
        assert "other people are invited" in reason(start="2026-12-29T18:00")
    finally:
        _GOOGLE_EVENTS.remove(evening)
    http.request.assert_not_called()


def test_a_change_that_was_never_confirmed_is_refused(http):
    result = CalendarChangeTool().execute(
        action="remove", title="Dentist", start="2026-12-29"
    )
    assert not result.success and "not confirmed" in result.content
    http.request.assert_not_called()


def test_bad_dates_are_rejected():
    assert not CalendarTool().execute(start="tomorrow").success
    assert CalendarTool.is_local is False
