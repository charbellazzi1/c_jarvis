"""Kokoro on ONNX Runtime: model-file checks and synthesis wiring."""

from __future__ import annotations

import io
import sys
from types import SimpleNamespace

import numpy as np
import soundfile as sf

from openjarvis.speech.kokoro_onnx_tts import KokoroOnnxTTSBackend


class _FakeKokoro:
    calls: list[dict] = []

    def __init__(self, model_path: str, voices_path: str) -> None:
        self.paths = (model_path, voices_path)

    def create(self, text, *, voice, speed, lang):
        _FakeKokoro.calls.append(
            {"text": text, "voice": voice, "speed": speed, "lang": lang}
        )
        return np.zeros(2400, dtype=np.float32), 24000

    def get_voices(self):
        return ["bm_george", "af_heart"]


def _install_fake(monkeypatch) -> None:
    _FakeKokoro.calls = []
    monkeypatch.setitem(sys.modules, "kokoro_onnx", SimpleNamespace(Kokoro=_FakeKokoro))


def test_missing_model_files_fail_health_with_download_hint(monkeypatch, tmp_path):
    _install_fake(monkeypatch)
    backend = KokoroOnnxTTSBackend(
        model_path=str(tmp_path / "kokoro-v1.0.int8.onnx"),
        voices_path=str(tmp_path / "voices-v1.0.bin"),
    )

    assert backend.health() is False
    try:
        backend._ensure_model()
    except RuntimeError as exc:
        assert "curl -L" in str(exc)
        assert "voices-v1.0.bin" in str(exc)
    else:  # pragma: no cover - the assertion above is the point
        raise AssertionError("missing model files must raise")


def test_synthesize_maps_voice_prefix_to_language_and_returns_wav(
    monkeypatch, tmp_path
):
    _install_fake(monkeypatch)
    model = tmp_path / "model.onnx"
    voices = tmp_path / "voices.bin"
    model.write_bytes(b"x")
    voices.write_bytes(b"x")
    backend = KokoroOnnxTTSBackend(model_path=str(model), voices_path=str(voices))

    assert backend.health() is True
    result = backend.synthesize("Good morning.", voice_id="bm_george", speed=1.1)

    assert _FakeKokoro.calls == [
        {"text": "Good morning.", "voice": "bm_george", "speed": 1.1, "lang": "en-gb"}
    ]
    audio, rate = sf.read(io.BytesIO(result.audio))
    assert rate == 24000 and len(audio) == 2400
    assert result.duration_seconds == 0.1


def test_missing_files_of_the_chosen_voice_are_reported(monkeypatch, tmp_path, caplog):
    from openjarvis.core.registry import TTSRegistry
    from openjarvis.speech import _tts_discovery, kokoro_onnx_tts

    _install_fake(monkeypatch)
    monkeypatch.setattr(kokoro_onnx_tts, "_model_dir", lambda: tmp_path)
    monkeypatch.setattr(_tts_discovery, "TTS_BACKEND_ORDER", ("kokoro_onnx",))
    monkeypatch.setattr(TTSRegistry, "contains", lambda key: key == "kokoro_onnx")
    monkeypatch.setattr(TTSRegistry, "get", lambda key: KokoroOnnxTTSBackend)

    assert _tts_discovery.get_tts_backend("kokoro_onnx") is None
    assert "curl -L" in caplog.text and "voices-v1.0.bin" in caplog.text

    caplog.clear()  # a fallback the user did not choose stays quiet
    assert _tts_discovery.get_tts_backend("openai_tts") is None
    assert not caplog.text
