# Speaking

[← Everything we added](../../FORK.md)

## Kokoro voices without PyTorch

Upstream's `kokoro` voice needs PyTorch, a download of 2 to 3 GB. `kokoro_onnx` is a new backend with the
same voices running on onnxruntime, with about 115 MB of model files.

- The class is registered with `@TTSRegistry.register("kokoro_onnx")` and added to the backend order after
  `kokoro`.
- The first letter of a voice name sets the accent or language: `bm_george` is British English, `af_heart`
  American English, `ff_siwis` French.
- If the model files are missing, voice chat skips this backend without saying why. It uses another voice, or
  says that none is available. Check the two files from [Setup](setup.md#install).

## Plain words

Models answer in markdown, and the voice used to read "asterisk asterisk". `_speakable()` parses the reply
and keeps only the words. Web addresses, code blocks and formatting symbols are dropped (the text of a
link is kept), `3 * 4` becomes "3 times 4", and list
items get a full stop so they are not run together. The terminal still shows the original.

If nothing is left to say, such as a reply that is only code, it says "The answer is on the screen."

## Starting sooner

Upstream already spoke sentence by sentence, preparing the next piece while the current one plays. We made
`_split_for_speech()` also cut the *first* piece at a comma, semicolon or colon, once it has at least 20
characters, because nothing can be heard until the first piece is ready.

## Where

| Code | File |
|---|---|
| `KokoroOnnxTTSBackend` | [`speech/kokoro_onnx_tts.py`](../../src/openjarvis/speech/kokoro_onnx_tts.py) |
| Backend order and default voice | [`speech/_tts_discovery.py`](../../src/openjarvis/speech/_tts_discovery.py), [`speech/__init__.py`](../../src/openjarvis/speech/__init__.py) |
| `_speakable()`, `_split_for_speech()`, `speak()` | [`cli/_voice_chat.py`](../../src/openjarvis/cli/_voice_chat.py) |
| Tests | [`tests/speech/test_kokoro_onnx_tts.py`](../../tests/speech/test_kokoro_onnx_tts.py), [`tests/speech/test_voice_streaming.py`](../../tests/speech/test_voice_streaming.py) |

Settings: `tts_backend = "kokoro_onnx"`, `voice_id`, `voice_speed`.

## Limits

- Kokoro has no Arabic voice.
