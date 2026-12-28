"""Tests for the email draft tool."""

from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

import pytest

from openjarvis.tools import email_draft
from openjarvis.tools.email_draft import EmailDraftTool


@pytest.fixture
def opened(monkeypatch, tmp_path):
    monkeypatch.setattr(email_draft, "get_config_dir", lambda: tmp_path)
    urls: list[str] = []
    monkeypatch.setattr(
        email_draft.webbrowser, "open", lambda url: urls.append(url) or True
    )
    return urls


def test_draft_opens_filled_in_and_says_it_was_not_sent(opened):
    body = "Hi & hello,\nمرحبا + see you at 5?"
    result = EmailDraftTool().execute(to="a@b.com, c@d.org", subject="1 & 2", body=body)

    assert result.success and "NOT been sent" in result.content
    url = urlsplit(opened[0])
    query = parse_qs(url.query)
    assert url.netloc == "mail.google.com"
    assert query["to"] == ["a@b.com,c@d.org"]
    assert query["su"] == ["1 & 2"]
    assert query["body"] == [body]


@pytest.mark.parametrize("to", ["my brother", "", None])
def test_unknown_recipient_is_left_for_the_user(opened, to):
    result = EmailDraftTool().execute(to=to, subject="Hi", body="Hello")
    assert result.success and "fill in the recipient" in result.content
    assert "to" not in parse_qs(urlsplit(opened[0]).query)


def test_contacts_are_found_by_name_and_stay_private(opened, tmp_path):
    (tmp_path / "contacts.toml").write_text('Brother = "bro@x.com"\nsara = "oops"\n')
    result = EmailDraftTool().execute(to="my brother, Sara", subject="Hi", body="Yo")
    assert parse_qs(urlsplit(opened[0]).query)["to"] == ["bro@x.com"]
    assert "bro@x.com" not in result.content  # the model reads this
    assert "No saved contact for: Sara." in result.content


def test_broken_contacts_file_is_reported(opened, tmp_path):
    (tmp_path / "contacts.toml").write_text("brother = ")
    result = EmailDraftTool().execute(to="brother", subject="Hi", body="Yo")
    assert not result.success and "contacts.toml" in result.content


def test_doubly_escaped_line_breaks_are_fixed(opened):
    EmailDraftTool().execute(subject="Hi", body="Hey,\\n\\nBye")
    assert parse_qs(urlsplit(opened[0]).query)["body"] == ["Hey,\n\nBye"]


@pytest.mark.parametrize("body", ["", None, "x" * 9000])
def test_empty_or_oversized_bodies_open_nothing(opened, body):
    assert not EmailDraftTool().execute(subject="Hi", body=body).success
    assert opened == []


def test_no_browser_is_reported(monkeypatch):
    monkeypatch.setattr(email_draft.webbrowser, "open", lambda url: False)
    assert not EmailDraftTool().execute(subject="Hi", body="Hello").success
