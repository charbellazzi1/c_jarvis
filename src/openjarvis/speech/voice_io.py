"""Microphone recording with silence detection and audio playback helpers."""

from __future__ import annotations

import io
import logging
import threading
import time
import wave
from pathlib import Path
from typing import Callable

from openjarvis.core import voice_debug

logger = logging.getLogger(__name__)

_SAMPLE_RATE = 16000
_CHANNELS = 1
_CHUNK = 1024
_SILENCE_THRESHOLD = 500  # RMS below this → silence
_SPEECH_PROBABILITY = 0.6  # voice detector score at or above this → speech
_SILENCE_SECONDS = 1.5  # seconds of silence before auto-stop
_STARTUP_SILENCE_SECONDS = 5.0  # give up early if speech never begins
_MAX_RECORD_SECONDS = 30  # safety ceiling


def _rms(data: bytes) -> float:
    """Compute RMS amplitude of 16-bit PCM bytes."""
    import struct

    n = len(data) // 2
    if n == 0:
        return 0.0
    shorts = struct.unpack(f"{n}h", data[: n * 2])
    return (sum(s * s for s in shorts) / n) ** 0.5


_speech_detector: object | None = None
# openWakeWord fails with a circular import if two threads first import it at
# once: the warm-up loads the voice detector while the chat loads the wake word.
_openwakeword_lock = threading.Lock()


def load_speech_detector() -> object | None:
    """Load openWakeWord's Silero voice detector once, or return None.

    It tells a voice from music or fan noise, which loudness cannot: in a room
    louder than ``_SILENCE_THRESHOLD`` a recording would never see silence.

    A failure is not remembered: on a first run the model file may still be
    downloading along with the wake word models.
    """
    global _speech_detector
    if _speech_detector is not None:
        return _speech_detector
    try:
        with _openwakeword_lock:
            from openwakeword.vad import VAD

            _speech_detector = VAD()
    except Exception as exc:  # not installed, or its model file is missing
        logger.debug("Voice detector unavailable, using loudness: %s", exc)
    return _speech_detector


def _mic_name(sd: object) -> str:
    try:
        return str(sd.query_devices(kind="input")["name"])
    except Exception:  # only shown on the debug page
        return "unknown"


def record_until_silence(
    *,
    sample_rate: int = _SAMPLE_RATE,
    silence_threshold: int = _SILENCE_THRESHOLD,
    silence_seconds: float = _SILENCE_SECONDS,
    startup_silence_seconds: float = _STARTUP_SILENCE_SECONDS,
    max_seconds: float = _MAX_RECORD_SECONDS,
) -> bytes:
    """Record from the default microphone until the speaker goes quiet.

    Uses the voice detector when available, else loudness against
    ``silence_threshold``.

    Returns raw WAV bytes (16-bit mono), or empty bytes if nobody spoke.
    Raises RuntimeError if sounddevice is not installed.
    """
    try:
        import sounddevice as sd
    except ImportError:
        raise RuntimeError(
            "sounddevice is required for voice input. "
            "Install with: pip install sounddevice"
        )

    chunks_per_second = sample_rate / _CHUNK
    silence_chunks = int(silence_seconds * chunks_per_second)
    startup_silence_chunks = max(1, int(startup_silence_seconds * chunks_per_second))
    max_chunks = int(max_seconds * chunks_per_second)

    frames: list[bytes] = []
    silence_count = 0
    has_speech = False
    # The detector only accepts 16 kHz audio.
    detector = load_speech_detector() if sample_rate == _SAMPLE_RATE else None
    if detector is not None:
        import numpy as np

        detector.reset_states()
    speech_started_s = None
    peak = 0.0
    overflows = 0
    stopped = "max length"
    started = time.perf_counter()

    with sd.RawInputStream(
        samplerate=sample_rate,
        channels=_CHANNELS,
        dtype="int16",
        blocksize=_CHUNK,
    ) as stream:
        if voice_debug.enabled():
            voice_debug.emit("record", "start", mic=_mic_name(sd))
        for _ in range(max_chunks):
            raw, overflowed = stream.read(_CHUNK)
            overflows += bool(overflowed)
            data = bytes(raw)
            frames.append(data)

            amplitude = _rms(data)
            peak = max(peak, amplitude)
            if detector is not None:
                samples = np.frombuffer(data, dtype=np.int16)
                probability = float(detector.predict(samples, frame_size=512))
                is_speech = probability >= _SPEECH_PROBABILITY
            else:
                probability = None
                is_speech = amplitude > silence_threshold
            voice_debug.live(amplitude, speech=probability)
            if is_speech:
                if not has_speech:
                    speech_started_s = (len(frames) - 1) / chunks_per_second
                has_speech = True
                silence_count = 0
            elif not has_speech and len(frames) >= startup_silence_chunks:
                stopped = "no speech"
                break
            elif has_speech:
                silence_count += 1
                if silence_count >= silence_chunks:
                    stopped = "silence"
                    break

    audio = _frames_to_wav(frames, sample_rate)
    voice_debug.emit(
        "record",
        "end",
        audio=audio,
        ms=voice_debug.ms_since(started),
        seconds=len(frames) / chunks_per_second,
        stopped=stopped,
        speech_started_s=speech_started_s,
        trailing_silence_s=silence_count / chunks_per_second,
        peak=peak,
        detector="loudness" if detector is None else "voice",
        silence_threshold=silence_threshold,
        overflows=overflows,
    )
    # Speech models tend to invent words when given only noise.
    return audio if has_speech else b""


