"""Live trace of a voice chat, served as a local web page.

``jarvis chat --wake --debug`` calls :func:`start`; every layer then reports
what it did through :func:`emit`. Until ``start`` runs, ``emit`` and ``live``
do nothing, so the calls can stay in the hot path.

The page shows transcripts, prompts and recordings, so the server listens on
loopback only and rejects foreign Host headers (DNS rebinding).
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections import OrderedDict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

logger = logging.getLogger(__name__)

_PORT = 8765
_MAX_EVENTS = 5000
_MAX_RECORDINGS = 30
_LIVE_SAMPLES = 300  # ~20 s of 64-80 ms mic frames

# Threads whose work overlaps a turn without being part of it.
_BACKGROUND_THREADS = frozenset({"voice-warmup", "memory-service"})


class _Trace:
    def __init__(self, server: ThreadingHTTPServer) -> None:
        self.server = server
        self.session = f"{time.time():.3f}"
        self.lock = threading.Lock()
        self.turn = 0
        self.next_id = 1
        # Serialized on arrival: callers may mutate what they passed in.
        self.events: deque[tuple[int, str]] = deque(maxlen=_MAX_EVENTS)
        self.samples: deque[tuple[float | None, ...]] = deque(maxlen=_LIVE_SAMPLES)
        self.recordings: OrderedDict[int, bytes] = OrderedDict()


_trace: _Trace | None = None


def enabled() -> bool:
    return _trace is not None


def _plain(value: Any) -> Any:
    try:
        return float(value)  # numpy scalars
    except (TypeError, ValueError):
        return str(value)


def emit(stage: str, event: str, *, audio: bytes | None = None, **data: Any) -> None:
    """Record one step. ``ms`` in ``data`` puts it on the page's timeline."""
    trace = _trace
    if trace is None:
        return
    try:
        thread = threading.current_thread().name
        with trace.lock:
            event_id = trace.next_id
            trace.next_id += 1
            if audio is not None:
                trace.recordings[event_id] = audio
                while len(trace.recordings) > _MAX_RECORDINGS:
                    trace.recordings.popitem(last=False)
            payload = json.dumps(
                {
                    "id": event_id,
                    "t": time.time(),
                    "turn": trace.turn,
                    "stage": stage,
                    "event": event,
                    "background": thread in _BACKGROUND_THREADS,
                    "audio": audio is not None,
                    "data": data,
                },
                default=_plain,
            )
            trace.events.append((event_id, payload))
    except Exception:  # debugging must never break the conversation
        logger.debug("Dropped voice debug event %s/%s", stage, event, exc_info=True)


def live(rms: float, score: float | None = None, speech: float | None = None) -> None:
    """Record one mic frame: loudness, wake word score, speech probability."""
    trace = _trace
    if trace is not None:
        sample = (
            time.time(),
            None if score is None else float(score),
            float(rms),
            speech,
        )
        with trace.lock:
            trace.samples.append(sample)


def new_turn() -> None:
    trace = _trace
    if trace is not None:
        with trace.lock:
            trace.turn += 1


def ms_since(started: float) -> float:
    """Milliseconds since a ``time.perf_counter()`` reading."""
    return round((time.perf_counter() - started) * 1000, 1)


def trace_engine(engine: Any) -> None:
    """Report the exact prompt, reply and timing of each ``engine.generate``."""
    generate = engine.generate

    def traced(messages: Any, **kwargs: Any) -> Any:
        prompt = [
            {
                "role": getattr(m.role, "value", str(m.role)),
                "content": m.content,
                "tool_calls": [
                    {"name": c.name, "arguments": c.arguments}
                    for c in getattr(m, "tool_calls", None) or []
                ],
            }
            for m in messages
        ]
        tools = [
            (t.get("function") or t).get("name", "?") if isinstance(t, dict) else str(t)
            for t in kwargs.get("tools") or []
        ]
        model = kwargs.get("model", "")
        emit("llm", "start", model=model, tools_offered=tools, prompt=prompt)
        started = time.perf_counter()
        try:
            result = generate(messages, **kwargs)
        except Exception as exc:
            emit("llm", "error", ms=ms_since(started), error=str(exc))
            raise
        reply = result if isinstance(result, dict) else {"content": str(result)}
        emit(
            "llm",
            "done",
            ms=ms_since(started),
            model=model,
            text=reply.get("content", ""),
            tool_calls=reply.get("tool_calls") or [],
            finish_reason=reply.get("finish_reason", ""),
            usage=reply.get("usage") or {},
        )
        return result

    engine.generate = traced


def trace_bus(bus: Any) -> None:
    """Report tool calls and anything security blocked or changed."""
    from openjarvis.core.events import EventType

    def on_tool_end(event: Any) -> None:
        emit(
            "tool",
            "done" if event.data.get("success") else "error",
            ms=round(event.data.get("latency", 0) * 1000, 1),
            tool=event.data.get("tool"),
            result=event.data.get("result"),
        )

    bus.subscribe(EventType.TOOL_CALL_START, lambda e: emit("tool", "start", **e.data))
    bus.subscribe(EventType.TOOL_CALL_END, on_tool_end)
    for kind in (
        EventType.TOOL_TIMEOUT,
        EventType.SECURITY_ALERT,
        EventType.SECURITY_BLOCK,
        EventType.CAPABILITY_DENIED,
        EventType.RATE_LIMITED,
        EventType.TAINT_VIOLATION,
        EventType.LOOP_GUARD_TRIGGERED,
    ):
        bus.subscribe(kind, lambda e: emit("guard", e.event_type.value, details=e.data))


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        trace = _trace
        port = self.server.server_address[1]
        if trace is None or self.headers.get("Host") not in (
            f"127.0.0.1:{port}",
            f"localhost:{port}",
        ):
            self.send_error(403)
            return
        url = urlsplit(self.path)
        if url.path == "/":
            page = Path(__file__).with_name("voice_debug.html").read_bytes()
            self._reply(page, "text/html; charset=utf-8")
        elif url.path == "/events":
            try:
                after = int(parse_qs(url.query).get("after", ["0"])[0])
            except ValueError:
                self.send_error(400)
                return
            with trace.lock:
                events = [text for event_id, text in trace.events if event_id > after]
                samples = list(trace.samples)
            head = json.dumps(
                {"session": trace.session, "now": time.time(), "samples": samples}
            )
            body = f'{head[:-1]}, "events": [{",".join(events)}]}}'
            self._reply(body.encode(), "application/json")
        elif url.path.startswith("/audio/"):
            name = url.path.removeprefix("/audio/")
            with trace.lock:
                audio = trace.recordings.get(int(name)) if name.isdecimal() else None
            if audio is None:
                self.send_error(404)
            else:
                self._reply(audio, "audio/wav")
        else:
            self.send_error(404)

    def _reply(self, body: bytes, content_type: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: Any) -> None:
        """Keep request logs out of the chat terminal."""


def start(port: int = _PORT) -> str:
    """Start tracing and serve the page; returns its URL."""
    global _trace
    stop()
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), _Handler)
    except OSError:  # port taken, e.g. by another chat
        server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.daemon_threads = True
    _trace = _Trace(server)
    threading.Thread(
        target=server.serve_forever, name="voice-debug", daemon=True
    ).start()
    return f"http://127.0.0.1:{server.server_address[1]}/"


def stop() -> None:
    global _trace
    trace, _trace = _trace, None
    if trace is not None:
        trace.server.shutdown()
        trace.server.server_close()
