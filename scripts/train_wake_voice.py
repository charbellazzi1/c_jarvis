"""Tune the wake word to your voice, using the clips from wake_recorder.py.

Run: .venv/bin/python scripts/train_wake_voice.py

Everything runs on this computer. Prints how the result does on clips that were kept
out of its training, next to the current model, then saves it. Run it again after adding
clips.
"""

from __future__ import annotations

import pickle
import wave
from pathlib import Path

import numpy as np
from openwakeword.custom_verifier_model import train_verifier_model

from openjarvis.core.paths import get_config_dir
from openjarvis.speech.voice_io import load_wake_detector
from openjarvis.speech.voice_match import VoiceMatcher, model_path

RATE = 16000
CHUNK = 1280
BASE_MIN = 0.1  # openWakeWord asks the voice model only from this score up
THRESHOLD = 0.5
FOLDS = 5
# Other people, spoken by Kokoro: the voice model should not accept everyone.
VOICES = ["af_heart", "af_sarah", "am_adam", "am_michael", "bf_emma", "bm_george"]
VOICES += ["bm_lewis", "ff_siwis", "if_sara", "im_nicola"]
SENTENCES = [
    "Hey Charlie, hey George, hey Travis, the service was nervous at the harvest.",
    "Hey, how are you? Come sit on the balcony, the coffee is ready.",
    "Hey, just listen, he said the jars are in the kitchen, thank you very much.",
]


def read(path: Path) -> np.ndarray:
    with wave.open(str(path)) as wav:
        return np.frombuffer(wav.readframes(wav.getnframes()), dtype=np.int16)


def other_voices(models: Path) -> dict[str, np.ndarray]:
    """Clips per synthetic voice, or none if the Kokoro files are missing."""
    try:
        from kokoro_onnx import Kokoro

        kokoro = Kokoro(
            str(models / "kokoro-v1.0.int8.onnx"), str(models / "voices-v1.0.bin")
        )
    except Exception as exc:
        print(f"No synthetic voices ({exc}).")
        return {}
    clips = {}
    for voice in VOICES:
        parts = []
        for sentence in SENTENCES:
            audio, rate = kokoro.create(sentence, voice=voice, lang="en-us")
            at = np.arange(int(len(audio) * RATE / rate)) * rate / RATE
            parts += [np.interp(at, np.arange(len(audio)), audio), np.zeros(RATE)]
        audio = np.concatenate(parts)
        audio *= 3000 / audio.std()
        noise = np.random.default_rng(0).normal(0, 300, len(audio))
        clips[voice] = np.clip(audio + noise, -32767, 32767).astype(np.int16)
    return clips


def analyze(detector, audio: np.ndarray, shift: int = 0) -> tuple:
    """The stock score and the audio features for every 80 ms of a clip.

    Quiet noise goes first: clips often start right at the voice, but in daily use
    the detector has been listening for a while.
    """
    frames = audio[: len(audio) // CHUNK * CHUNK].reshape(-1, CHUNK).astype(float)
    quiet = max(frames.std(axis=1).min(), 1.0)
    lead = np.random.default_rng(0).normal(0, quiet, int(1.5 * RATE) + shift)
    audio = np.concatenate([lead, audio, np.zeros(CHUNK * 4)]).astype(np.int16)
    name = next(iter(detector.models))
    size = detector.model_inputs[name]
    detector.reset()
    scores, features = [], []
    for i in range(0, len(audio) - CHUNK + 1, CHUNK):
        scores.append(float(detector.predict(audio[i : i + CHUNK])[name]))
        features.append(detector.preprocessor.get_features(size)[0].copy())
    return np.array(scores), np.array(features)


def train(wake: list, other: list):
    """``wake`` and ``other`` are lists of ``analyze`` results."""
    yes = []
    for scores, features in wake:
        if scores.max() >= BASE_MIN:
            yes.append(features[scores >= min(0.3, scores.max())])
    if not yes:
        raise SystemExit("The current model recognizes none of the wake clips.")
    yes, no = np.vstack(yes), np.vstack([features for _, features in other])
    labels = np.r_[np.ones(len(yes)), np.zeros(len(no))]
    return train_verifier_model(np.vstack([yes, no]), labels)


def combined(model, result: tuple) -> np.ndarray:
    """Scores as Jarvis will see them: stock below BASE_MIN, else the voice model."""
    scores, features = result
    return np.where(scores >= BASE_MIN, model.predict_proba(features)[:, 1], scores)


def wakes(scores: np.ndarray) -> int:
    """How many separate times these scores would wake Jarvis."""
    hits = np.flatnonzero(scores >= THRESHOLD)
    return 0 if len(hits) == 0 else 1 + int((np.diff(hits) > 12).sum())


def main() -> None:
    home = get_config_dir()
    root = home / "wake-recordings"
    wake_files = sorted((root / "wake").glob("*.wav"))
    other_files = sorted((root / "me").glob("*.wav"))
    other_files += sorted((root / "family").glob("*.wav"))
    if len(wake_files) < 2 * FOLDS or len(other_files) < 2:
        raise SystemExit("Too few clips. Record more with scripts/wake_recorder.py.")

    detector = load_wake_detector("hey_jarvis")
    print("Listening to the clips…")
    wake = {
        f.stem: [analyze(detector, read(f), s) for s in (0, 430, 860)]
        for f in wake_files
    }
    other = {f.stem: analyze(detector, read(f)) for f in other_files}
    voices = other_voices(home / "models" / "kokoro-onnx")
    other |= {f"voice {v}": analyze(detector, a) for v, a in voices.items()}

    # Every clip is judged by a model that was trained without it.
    names = list(wake)
    np.random.default_rng(0).shuffle(names)
    old = {n: float(wake[n][0][0].max()) for n in names}
    new = {}
    for fold in range(FOLDS):
        out = names[fold::FOLDS]
        rest = [r for n in names if n not in out for r in wake[n]]
        model = train(rest, list(other.values()))
        new |= {n: float(combined(model, wake[n][0]).max()) for n in out}
    everything = [r for n in names for r in wake[n]]
    print(f"\nHeard 'hey Jarvis' in {len(names)} clips:")
    print(f"  current model  {sum(s >= THRESHOLD for s in old.values())}")
    print(f"  your voice     {sum(s >= THRESHOLD for s in new.values())}")
    missed = sorted(n for n in names if new[n] < THRESHOLD)
    print(f"  still missed   {', '.join(missed) or 'none'}")
    print("\nWoken by other speech (current model -> your voice):")
    total = [0, 0]
    for name, result in other.items():
        model = train(everything, [r for n, r in other.items() if n != name])
        before, after = wakes(result[0]), wakes(combined(model, result))
        total = [total[0] + before, total[1] + after]
        if before or after:
            print(f"  {name}: {before} -> {after}")
    minutes = sum(len(s) for s, _ in other.values()) * CHUNK / RATE / 60
    print(f"  total in {minutes:.0f} minutes: {total[0]} -> {total[1]}")

    path = home / "models" / "hey_jarvis_voice.pkl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(pickle.dumps(train(everything, list(other.values()))))
    print(f"\nSaved {path}\nUse it with, under [speech] in {home / 'config.toml'}:")
    print(f'  wake_voice_model = "{path}"')

    if not model_path().is_file():
        print(f"No voice profile: {model_path()} is missing.")
        return
    mine = [read(f) for f in sorted((root / "me").glob("*.wav"))]
    profile = home / "models" / "my_voice.npy"
    np.save(profile, VoiceMatcher().make_profile(mine))
    print(f'  voice_profile = "{profile}"')


if __name__ == "__main__":
    main()
