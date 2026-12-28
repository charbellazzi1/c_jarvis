# Listening

[← Everything we added](../../FORK.md)

Changes that make recording and speech recognition work in a real, noisy room.

## Knowing when you stop talking

**Problem.** Upstream stops recording when the sound drops below a fixed loudness (500). Our room was
around 2000, so every recording ran to the 30-second maximum.

**Fix.** `record_until_silence()` now asks a voice detector (Silero) whether someone is *speaking*, instead
of how loud it is. A sound
counts as speech at a probability of 0.6 or more (`_SPEECH_PROBABILITY`). Without the detector, it falls
back to loudness.

The detector's model file is downloaded with the wake word models, the first time `--wake` runs. Until it is
there, recording uses loudness, and a failed load is remembered until Jarvis restarts. So restart after the
first `--wake` run. With only `--voice`, the file is never downloaded.

If nobody speaks, the function returns empty audio and nothing is transcribed, because Whisper tends to
invent words from noise.

## Hearing the right words

- **`hotwords`**: a sentence of words you often say, passed to Whisper as a hint. "Weather" went from 1 of
  4 to 4 of 4 correct in our recordings. Upstream backends already accepted hotwords; voice chat now sends
  them.
- **A fixed `language`**: in noise, automatic detection took English for other languages.
- **Whisper `small` instead of `base`**: 6 of 6 of our test recordings were right, against 3 of 6. It
  takes about 0.75 s per request on our CPU, against about 0.25 s.

Hint words can backfire on very short answers: "yeah" became "Yeah, brother". So yes/no questions use
their own hint, described in [Spoken confirmation](confirmation.md).

## Where

| Code | File |
|---|---|
| `load_speech_detector()`, `record_until_silence()`, `_SPEECH_PROBABILITY` | [`speech/voice_io.py`](../../src/openjarvis/speech/voice_io.py) |
| Passing `hotwords` to the speech backend, in `record_voice()` | [`cli/_voice_chat.py`](../../src/openjarvis/cli/_voice_chat.py) |
| `hotwords` setting | [`core/config.py`](../../src/openjarvis/core/config.py) |
| Tests: `test_loud_background_noise_does_not_keep_recording`, `test_hotwords_reach_only_backends_that_support_them` | [`tests/speech/test_voice_io.py`](../../tests/speech/test_voice_io.py), [`tests/cli/test_chat_cmd.py`](../../tests/cli/test_chat_cmd.py) |

## Limits

- The 0.6 threshold and the accuracy numbers come from a handful of recordings of one person on one laptop.
- English only for now. Whisper `small` did not understand our one Lebanese Arabic test.
- We tried noise cancelling (PipeWire with WebRTC). The noise dropped, but `base` did not understand us
  better, so it is not used.
