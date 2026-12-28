"""Kokoro TTS on ONNX Runtime: the same Kokoro-82M voices, without PyTorch.

Requires the kokoro-onnx package (pip install kokoro-onnx) and two model
files, which are not downloaded automatically (~115 MB):

    curl -L --create-dirs -o ~/.openjarvis/models/kokoro-onnx/kokoro-v1.0.int8.onnx \
        https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.int8.onnx
    curl -L --create-dirs -o ~/.openjarvis/models/kokoro-onnx/voices-v1.0.bin \
        https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin

Phonemes come from the espeak-ng copy bundled with kokoro-onnx, so no system
package is needed.
"""

from __future__ import annotations

import io
import threading
from pathlib import Path
from typing import Any, List

from openjarvis.core.config import get_config_dir
from openjarvis.core.registry import TTSRegistry
from openjarvis.speech.tts import TTSBackend, TTSResult

_RELEASE_URL = (
    "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
)
_MODEL_FILE = "kokoro-v1.0.int8.onnx"
_VOICES_FILE = "voices-v1.0.bin"
_DEFAULT_VOICE_ID = "bm_george"

# Kokoro voice IDs start with a language letter (bm_george = British male).
_VOICE_PREFIX_TO_LANG = {
    "a": "en-us",
    "b": "en-gb",
    "e": "es",
    "f": "fr-fr",
    "h": "hi",
    "i": "it",
    "p": "pt-br",
}


def _model_dir() -> Path:
    return get_config_dir() / "models" / "kokoro-onnx"


@TTSRegistry.register("kokoro_onnx")
class KokoroOnnxTTSBackend(TTSBackend):
    """Kokoro voices on onnxruntime: CPU-light, no PyTorch download."""

    backend_id = "kokoro_onnx"
    unavailable_reason = ""  # why the last health() failed, for the user

    def __init__(self, *, model_path: str = "", voices_path: str = "") -> None:
        self._model_path = (
            Path(model_path) if model_path else _model_dir() / _MODEL_FILE
        )
        self._voices_path = (
            Path(voices_path) if voices_path else _model_dir() / _VOICES_FILE
        )
        self._kokoro: Any = None
        self._lock = threading.Lock()

    def _ensure_model(self) -> Any:
        with self._lock:
            if self._kokoro is not None:
                return self._kokoro
            try:
                from kokoro_onnx import Kokoro
            except ImportError as exc:
                raise RuntimeError(
                    "kokoro-onnx not installed. "
                    "Install with: uv sync --extra voice-lite"
                ) from exc
            missing = [
                p for p in (self._model_path, self._voices_path) if not p.is_file()
            ]
            if missing:
                commands = "\n".join(
                    f"  curl -L --create-dirs -o {p} {_RELEASE_URL}{p.name}"
                    for p in missing
                )
                raise RuntimeError(
                    f"Kokoro ONNX model files missing. Download:\n{commands}"
                )
            self._kokoro = Kokoro(str(self._model_path), str(self._voices_path))
            return self._kokoro

    def synthesize(
        self,
        text: str,
        *,
        voice_id: str = _DEFAULT_VOICE_ID,
        speed: float = 1.0,
        output_format: str = "wav",
    ) -> TTSResult:
        import soundfile as sf

        voice_id = voice_id or _DEFAULT_VOICE_ID
        lang = _VOICE_PREFIX_TO_LANG.get(voice_id[:1], "en-us")
        kokoro = self._ensure_model()
        with self._lock:  # one onnxruntime session; keep calls serialized
            samples, sample_rate = kokoro.create(
                text, voice=voice_id, speed=speed, lang=lang
            )

        buf = io.BytesIO()
        sf.write(buf, samples, sample_rate, format=output_format.upper())
        return TTSResult(
            audio=buf.getvalue(),
            format=output_format,
            voice_id=voice_id,
            sample_rate=sample_rate,
            duration_seconds=len(samples) / sample_rate,
            metadata={"backend": self.backend_id, "lang": lang},
        )

    def available_voices(self) -> List[str]:
        try:
            return sorted(self._ensure_model().get_voices())
        except RuntimeError:
            return []

    def health(self) -> bool:
        try:
            self._ensure_model()
            return True
        except RuntimeError as exc:
            self.unavailable_reason = str(exc)
            return False
