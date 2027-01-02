# Setup

[← Everything we added](../../FORK.md)

How to run the voice assistant the way we use it. Built and tried on Ubuntu with Python 3.13.

## Install

```bash
sudo apt install libportaudio2          # microphone and speakers
uv sync --inexact --extra speech --extra voice-lite --extra inference-google
```

Use `--inexact`, or `uv` removes packages that other extras installed. `inference-google` is the Gemini
library: without it, Gemini is unavailable even with a key.

`voice-lite` is our extra in [`pyproject.toml`](../../pyproject.toml): openWakeWord, onnxruntime,
kokoro-onnx and the audio libraries, **without PyTorch**. openWakeWord asks for `tflite-runtime`, which has no build for Python
3.13, so `[tool.uv] override-dependencies` drops it. We only use its ONNX models.

Then download the two voice files (about 115 MB). They are not fetched automatically:

```bash
BASE=https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0
DIR=~/.openjarvis/models/kokoro-onnx
curl -L --create-dirs -o $DIR/kokoro-v1.0.int8.onnx $BASE/kokoro-v1.0.int8.onnx
curl -L --create-dirs -o $DIR/voices-v1.0.bin $BASE/voices-v1.0.bin
```

The wake word and Whisper models download themselves on first use.

## Settings

In `~/.openjarvis/config.toml`. Jarvis reads it only when it starts.

```toml
[engine]
default = "cloud"

[intelligence]
default_model = "gemini-3.5-flash-lite"   # needs GEMINI_API_KEY (or GOOGLE_API_KEY) set

[agent]
default_agent = "orchestrator"            # the default agent, "simple", cannot use tools

[tools]
enabled = ["web_search", "timer", "reminder", "email_draft", "unread_email", "calendar", "calendar_add", "calendar_change", "forecast", "news", "write_document", "open_app", "look_at_screen"]

[speech]
model = "small"                           # Whisper size
language = "en"
device = "cpu"
compute_type = "int8"
hotwords = "Jarvis, weather, set a timer, email, calendar, reminder, music, news."
tts_backend = "kokoro_onnx"
voice_speed = 1.1
```

Settings we added to `[speech]` (defined in `SpeechConfig`,
[`core/config.py`](../../src/openjarvis/core/config.py)):

| Setting | Default | Meaning |
|---|---|---|
| `hotwords` | empty | Words you often say, so they are misheard less |
| `[engine.ollama] think` | `false` | Let Qwen think before answering. Raise `[intelligence] max_tokens` too (we use 4096) |
| `wake_model` | `hey_jarvis` | openWakeWord model name, or a path to an `.onnx` file |
| `wake_threshold` | `0.5` | 0 to 1. Raise it if Jarvis wakes by accident |
| `wake_voice_model` | empty | File from `scripts/train_wake_voice.py` that tunes the wake word to your voice |
| `voice_profile` | empty | File from the same script. Requests in another voice are then ignored |
| `voice_match_threshold` | `0.3` | Lower it if Jarvis ignores you, raise it if it answers others |
| `barge_in` | `true` | Saying the wake word or a stop phrase cuts off a reply |
| `follow_up_seconds` | `6.0` | How long it keeps listening after a reply. `0` turns it off |
| `save_chats` | `false` | Save voice conversations on this computer ([details](chat-history.md)) |
| `beeps` | `true` | Beep when it starts listening and when it heard you (`--wake` only) |

## Personal files

All in `~/.openjarvis/`, never in the repository:

| File | Used for |
|---|---|
| `SOUL.md` | How Jarvis talks, and the [morning briefing](weather-and-news.md#morning-briefing) |
| `USER.md` | Facts about you, such as your town for weather questions |
| `contacts.toml` | Names and addresses for [email drafts](email.md) |

Email and calendar also need your accounts in **Settings → Online Accounts** (GNOME).

## Run

```bash
uv run jarvis chat --wake           # hands-free
uv run jarvis chat --wake --debug   # with the live debug page
uv run jarvis chat --voice          # press Enter to speak
```

## Privacy

With a cloud model, everything Jarvis is asked, and everything its tools return, goes to that provider.
That includes email text and calendar events. Google's
[terms](https://ai.google.dev/gemini-api/terms) for the **free** Gemini plan say the content may be used
to improve its products and read by human reviewers, and ask you not to submit personal information.
