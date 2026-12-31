# Chat history

[← Everything we added](../../FORK.md)

With `save_chats = true` under `[speech]`, every answered voice request is saved in `~/.openjarvis/chat-history/`.

```bash
.venv/bin/python scripts/chat_history.py   # read them in the browser
```

## What is saved

One `YYYY-MM-DD.jsonl` file a day, one line per exchange:

| Field | Meaning |
|---|---|
| `time`, `conversation` | When, and which conversation (its start time) |
| `voice_score` | How much the voice matched the profile |
| `user`, `reply` | What Whisper heard, and the answer |
| `calls` | Every model call: `messages` it was given (instructions, history, tool results), `tools` file, `output` (`thinking`, `content`, `tool_calls`), `usage`, `seconds` |

Tool descriptions are long, so each version is saved once as `tools-<hash>.json`. Ignored voices, failed requests and audio are
not saved.

## Good to know

- **Private:** files are readable by this user only and are not sent anywhere. They can contain emails and calendar
  events. To forget a day, delete its file and run the script again.
- **Thinking** is empty with `gemini-3.5-flash-lite`: by default it does not think first. When a Gemini model does,
  Google shares only a summary.
- **Training on it:** Google's [terms](https://ai.google.dev/gemini-api/terms) forbid using Gemini to develop models that compete with its
  services. Answers from an open model such as Qwen (Apache 2.0) avoid that question.
- `ChatLog.trace_engine()` wraps `engine.generate`, like the debug page does.
