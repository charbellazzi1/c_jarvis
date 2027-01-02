# What this fork adds to OpenJarvis

**c_jarvis** is a fork of [open-jarvis/OpenJarvis](https://github.com/open-jarvis/OpenJarvis). It turns
the `jarvis chat` command into a hands-free voice assistant that can handle email, calendar, weather and
news. This file lists everything we added; each part links to a page that says how it works and where the
code is.

The Python package, the `jarvis` command and the import paths are still named `openjarvis`.

- **Forked from:** upstream commit `6b870bf2` (2026-12-21)
- **Covers:** `main` as of 2027-01-02
- **See the full diff:** `git diff 6b870bf2..main`

## What we added

| Part | What it does | Main code |
|---|---|---|
| [Setup](docs/fork/setup.md) | Install it, and the settings we use | `pyproject.toml`, `config.toml` |
| [Wake word and conversation](docs/fork/wake-word.md) | "Hey Jarvis", beeps, interrupting or silencing a reply, follow-up questions | [`_voice_chat.py`](src/openjarvis/cli/_voice_chat.py), [`voice_io.py`](src/openjarvis/speech/voice_io.py) |
| [Your voice only](docs/fork/wake-word.md#recording-your-voice) | Tunes the wake word to you and ignores other voices | [`voice_match.py`](src/openjarvis/speech/voice_match.py), [`train_wake_voice.py`](scripts/train_wake_voice.py) |
| [Chat history](docs/fork/chat-history.md) | Saves conversations with every model call, and a page to read them | [`_chat_log.py`](src/openjarvis/cli/_chat_log.py), [`chat_history.py`](scripts/chat_history.py) |
| [Listening](docs/fork/listening.md) | Knows when you stop talking in a noisy room; fewer misheard words | [`voice_io.py`](src/openjarvis/speech/voice_io.py) |
| [Speaking](docs/fork/speaking.md) | Kokoro voices without PyTorch; no "asterisk" read aloud; starts sooner | [`kokoro_onnx_tts.py`](src/openjarvis/speech/kokoro_onnx_tts.py) |
| [Debug page](docs/fork/debug-page.md) | Shows every step live in the browser, from wake word to reply | [`voice_debug.py`](src/openjarvis/core/voice_debug.py) |
| [Starting at login](docs/fork/autostart.md) | Runs Jarvis in the background from login, one at a time | [`jarvis-voice.service`](deploy/systemd/jarvis-voice.service) |
| [Spoken confirmation](docs/fork/confirmation.md) | Asks "yes or no?" aloud before a tool acts; understands corrections | [`_stubs.py`](src/openjarvis/tools/_stubs.py), [`_voice_chat.py`](src/openjarvis/cli/_voice_chat.py) |
| [Timer](docs/fork/timer.md) | Countdown timers that ring on the computer | [`timer.py`](src/openjarvis/tools/timer.py) |
| [Reminders](docs/fork/reminders.md) | Reminders for a date and time, said aloud and kept after a restart | [`reminder.py`](src/openjarvis/tools/reminder.py) |
| [Email](docs/fork/email.md) | Writes drafts, summarizes unread mail, finds one email | [`email_draft.py`](src/openjarvis/tools/email_draft.py), [`unread_email.py`](src/openjarvis/tools/unread_email.py) |
| [Calendar](docs/fork/calendar.md) | Reads events, works out free time, adds, moves and removes events after a "yes" | [`calendar.py`](src/openjarvis/tools/calendar.py) |
| [Weather, news and briefing](docs/fork/weather-and-news.md) | Weather and headlines without API keys; a morning briefing | [`forecast.py`](src/openjarvis/tools/forecast.py), [`news.py`](src/openjarvis/tools/news.py) |
| [Documents, apps and screen](docs/fork/desktop.md) | Writes long answers in Mousepad, opens apps, answers questions about your screen | [`desktop.py`](src/openjarvis/tools/desktop.py) |
| [Gemini errors](docs/fork/gemini-errors.md) | Retries when Google is busy; says failures aloud | [`cloud.py`](src/openjarvis/engine/cloud.py) |

## How a voice request travels

```text
microphone
  → wake word            wait_for_wake_word()      speech/voice_io.py
  → record until quiet   record_until_silence()    speech/voice_io.py
  → speech to text       faster-whisper            (upstream)
  → agent and model      OrchestratorAgent         (upstream; must be set in the config)
      ⇄ tools            tools/*.py                may ask "yes or no?" first
  → plain words          _speakable()              cli/_voice_chat.py
  → text to speech       kokoro_onnx               speech/kokoro_onnx_tts.py
  → speakers, then listen again for a follow-up
```

The loop that ties it together is in [`chat_cmd.py`](src/openjarvis/cli/chat_cmd.py).

## Upstream files we changed

Useful when merging a newer OpenJarvis. Every other file we added is new.

| File | What changed |
|---|---|
| `pyproject.toml`, `uv.lock` | `voice-lite` extra; drops `tflite-runtime` |
| `README.md`, `mkdocs.yml` | Link to this file; keeps `docs/fork/` out of the website |
| `src/openjarvis/cli/chat_cmd.py` | `--wake`, `--debug`, spoken confirmation, follow-ups, spoken errors |
| `src/openjarvis/cli/_voice_chat.py` | Wake word, follow-ups, confirmation, plain-word speech, interrupting |
| `src/openjarvis/speech/voice_io.py` | Voice detection, wake word listening |
| `src/openjarvis/speech/__init__.py`, `_tts_discovery.py` | Register `kokoro_onnx`; warn when the chosen voice is unavailable |
| `src/openjarvis/core/config.py` | New `[speech]` settings |
| `src/openjarvis/engine/ollama.py`, `_discovery.py` | `think` setting; returns the thinking |
| `src/openjarvis/engine/cloud.py` | Gemini retries; thinking summaries |
| `src/openjarvis/agents/orchestrator.py` | Asks again when the model answers with nothing |
| `src/openjarvis/tools/_stubs.py` | `confirmation_prompt()` and `Declined` |
| `src/openjarvis/tools/__init__.py` | Load our tools |
| `src/openjarvis/tools/web_search.py` | Tells the model it can open pages; replaces links that cannot be opened |
| `src/openjarvis/security/capabilities.py` | Permissions for our tools |
| `tests/cli/test_chat_cmd.py`, `tests/speech/test_voice_io.py`, `tests/speech/test_voice_streaming.py` | Tests for the above |

## Rules to keep when changing things

- **Reading is separate from acting.** `unread_email` and `calendar` only read. A tool that saves, sends or
  deletes something outside Jarvis needs [spoken confirmation](docs/fork/confirmation.md). `timer`,
  `reminder` and `email_draft` do not ask, on purpose: a timer or reminder is easy to cancel, and a draft is only opened, not sent.
- **Tools must not claim what they did not do.** Without a real tool, the model said it had set a timer.
  Tool results and descriptions say plainly what was and was not saved.
- **Text from outside is untrusted.** Emails, invitations and headlines are written by strangers. Those
  tools set `is_local = False`, so their output is scanned for prompt injection. Suspicious text is not
  blocked: it reaches the model wrapped in a warning.
- **Behavior goes in the config**, not in the code, when a user may want to change it.

## Adding a tool

1. Create `src/openjarvis/tools/your_tool.py`: a `BaseTool` class with `@ToolRegistry.register("name")`,
   a `spec` and `execute()`. [`timer.py`](src/openjarvis/tools/timer.py) is a small example.
2. Add the module to `_BUILTIN_TOOL_MODULES` in [`tools/__init__.py`](src/openjarvis/tools/__init__.py).
3. Add it to `DEFAULT_TOOL_CAPABILITIES` in
   [`security/capabilities.py`](src/openjarvis/security/capabilities.py). A test fails if you forget.
4. If it saves, sends or deletes something outside Jarvis, set `requires_confirmation=True` and write `confirmation_prompt()`.
5. Turn it on in `~/.openjarvis/config.toml`, under `[tools] enabled`, and restart Jarvis.
6. Add tests in `tests/tools/`, and a row and a page here.

## Running the tests

```bash
uv sync --inexact --extra dev      # once, installs pytest and ruff
uv run pytest tests/ -q -m "not live and not cloud and not hub"
uv run ruff check src/ tests/
```

Known problems that also happen on the original code, seen on our Linux laptop:

- Three `test_local_engine_vendor_model_names_are_not_cloud` tests fail.
- `tests/install/test_doctor_bg.py` and the `whatsapp_baileys` channel tests can hang. The WhatsApp ones
  run `npm install`, which is very slow on a poor connection.

## Licenses to check before any commercial use

- OpenJarvis is Apache 2.0. Its license does not give rights to the OpenJarvis name or logo.
- openWakeWord's code is Apache 2.0, but its ready-made models, including `hey_jarvis`, are
  **CC BY-NC-SA 4.0 (non-commercial)**. A product needs its own wake word model.
- Open-Meteo's free weather service is for **non-commercial** use.

## Keeping this up to date

When you add or change a part, update its page, the tables above and the "Covers" date in the same
pull request.
