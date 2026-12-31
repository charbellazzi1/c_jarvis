"""Only the configured voice is transcribed; confirmations accept any voice."""

from unittest.mock import MagicMock, patch

import pytest

from openjarvis.cli._voice_chat import VoiceSession, confirm_by_voice, record_voice
from openjarvis.core.config import JarvisConfig


@pytest.fixture
def session():
    session = VoiceSession(JarvisConfig())
    session.beep = MagicMock()
    session._stt_backend = MagicMock()
    session._stt_backend.transcribe.return_value.text = "and tomorrow?"
    session._stt_resolved = True
    session._voice_matcher = MagicMock()
    scores = {b"me": 0.6, b"other": 0.1, b"short": None}
    session._voice_matcher.score.side_effect = scores.get
    return session


def _record(session, clips, **kwargs):
    with patch(
        "openjarvis.speech.voice_io.record_until_silence", side_effect=clips
    ) as record:
        return record_voice(MagicMock(), session, **kwargs), record.call_count


def test_follow_up_skips_other_voices_and_keeps_listening(session):
    clips = [b"other", b"short", b"me"]
    assert _record(session, clips, follow_up=True) == ("and tomorrow?", 3)
    session._stt_backend.transcribe.assert_called_once()
    assert session._stt_backend.transcribe.call_args.args == (b"me",)


def test_follow_up_ends_when_its_time_is_used_up(session):
    with patch("openjarvis.cli._voice_chat.time.monotonic", side_effect=[0, 9]):
        assert _record(session, [b"other"], follow_up=True) == (None, 1)
    session._stt_backend.transcribe.assert_not_called()


def test_request_after_the_wake_word_must_match(session):
    assert _record(session, [b"other"]) == (None, 1)
    session._stt_backend.transcribe.assert_not_called()


def test_confirmation_accepts_a_short_yes(session):
    session._stt_backend.transcribe.return_value.text = "Yes."
    with (
        patch("openjarvis.cli._voice_chat.speak"),
        patch("openjarvis.speech.voice_io.record_until_silence", return_value=b"short"),
    ):
        assert confirm_by_voice("Add it?", MagicMock(), session) is True


def test_no_profile_answers_everyone(session):
    session._voice_matcher = None
    assert _record(session, [b"other"]) == ("and tomorrow?", 1)


@pytest.mark.parametrize("follow_up", [True, False])
def test_shut_up_after_a_reply_keeps_listening(session, follow_up):
    session._stt_backend.transcribe.side_effect = [
        MagicMock(text="Shut up."),
        MagicMock(text="What time is it?"),
    ]
    heard = _record(session, [b"me", b"me"], follow_up=follow_up)
    assert heard == ("What time is it?", 2)


def test_stop_answers_a_question_with_no(session):
    session._stt_backend.transcribe.return_value.text = "Stop."
    assert _record(session, [b"me"], follow_up=True, any_voice=True) == (None, 1)
