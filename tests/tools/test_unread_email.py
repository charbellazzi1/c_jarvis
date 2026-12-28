"""Tests for the unread email tool."""

from __future__ import annotations

import ssl
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

from openjarvis.tools import unread_email
from openjarvis.tools.unread_email import UnreadEmailTool, _Account, _clean, _Mail

_WHEN = datetime(2026, 12, 28, 9, 0, tzinfo=timezone.utc)
_RAW = (
    b"From: =?utf-8?q?Ren=C3=A9?= <rene@x.com>\r\nSubject: Lunch\r\n"
    b"Date: Mon, 28 Dec 2026 09:00:00 +0000\r\n"
    b"Content-Type: text/html\r\n\r\n<style>p{}</style><p>Noon &amp; pizza?</p>"
)


@pytest.fixture
def accounts(monkeypatch):
    found = [
        _Account("ms_graph", "me@hotmail.com", "/o"),
        _Account("google", "me@gmail.com", "/g"),
    ]
    monkeypatch.setattr(unread_email, "_list_accounts", lambda: found)
    monkeypatch.setattr(unread_email, "_token", lambda account: "token")
    return found


def test_accounts_are_combined_and_can_be_picked(accounts, monkeypatch):
    def reader(token, address, days, limit):
        return 12, [_Mail(_WHEN, "Ana", f"To {address}", "Hello")]

    monkeypatch.setattr(
        unread_email, "_READERS", {"ms_graph": reader, "google": reader}
    )
    both = UnreadEmailTool().execute().content
    assert "Outlook (hotmail.com): 12 unread in the last 2 days, newest 1" in both
    assert "Gmail (gmail.com)" in both and "From: Ana | Subject: To me@" in both
    assert "Gmail" not in UnreadEmailTool().execute(account="Outlook").content
    assert not UnreadEmailTool().execute(account="yahoo").success


def test_one_broken_account_does_not_hide_the_other(accounts, monkeypatch):
    def broken(*args):
        raise RuntimeError("signed out")

    monkeypatch.setattr(
        unread_email,
        "_READERS",
        {"ms_graph": broken, "google": lambda *args: (0, [])},
    )
    result = UnreadEmailTool().execute()
    assert result.success
    assert "Outlook (hotmail.com): could not be read (signed out)" in result.content
    assert "Gmail (gmail.com): 0 unread" in result.content


def test_gmail_is_opened_read_only(monkeypatch):
    imap = MagicMock()
    imap.__enter__.return_value = imap
    imap.uid.side_effect = [
        ("OK", [b"1 2 3"]),
        ("OK", [(b"3 (UID 3 BODY[]<0> {9}", _RAW), b")"]),
    ]
    connect = MagicMock(return_value=imap)
    monkeypatch.setattr(unread_email.imaplib, "IMAP4_SSL", connect)

    total, mails = unread_email._gmail("token", "me@gmail.com", 2, 1)

    tls = connect.call_args.kwargs["ssl_context"]
    assert tls.check_hostname and tls.verify_mode == ssl.CERT_REQUIRED
    assert total == 3
    assert (mails[0].sender, mails[0].preview) == ("René", "Noon & pizza?")
    imap.select.assert_called_once_with("INBOX", readonly=True)
    assert imap.uid.call_args.args[:2] == ("FETCH", "3")  # newest only
    assert "BODY.PEEK[" in imap.uid.call_args.args[2]


def test_outlook_only_issues_a_get(monkeypatch):
    http = MagicMock()
    http.get.return_value.json.return_value = {
        "@odata.count": 7,
        "value": [
            {"receivedDateTime": "2026-12-28T09:00:00Z", "subject": None, "from": None}
        ],
    }
    monkeypatch.setattr(unread_email, "httpx", http)
    total, mails = unread_email._outlook("token", "", 2, 10)
    assert total == 7 and mails[0].subject == "(no subject)"
    assert [call[0] for call in http.method_calls] == ["get"]


def test_bad_numbers_and_missing_desktop_service_are_reported(monkeypatch):
    assert not UnreadEmailTool().execute(days="soon").success

    def missing():
        raise FileNotFoundError("busctl")

    monkeypatch.setattr(unread_email, "_list_accounts", missing)
    assert "Online Accounts" in UnreadEmailTool().execute().content


def test_email_content_is_treated_as_untrusted():
    assert UnreadEmailTool.is_local is False


def test_clean_drops_markup_links_and_padding():
    assert _clean("<b>Hi</b>\u200c\u200c see https://x.co/a now") == "Hi see now"
