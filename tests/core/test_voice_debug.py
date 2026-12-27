"""The ``jarvis chat --debug`` trace server."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from types import SimpleNamespace

import pytest

from openjarvis.core import voice_debug
from openjarvis.core.events import EventBus, EventType
from openjarvis.core.types import Message, Role


@pytest.fixture
def url():
    yield voice_debug.start(port=0)
    voice_debug.stop()


def _get(url: str, **headers: str) -> bytes:
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=5) as reply:
        return reply.read()


def test_emit_is_a_no_op_until_started():
    assert not voice_debug.enabled()
    voice_debug.emit("wake", "waiting")
    voice_debug.live(1.0)
    voice_debug.new_turn()


def test_page_events_and_recordings_are_served(url):
    voice_debug.emit("wake", "waiting")
    voice_debug.new_turn()
    voice_debug.emit("record", "end", audio=b"RIFF", ms=5)
    voice_debug.live(120.0, 0.4)

    assert b"Jarvis debug" in _get(url)
    reply = json.loads(_get(f"{url}events?after=1"))
    (event,) = reply["events"]  # only what is newer than ``after``
    assert (event["stage"], event["turn"], event["data"]) == ("record", 1, {"ms": 5})
    assert reply["samples"][0][1:] == [0.4, 120.0, None]
    assert _get(f"{url}audio/{event['id']}") == b"RIFF"


def test_foreign_host_is_rejected(url):
    with pytest.raises(urllib.error.HTTPError, match="403"):
        _get(f"{url}events", Host="evil.example")


def test_engine_and_tools_are_traced(url):
    engine = SimpleNamespace(generate=lambda messages, **kw: {"content": "hi"})
    voice_debug.trace_engine(engine)
    bus = EventBus()
    voice_debug.trace_bus(bus)

    result = engine.generate([Message(role=Role.USER, content="hello")], model="m")
    bus.publish(EventType.TOOL_CALL_START, {"tool": "x", "arguments": {}, "agent": "a"})
    bus.publish(
        EventType.TOOL_CALL_END,
        {"tool": "x", "success": False, "latency": 0.5, "result": "no"},
    )

    assert result == {"content": "hi"}
    events = json.loads(_get(f"{url}events"))["events"]
    assert [(e["stage"], e["event"]) for e in events] == [
        ("llm", "start"),
        ("llm", "done"),
        ("tool", "start"),
        ("tool", "error"),
    ]
    assert events[0]["data"]["prompt"][0]["content"] == "hello"
    assert events[3]["data"]["ms"] == 500
