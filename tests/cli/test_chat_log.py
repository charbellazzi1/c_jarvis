"""Saved conversations, and the phrases that end one."""

import importlib.util
import json
import stat
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from openjarvis.cli import _chat_log
from openjarvis.cli._voice_chat import VoiceSession, record_voice
from openjarvis.core.config import JarvisConfig
from openjarvis.core.types import Message, Role, ToolCall


def test_exchange_is_saved_in_full_and_shown_escaped(monkeypatch, tmp_path):
    monkeypatch.setattr(_chat_log, "get_config_dir", lambda: tmp_path)
    call = ToolCall(id="1", name="timer", arguments='{"m": 5}')
    replies = [
        {
            "content": "",
            "thoughts": "Needs a timer.",
            "tool_calls": [{"id": "1", "name": "timer", "arguments": call.arguments}],
        },
        {"content": "Done"},
    ]
    engine = MagicMock()
    engine.generate = generate = MagicMock(side_effect=replies)
    log = _chat_log.ChatLog()
    log.trace_engine(engine)
    asked = [Message(role=Role.USER, content="كيفك <b>")]
    tools = [{"function": {"name": "timer"}}]
    engine.generate(asked, model="gemini-x", tools=tools)
    asked += [
        Message(role=Role.ASSISTANT, content="", tool_calls=[call]),
        Message(role=Role.TOOL, content="Timer set", name="timer"),
    ]
    engine.generate(asked, model="qwen", tools=tools)
    # Other providers do not know this option.
    assert generate.call_args_list[0].kwargs["include_thoughts"] is True
    assert "include_thoughts" not in generate.call_args_list[1].kwargs

    log.save("كيفك <b>", "Done", 0.614)
    folder = tmp_path / "chat-history"
    (path,) = folder.glob("*.jsonl")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    turn = json.loads(path.read_text(encoding="utf-8"))
    assert (turn["user"], turn["voice_score"]) == ("كيفك <b>", 0.61)
    assert turn["calls"][0]["output"]["thinking"] == "Needs a timer."
    assert turn["calls"][1]["messages"][-1]["content"] == "Timer set"
    assert json.loads((folder / turn["calls"][0]["tools"]).read_text()) == tools

    script = Path(__file__).parents[2] / "scripts" / "chat_history.py"
    spec = importlib.util.spec_from_file_location("chat_history", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    page = module.render([turn])
    assert "كيفك &lt;b&gt;" in page and "used timer" in page
    assert "Needs a timer." in page and "Result: Timer set" in page


@pytest.mark.parametrize(
    ("text", "follow_up", "ends"),
    [
        ("End conversation.", True, True),
        ("End conversation.", False, True),
        ("Nah, go to sleep.", True, True),
        ("Goodbye, Jarvis.", True, True),
        ("Thank you, not now.", True, True),
        ("No, what about Friday?", True, False),
        ("When did I go to sleep?", True, False),
    ],
)
def test_ending_phrases(text, follow_up, ends):
    session = VoiceSession(JarvisConfig())
    session.beep = MagicMock()
    session._stt_backend = MagicMock()
    session._stt_backend.transcribe.return_value.text = text
    session._stt_resolved = True
    with patch("openjarvis.speech.voice_io.record_until_silence", return_value=b"wav"):
        result = record_voice(MagicMock(), session, follow_up=follow_up)
    assert result == (None if ends else text)