_WAKE_CHUNK = 1280  # openWakeWord scores 80 ms frames of 16 kHz audio
_NEAR_MISS_SCORE = 0.2  # debug page: report rejected peaks above this


def load_wake_detector(model: str, voice_model: str = "") -> object:
    """Load an openWakeWord detector for a pretrained name or a local .onnx path.

    ``voice_model`` is a file from scripts/train_wake_voice.py, tuned to one voice.
    Sounds that ``model`` finds even slightly likely are then scored by it instead.
    """
    try:
        with _openwakeword_lock:
            from openwakeword.model import Model
            from openwakeword.utils import download_models
    except ImportError:
        raise RuntimeError(
            "openwakeword is required for wake-word mode. "
            "Install with: uv sync --extra voice-lite"
        )

    path = Path(model).expanduser()
    if path.is_file():
        model = str(path)
    # Fetches the shared feature models plus the named pretrained model, once;
    # files already on disk are skipped. An empty list would download every
    # official model, so a custom path is passed too: it matches none of them.
    download_models(model_names=[model])
    if not voice_model:
        return Model(wakeword_models=[model], inference_framework="onnx")
    voice_path = Path(voice_model).expanduser()
    if not voice_path.is_file():
        raise RuntimeError(f"wake_voice_model not found: {voice_path}")
    return Model(
        wakeword_models=[model],
        inference_framework="onnx",
        custom_verifier_models={Path(model).stem: str(voice_path)},
    )


def wait_for_wake_word(
    detector: object,
    *,
    threshold: float = 0.5,
    sample_rate: int = _SAMPLE_RATE,
    stop: threading.Event | None = None,
    stage: str = "wake",
    on_audio: Callable[[bytes], None] | None = None,
) -> bool:
    """Block until ``detector`` scores a mic frame at or above ``threshold``.

    Returns True on a detection, or False once ``stop`` is set (checked every
    80 ms frame), which lets the caller listen only while a reply plays, or
    until a reminder is due. ``stage`` is the name shown on the debug page.
    ``on_audio`` also receives every frame, as 16-bit PCM; it must be quick.
    """
    try:
        import numpy as np
        import sounddevice as sd
    except ImportError:
        raise RuntimeError(
            "sounddevice and numpy are required for wake-word mode. "
            "Install with: uv sync --extra voice-lite"
        )

    # Drop audio buffered from the previous wake, or the tail of the last
    # "jarvis" would retrigger immediately.
    detector.reset()
    started = time.perf_counter()
    peak = 0.0
    with sd.RawInputStream(
        samplerate=sample_rate,
        channels=_CHANNELS,
        dtype="int16",
        blocksize=_WAKE_CHUNK,
    ) as stream:
        while stop is None or not stop.is_set():
            raw, _ = stream.read(_WAKE_CHUNK)
            if on_audio is not None:
                on_audio(bytes(raw))
            scores = detector.predict(np.frombuffer(bytes(raw), dtype=np.int16))
            score = max(scores.values(), default=0.0)
            if voice_debug.enabled():
                voice_debug.live(_rms(bytes(raw)), score)
            if score >= threshold:
                voice_debug.emit(
                    stage,
                    "detected",
                    ms=voice_debug.ms_since(started),
                    score=float(score),
                    threshold=threshold,
                )
                return True
            if score >= _NEAR_MISS_SCORE:
                peak = max(peak, score)
            elif peak:
                voice_debug.emit(
                    stage, "near miss", score=float(peak), threshold=threshold
                )
                peak = 0.0
    return False


