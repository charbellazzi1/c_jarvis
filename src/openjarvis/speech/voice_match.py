"""Tell one person's voice from others, on the CPU, with a small WeSpeaker model.

A filter against answering other people in the room, not a security check: a recording
of the right voice passes.
"""

from __future__ import annotations

import io
import wave
from pathlib import Path
from typing import Any, Iterable

from openjarvis.core.paths import get_config_dir

_RATE = 16000
_MIN_SPEECH_SECONDS = 0.3  # less than this cannot be judged


def model_path() -> Path:
    """``wespeaker_en_voxceleb_CAM++.onnx`` from the sherpa-onnx releases."""
    return get_config_dir() / "models" / "speaker" / "campplus.onnx"


class VoiceMatcher:
    """Compares recordings with a voice profile (from scripts/train_wake_voice.py)."""

    def __init__(self, profile: str | Path | None = None) -> None:
        try:
            import kaldi_native_fbank  # noqa: F401
            import numpy as np
            import onnxruntime as ort
        except ImportError:
            raise RuntimeError(
                "Voice matching needs: uv sync --inexact --extra voice-lite"
            ) from None
        from openjarvis.speech.voice_io import load_speech_detector

        for path in (model_path(), Path(profile).expanduser() if profile else None):
            if path is not None and not path.is_file():
                raise RuntimeError(f"Voice matching file not found: {path}")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        self._model = ort.InferenceSession(
            str(model_path()), options, providers=["CPUExecutionProvider"]
        )
        self._speech_detector = load_speech_detector()
        self._profile = np.load(Path(profile).expanduser()) if profile else None

    def speech_only(self, audio: Any) -> Any:
        """Drop the quiet parts of 16 kHz int16 samples."""
        import numpy as np

        from openjarvis.speech.voice_io import _SPEECH_PROBABILITY

        detector = self._speech_detector
        if detector is None:
            return audio
        detector.reset_states()
        size = 1024
        chunks = [audio[i : i + size] for i in range(0, len(audio) - size + 1, size)]
        spoken = [
            chunk
            for chunk in chunks
            if float(detector.predict(chunk, frame_size=512)) >= _SPEECH_PROBABILITY
        ]
        return np.concatenate(spoken) if spoken else audio[:0]

    def embed(self, audio: Any) -> Any:
        """A unit vector describing the voice in 16 kHz int16 samples."""
        import kaldi_native_fbank as knf
        import numpy as np

        options = knf.FbankOptions()
        options.frame_opts.samp_freq = _RATE
        options.frame_opts.dither = 0
        options.frame_opts.window_type = "hamming"
        options.mel_opts.num_bins = 80
        fbank = knf.OnlineFbank(options)
        fbank.accept_waveform(_RATE, audio.astype(np.float32).tolist())
        fbank.input_finished()
        frames = [fbank.get_frame(i) for i in range(fbank.num_frames_ready)]
        features = np.array(frames, dtype=np.float32)
        features -= features.mean(axis=0)
        vector = self._model.run(None, {"feats": features[None]})[0][0]
        return vector / np.linalg.norm(vector)

    def make_profile(self, clips: Iterable[Any]) -> Any:
        """Average the voice in ``clips``, taken 3 seconds of speech at a time."""
        import numpy as np

        size = 3 * _RATE
        vectors = []
        for clip in clips:
            spoken = self.speech_only(clip)
            for i in range(0, len(spoken) - size + 1, size):
                vectors.append(self.embed(spoken[i : i + size]))
        if not vectors:
            raise ValueError("Not enough speech for a voice profile")
        mean = np.mean(vectors, axis=0)
        return mean / np.linalg.norm(mean)

    def score(self, wav: bytes) -> float | None:
        """How alike a 16 kHz WAV and the profile sound (about 0 to 1).

        None when it has too little speech to tell.
        """
        import numpy as np

        with wave.open(io.BytesIO(wav)) as file:
            audio = np.frombuffer(file.readframes(file.getnframes()), dtype=np.int16)
        spoken = self.speech_only(audio)
        if len(spoken) < _MIN_SPEECH_SECONDS * _RATE:
            return None
        return float(self.embed(spoken) @ self._profile)
