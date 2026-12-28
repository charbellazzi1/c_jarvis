# Debug page

[← Everything we added](../../FORK.md)

`jarvis chat --wake --debug` opens <http://127.0.0.1:8765/>. It shows each step live, with graphs of the
microphone and a log per turn. If port 8765 is taken, it uses another one and prints the address.

## What you can see

- Wake word score, including near misses (a peak of at least 0.2 that stayed under the threshold)
- Why a recording stopped, and the recording itself, to play back
- What Whisper heard, and how long it took
- The prompt, the model's reply and the tokens used. This is the prompt **before** the security layer hides
  email addresses and secrets, so the model may receive less than the page shows
- Every tool that ran, with its arguments, result and time
- Confirmation questions and whether they were approved. A call rejected before asking shows up only in the
  next prompt
- Anything the security layer blocked
- Errors at any step

## How it works

Code anywhere in the pipeline reports a step with one line:

```python
from openjarvis.core import voice_debug

voice_debug.emit("tool", "done", ms=120, tool="timer", result="...")
```

- `emit()` and `live()` do nothing until `--debug` calls `start()`, so normal runs pay almost nothing.
- `trace_engine()` wraps `engine.generate` to record prompts and replies. `trace_bus()` listens to
  OpenJarvis's event bus for tool and security events.
- The page asks `/events?after=<id>` for new steps, and `/audio/<id>` for a recording.
- Everything stays in memory: the last 5000 events and 30 recordings. Closing Jarvis clears it.
- Errors inside `emit()` are logged and ignored, so that debugging does not break the conversation.

To add a step, call `emit(stage, event, ...)`. To give it a readable sentence on the page, add a `case` in
`voice_debug.html`.

## Security

The page shows emails, calendar events and recordings of your voice. So the server listens only on this
computer (`127.0.0.1`), and it rejects requests with a foreign `Host` header, so a website you visit cannot
read it through your browser. There is no password: other programs on the same computer can read it.

## Where

| Code | File |
|---|---|
| Tracing and the local server | [`core/voice_debug.py`](../../src/openjarvis/core/voice_debug.py) |
| The page | [`core/voice_debug.html`](../../src/openjarvis/core/voice_debug.html) |
| `--debug` | [`cli/chat_cmd.py`](../../src/openjarvis/cli/chat_cmd.py) |
| Tests | [`tests/core/test_voice_debug.py`](../../tests/core/test_voice_debug.py) |
