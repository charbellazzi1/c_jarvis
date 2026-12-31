# Wake word and conversation

[← Everything we added](../../FORK.md)

Upstream had `jarvis chat --voice`: press Enter, speak, hear the reply. We added `--wake`, which needs no
keyboard.

## What it does

- Waits for "hey Jarvis", then listens to the request.
- After a reply, keeps listening for 6 seconds, so you can continue without the wake word.
- Goes back to waiting after silence, or a goodbye such as "thanks" or "that's it for now".
- Saying the wake word during a reply cuts it off and starts listening ("barge-in").
- Saying "stop", "stop talking", "shut up", "be quiet" or "that's enough" during a reply silences it, with or
  without "Jarvis". It then listens as after any reply, so you can correct it. It never ends the conversation; "end conversation" or "go to sleep" does.
- Beeps: rising = awake, speak now; falling = heard you, working on it; soft single = anything else?

## How it works

**Wake word.** openWakeWord scores every 80 ms of microphone audio on the CPU. A score at or above
`wake_threshold` wakes Jarvis. The detector is reset before each wait, or the end of the last "Jarvis"
would trigger it again.

**The loop.** `chat_cmd.py` chooses how to get the next request:

| Situation | Function |
|---|---|
| The wake word just interrupted a reply | `record_voice()` straight away |
| A reply just finished | `record_voice(follow_up=True)` |
| Otherwise | `read_wake_input()`: wait for the wake word, then record |

**Goodbyes.** `_GOODBYES` lists short phrases that end the conversation, but do not quit Jarvis. They count
only while it is listening for a follow-up. Punctuation, "Jarvis" and a leading word such as
"okay" or "fine" are ignored, but the rest must match exactly, so "no, what about Friday?" is still a question. Whisper
also tends to hear "you" and "thank you" in plain noise, and the list catches those too.

**Ending phrases.** `_END_PHRASES` ("end conversation", "stop listening", "go to sleep", "goodbye Jarvis"...) end the conversation
at any point, also during a reply. "No" or "nah" in front is ignored. "Stop" and "shut up" are different: they only silence the reply.

**Barge-in.** While a reply plays, `_watch_for_barge_in()` listens on a second thread and stops playback
if it hears the wake word.

**Stop phrases.** openWakeWord only knows "hey Jarvis", so `_watch_for_stop_phrase()` runs Whisper on the last 2
seconds of microphone audio, over and over, while a reply plays. This costs CPU during replies only. The microphone also
hears the reply, so a phrase that is in the reply's own text is ignored for that reply. It runs only with the local
`faster-whisper`, so replies are never sent to a cloud service. During a yes/no question, "stop" means no. On its own after a reply, it does not end the
conversation: `record_voice()` listens again, because it was often meant for the reply that just finished.

**Beeps.** `play_beep()` returns at once and recording starts while it sounds, so a request said in one breath with the
wake word is not delayed. The voice detector does not take the beeps for speech.

**Warm-up.** Loading the speech models can take many seconds. Upstream's `VoiceSession.warm_up()` loads them in
the background at startup. We made it always run in wake mode and also load the voice detector. The wake
word model is separate: it loads just before the first wait. Both use openWakeWord, which breaks when two
threads import it at once, so `_openwakeword_lock` in `voice_io.py` makes them take turns.

## Recording your voice

`scripts/wake_recorder.py` opens a local page with Record and Stop buttons, for clips that tune the wake word to one voice:
"hey Jarvis" in several ways, the same person saying other things, and other people talking (it asks if everyone agrees).
Each clip can be played or deleted, and shows its length, the current model's score and likely problems. Clips stay in
`~/.openjarvis/wake-recordings/`. The background Jarvis is paused until you click Finish. 
```bash
.venv/bin/python scripts/wake_recorder.py
```

Then train, and set `wake_voice_model` to the file it saves:

```bash
.venv/bin/python scripts/train_wake_voice.py
```

This makes a small second model with openWakeWord's "custom verifier". The stock model only has to find a sound slightly
likely (0.1); the second model then gives the score that is compared with `wake_threshold`. Kokoro voices saying similar
words stand in for other people, plus any family clips. The script prints results on clips kept out of training. First run
(37 clips, one voice): heard 32 instead of 23, woken by other speech 2 times instead of 6 in 5 minutes. It has not been
measured on real family talk or Arabic. The file is a pickle: only load one you made yourself.

**Answering one voice only.** The script also saves a voice profile. With `voice_profile` set, `_is_my_voice()` compares each
request and follow-up with it before Whisper runs, and drops other voices, so nothing of theirs is transcribed or sent. A
follow-up keeps listening for what is left of its time. The log shows each score. Yes/no answers accept any voice, because a lone
"yes" is too short to judge. It is not security: a recording of the right voice passes. In tests with 14 synthetic voices none
passed; about 4% of the user's own 1-second clips were refused, and none of 1.5 seconds or more. Real other people are untested.
Needs `~/.openjarvis/models/speaker/campplus.onnx` (29 MB): `wespeaker_en_voxceleb_CAM++.onnx` from the
[sherpa-onnx releases](https://github.com/k2-fsa/sherpa-onnx/releases/tag/speaker-recongition-models). Its training data
(VoxCeleb) needs a license check before commercial use. Code: [`voice_match.py`](../../src/openjarvis/speech/voice_match.py).

The page only listens on this computer, and other websites cannot use it to reach the microphone or the clips.

## Where

| Code | File |
|---|---|
| `load_wake_detector()`, `wait_for_wake_word()`, `stop_playback()`, `play_beep()` | [`speech/voice_io.py`](../../src/openjarvis/speech/voice_io.py) |
| `read_wake_input()`, `record_voice()`, `_GOODBYES`, `_watch_for_barge_in()`, `_STOP_PHRASES`, `_watch_for_stop_phrase()`, `VoiceSession` | [`cli/_voice_chat.py`](../../src/openjarvis/cli/_voice_chat.py) |
| `--wake` and the main loop (`barged_in`, `follow_up`) | [`cli/chat_cmd.py`](../../src/openjarvis/cli/chat_cmd.py) |
| Tests | [`tests/cli/test_chat_cmd.py`](../../tests/cli/test_chat_cmd.py), [`tests/speech/test_voice_io.py`](../../tests/speech/test_voice_io.py), [`tests/speech/test_voice_streaming.py`](../../tests/speech/test_voice_streaming.py) |

Settings: `wake_model`, `wake_threshold`, `barge_in`, `follow_up_seconds`, `beeps` ([Setup](setup.md#settings)).

## Limits

- The phrase is "hey Jarvis". openWakeWord has no ready-made model for just "Jarvis"; one would have to
  be found or trained, then set as `wake_model`.
- The ready-made model is for non-commercial use only.
- A TV or another person talking during the 6 seconds can be taken as a follow-up.
- In `--wake` mode you cannot type, so slash commands do not work. Stop it with Ctrl-C.
- A microphone or wake word model error ends the whole chat.
- Stop phrases must be louder than Jarvis at the microphone. In a test with mixed audio files, all worked at twice
  Jarvis's level, about 6 in 10 at the same level, and few below it. Headphones avoid the problem.
- Goodbyes that are not in the list are answered instead.
