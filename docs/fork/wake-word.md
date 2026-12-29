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
  without "Jarvis". It then listens as after any reply, so you can correct it. "Stop" again ends the conversation.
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

**Barge-in.** While a reply plays, `_watch_for_barge_in()` listens on a second thread and stops playback
if it hears the wake word.

**Stop phrases.** openWakeWord only knows "hey Jarvis", so `_watch_for_stop_phrase()` runs Whisper on the last 2
seconds of microphone audio, over and over, while a reply plays. This costs CPU during replies only. The microphone also
hears the reply, so a phrase that is in the reply's own text is ignored for that reply. It runs only with the local
`faster-whisper`, so replies are never sent to a cloud service. During a yes/no question, "stop" means no.

**Beeps.** `play_beep()` returns at once and recording starts while it sounds, so a request said in one breath with the
wake word is not delayed. The voice detector does not take the beeps for speech.

**Warm-up.** Loading the speech models can take many seconds. Upstream's `VoiceSession.warm_up()` loads them in
the background at startup. We made it always run in wake mode and also load the voice detector. The wake
word model is separate: it loads just before the first wait. Both use openWakeWord, which breaks when two
threads import it at once, so `_openwakeword_lock` in `voice_io.py` makes them take turns.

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
