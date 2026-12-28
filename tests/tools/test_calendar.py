"""Tests for the calendar tool."""

from __future__ import annotations

import time
from unittest.mock import MagicMock

import pytest

from openjarvis.tools import calendar
from openjarvis.tools.calendar import CalendarTool
from openjarvis.tools.unread_email import _Account

_GOOGLE_EVENTS = [
    {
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
                    {"id": "a#b", "summary": "Mine", "selected": True},
                    {"id": "hidden", "summary": "Hidden"},
                ]
            }
        elif url.endswith("/events"):
            assert "/a%23b/" in url
            data = {"items": _GOOGLE_EVENTS}
        elif url.endswith("/calendarView"):
            data = {"value": _OUTLOOK_EVENTS}
        else:
            data = {"value": [{"id": "x", "name": "Work"}]}
        return MagicMock(json=lambda: data)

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
        "- Tue 29 Dec 09:00 to 09:15 | Standup | Calendar: Work",
        "- Tue 29 Dec 10:00 to 11:00 | Dentist | At: Jounieh | Calendar: Mine",
    ]
    assert {call[0] for call in http.method_calls} == {"get"}  # never writes


def test_broken_account_is_reported_not_hidden(http, monkeypatch):
    def signed_out(*args):
        raise RuntimeError("signed out")

    monkeypatch.setitem(calendar._READERS, "ms_graph", signed_out)
    result = CalendarTool().execute(start="2026-12-29")
    assert result.success and "Dentist" in result.content
    assert "Warning: Outlook (hotmail.com) could not be read" in result.content


def test_bad_dates_are_rejected():
    assert not CalendarTool().execute(start="tomorrow").success
    assert CalendarTool.is_local is False
