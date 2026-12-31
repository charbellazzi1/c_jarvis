"""Timing behavior for microphone silence detection."""

from __future__ import annotations

import struct
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from openjarvis.speech import voice_io
from openjarvis.speech.voice_io import (
    play_audio_file,
    record_until_silence,
    wait_for_wake_word,
)


class _FakeStream:
    def __init__(self, frames: list[bytes]) -> None:
        self.frames = iter(frames)
        self.reads = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return None

    def read(self, chunk: int):
        self.reads += 1
        return next(self.frames), False


def _install_audio(monkeypatch, stream: _FakeStream) -> None:
    fake_sd = SimpleNamespace(RawInputStream=lambda **kwargs: stream)
    monkeypatch.setitem(sys.modules, "numpy", SimpleNamespace())
    monkeypatch.setitem(sys.modules, "sounddevice", fake_sd)


def test_initial_silence_stops_at_startup_timeout(monkeypatch) -> None:
    silence = bytes(1024 * 2)
    stream = _FakeStream([silence] * 30)
    _install_audio(monkeypatch, stream)

    record_until_silence(
        sample_rate=1024,
        startup_silence_seconds=2,
        max_seconds=30,
    )

    assert stream.reads == 2


def test_post_speech_uses_normal_silence_window(monkeypatch) -> None:
    speech = struct.pack("1024h", *([1000] * 1024))
    silence = bytes(1024 * 2)
    stream = _FakeStream([speech, silence, silence, silence])
    _install_audio(monkeypatch, stream)

    record_until_silence(
        sample_rate=1024,
        silence_seconds=2,
        startup_silence_seconds=1,
        max_seconds=30,
    )

    assert stream.reads == 3


def test_loud_background_noise_does_not_keep_recording(monkeypatch) -> None:
    np = pytest.importorskip("numpy")
    loud = np.full(1024, 2000, dtype=np.int16).tobytes()  # e.g. music on a TV
    stream = _FakeStream([loud] * 400)
    monkeypatch.setitem(
        sys.modules,
        "sounddevice",
        SimpleNamespace(RawInputStream=lambda **kwargs: stream),
    )
    detector = Mock()
    detector.predict.side_effect = [0.9] * 10 + [0.1] * 390  # 10 frames of voice
    monkeypatch.setattr(voice_io, "load_speech_detector", lambda: detector)

    record_until_silence(silence_seconds=1.5)

    detector.reset_states.assert_called_once()
    assert stream.reads == 10 + int(1.5 * 16000 / 1024)


def _install_playback(monkeypatch, read):
    device = SimpleNamespace(play=Mock(), wait=Mock(), stop=Mock())
    monkeypatch.setitem(sys.modules, "sounddevice", device)
    monkeypatch.setitem(sys.modules, "soundfile", SimpleNamespace(read=read))
    return device


def test_play_audio_file_uses_the_decoded_sample_rate(tmp_path, monkeypatch):
    samples = object()
    read = Mock(return_value=(samples, 44100))
    device = _install_playback(monkeypatch, read)
    path = tmp_path / "digest.mp3"

    play_audio_file(path)

    read.assert_called_once_with(str(path), dtype="float32")
    device.play.assert_called_once_with(samples, 44100)
    device.wait.assert_called_once()
    device.stop.assert_called_once()


def test_play_audio_file_does_not_treat_decode_failures_as_raw_pcm(monkeypatch):
    device = _install_playback(
        monkeypatch, Mock(side_effect=RuntimeError("unsupported audio"))
    )
    with pytest.raises(RuntimeError, match="unsupported audio"):
        play_audio_file("invalid.mp3")
    device.play.assert_not_called()


@pytest.mark.parametrize(
    "failure", [RuntimeError("device failed"), KeyboardInterrupt()]
)
def test_play_audio_file_stops_on_failure_or_interrupt(monkeypatch, failure):
    device = _install_playback(monkeypatch, Mock(return_value=(object(), 16000)))
    device.wait.side_effect = failure
    with pytest.raises(type(failure)):
        play_audio_file("digest.wav")
    device.stop.assert_called_once()


def test_wait_for_wake_word_returns_on_first_frame_over_threshold(monkeypatch):
    frame = bytes(1280 * 2)
    stream = _FakeStream([frame] * 10)
    monkeypatch.setitem(
        sys.modules,
        "sounddevice",
        SimpleNamespace(RawInputStream=lambda **kwargs: stream),
    )
    monkeypatch.setitem(
        sys.modules,
        "numpy",
        SimpleNamespace(frombuffer=lambda data, dtype: data, int16="int16"),
    )
    detector = Mock()
    detector.predict.side_effect = [
        {"hey_jarvis": 0.1},
        {"hey_jarvis": 0.49},
        {"hey_jarvis": 0.5},
    ]

    wait_for_wake_word(detector, threshold=0.5)

    # Stale audio from the previous turn is cleared before listening.
    detector.reset.assert_called_once()
    assert stream.reads == 3


def test_openwakeword_is_imported_by_one_thread_at_a_time():
    """Importing it from two threads at once fails with a circular import."""
    pytest.importorskip("openwakeword")
    code = """
import threading
from openjarvis.speech import voice_io
import_vad = threading.Thread(target=voice_io.load_speech_detector)
import_vad.start()
try:
    voice_io.load_wake_detector("/missing.onnx")
except (AttributeError, ImportError, RuntimeError) as exc:
    raise SystemExit(f"import failed: {exc}")
except Exception:
    pass  # no such model, or no network: the import itself worked
import_vad.join()
"""
    # In a new process, because the import only happens once in each.
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60
    )
    assert done.returncode == 0, done.stderr


def test_voice_detector_is_retried_until_its_file_has_arrived(monkeypatch):
    loads = []

    def vad():
        loads.append(1)
        if len(loads) == 1:
            raise FileNotFoundError("still downloading")
        return "detector"

    monkeypatch.setattr(voice_io, "_speech_detector", None)
    monkeypatch.setitem(sys.modules, "openwakeword", SimpleNamespace())
    monkeypatch.setitem(sys.modules, "openwakeword.vad", SimpleNamespace(VAD=vad))

    results = [voice_io.load_speech_detector() for _ in range(3)]

    assert results == [None, "detector", "detector"]
    assert len(loads) == 2  # loaded once it works, then reused


def test_voice_model_is_attached_to_the_wake_model(monkeypatch, tmp_path):
    model_module = pytest.importorskip("openwakeword.model")
    import openwakeword.utils

    seen = {}
    monkeypatch.setattr(model_module, "Model", lambda **kwargs: seen.update(kwargs))
    monkeypatch.setattr(openwakeword.utils, "download_models", lambda **_: None)
    voice = tmp_path / "voice.pkl"
    voice.write_bytes(b"")

    voice_io.load_wake_detector("hey_jarvis", voice_model=str(voice))
    assert seen["custom_verifier_models"] == {"hey_jarvis": str(voice)}

    # Falling back to the stock model in silence would hide the mistake.
    with pytest.raises(RuntimeError, match="not found"):
        voice_io.load_wake_detector("hey_jarvis", voice_model=str(tmp_path / "no.pkl"))