def stop_playback() -> None:
    """Stop ``play_wav`` playback from another thread (its ``sd.wait`` returns)."""
    import sounddevice as sd

    sd.stop()


# Tones in Hz, then loudness (0-1).
_BEEPS = {
    "wake": ((660, 990), 0.25),  # rising: speak now
    "heard": ((990, 660), 0.25),  # falling: got it, working on it
    "follow_up": ((660,), 0.12),  # soft: anything else?
}
_BEEP_TONE_SECONDS = 0.08


def play_beep(name: str) -> None:
    """Start a short beep and return at once, so that no speech is missed."""
    try:
        import numpy as np
        import sounddevice as sd

        rate = 24000
        tones, volume = _BEEPS[name]
        t = np.arange(int(rate * _BEEP_TONE_SECONDS)) / rate
        # Fading each tone in and out avoids clicks.
        fade = np.sin(np.pi * t / _BEEP_TONE_SECONDS)
        wave_data = [volume * fade * np.sin(2 * np.pi * hz * t) for hz in tones]
        sd.play(np.concatenate(wave_data).astype("float32"), rate)
    except Exception:  # a missing beep must not stop the conversation
        logger.debug("Beep failed", exc_info=True)


def _frames_to_wav(frames: list[bytes], sample_rate: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(_CHANNELS)
        wf.setsampwidth(2)  # 16-bit
        wf.setframerate(sample_rate)
        wf.writeframes(b"".join(frames))
    return buf.getvalue()


def play_audio_file(path: str | Path) -> None:
    """Decode and play an audio file using its own sample rate.

    Decode errors propagate. Encoded or corrupt file bytes must never be
    interpreted as raw PCM, unlike the raw-audio fallback in ``play_wav``.
    """
    try:
        import sounddevice as sd
        import soundfile as sf
    except ImportError:
        raise RuntimeError(
            "sounddevice and soundfile are required for audio playback. "
            "Install with: pip install 'openjarvis[speech]'"
        ) from None

    data, sample_rate = sf.read(str(path), dtype="float32")
    try:
        sd.play(data, sample_rate)
        sd.wait()
    finally:
        sd.stop()


def play_wav(audio: bytes, sample_rate: int = 24000) -> None:
    """Play raw WAV bytes through the default output device.

    If the bytes are a valid WAV file, sample rate is read from the header;
    otherwise ``sample_rate`` is used as a fallback.
    """
    try:
        import numpy as np
        import sounddevice as sd
        import soundfile as sf
    except ImportError:
        raise RuntimeError(
            "sounddevice, numpy, and soundfile are required for voice output. "
            "Install with: pip install sounddevice numpy soundfile"
        )

    buf = io.BytesIO(audio)
    try:
        data, sr = sf.read(buf, dtype="float32")
    except Exception:
        # Fall back: treat as raw PCM
        import struct

        n = len(audio) // 2
        data = (
            np.array(struct.unpack(f"{n}h", audio[: n * 2]), dtype="float32") / 32768.0
        )
        sr = sample_rate

    sd.play(data, sr)
    sd.wait()


__all__ = ["play_audio_file", "play_beep", "play_wav", "record_until_silence"]
