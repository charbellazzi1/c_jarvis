"""A local page for recording clips that teach the wake word model your voice.

Run: .venv/bin/python scripts/wake_recorder.py

Records with the same microphone path as Jarvis, not with the browser. Clips are
16 kHz WAV files in ~/.openjarvis/wake-recordings/ and never leave this computer. The
background Jarvis is paused meanwhile, so that it does not answer.
"""

from __future__ import annotations

import json
import re
import signal
import subprocess
import threading
import wave
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

import numpy as np
import sounddevice as sd

from openjarvis.core.paths import get_config_dir
from openjarvis.speech.voice_io import (
    _SPEECH_PROBABILITY,
    _frames_to_wav,
    load_speech_detector,
    load_wake_detector,
)

RATE = 16000
CHUNK = 1280  # openWakeWord scores 80 ms at a time
MAX_SECONDS = 300  # a forgotten recording ends here
SERVICE = "jarvis-voice"
PAGE = Path(__file__).with_name("wake_recorder.html")

# name: (folder, title, clips wanted, what to do)
GROUPS = {
    "near": ("wake", "Near", 10, "Sit at the laptop. Normal voice."),
    "quiet": ("wake", "Quiet", 5, "Sit at the laptop. Speak softly."),
    "fast": ("wake", "Fast", 5, "Say it fast and carelessly."),
    "far": ("wake", "Far", 10, "Stand 2 to 3 meters away. Normal voice."),
    "across": ("wake", "Across the room", 5, "Across the room, or facing away."),
    "noise": ("wake", "With noise", 5, "TV or music on, 1 to 2 meters away."),
    "arabic": ("me", "Arabic", 2, "Talk about your day in Arabic, 30 s or more."),
    "english": ("me", "English", 2, "Talk about anything in English, 30 s or more."),
    "similar": (
        "me",
        "Similar words",
        2,
        "Not 'hey Jarvis', but words like it, for 30 s: service, harvest, Travis, "
        "hey Charlie, hey George, nervous, jars.",
    ),
    "requests": (
        "me",
        "Requests",
        2,
        "Requests without the name, for 30 s: what's the weather, set a timer, stop.",
    ),
    "family": ("family", "Family talk", 3, "Everyone chats normally for a minute."),
}
CLIP = re.compile(rf"({'|'.join(GROUPS)})-\d{{3}}\.wav")


def review(audio: np.ndarray, wake: bool, detector, voice) -> dict:
    """Measure a clip and list what looks wrong with it."""
    detector.reset()
    padded = np.concatenate([audio, np.zeros(CHUNK * 4, dtype=np.int16)])
    score = max(
        max(detector.predict(padded[i : i + CHUNK]).values())
        for i in range(0, len(padded) - CHUNK + 1, CHUNK)
    )
    spoken = None
    if voice is not None:
        voice.reset_states()
        size = 1024
        hits = sum(
            float(voice.predict(audio[i : i + size], frame_size=512))
            >= _SPEECH_PROBABILITY
            for i in range(0, len(audio) - size + 1, size)
        )
        spoken = hits * size / RATE
    seconds = len(audio) / RATE
    problems = []
    if not audio.any():
        problems.append("Silent. Is the microphone muted?")
    elif spoken is not None and spoken < 0.2:
        problems.append("No clear voice. Listen to it.")
    elif spoken is not None and wake and spoken > 2.5:
        problems.append("Long. Say it only once per clip.")
    elif not wake and seconds < 20:
        problems.append("Short. Aim for 30 seconds or more.")
    if np.count_nonzero(np.abs(audio.astype(int)) > 32700) > 20:
        problems.append("Too loud, it distorts. Move back a little.")
    return {
        "seconds": round(seconds, 1),
        "score": round(float(score), 2),
        "problems": problems,
    }


class Recorder:
    """Owns the microphone and the clips. Callers hold ``lock``."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.lock = threading.Lock()
        self.detector = load_wake_detector("hey_jarvis")
        self.voice = load_speech_detector()
        self.stream = None
        self.group = ""
        self.frames: list[bytes] = []
        self.reviews: dict[str, dict] = {}
        for folder in {g[0] for g in GROUPS.values()}:
            (root / folder).mkdir(parents=True, exist_ok=True)
        root.chmod(0o700)

    def path(self, name: str) -> Path:
        match = CLIP.fullmatch(name)
        if not match:
            raise ValueError("Unknown clip")
        return self.root / GROUPS[match[1]][0] / name

    def start(self, group: str) -> None:
        if group not in GROUPS:
            raise ValueError("Unknown group")
        if self.stream is not None:
            raise ValueError("Already recording")
        frames: list[bytes] = []

        def on_audio(data, *_):
            if len(frames) < MAX_SECONDS * RATE // CHUNK:
                frames.append(bytes(data))

        stream = sd.RawInputStream(
            samplerate=RATE,
            channels=1,
            dtype="int16",
            blocksize=CHUNK,
            callback=on_audio,
        )
        try:
            stream.start()
        except Exception:
            stream.close()
            raise
        self.stream, self.group, self.frames = stream, group, frames

    def stop(self) -> None:
        if self.stream is None:
            return
        stream, self.stream = self.stream, None
        try:
            stream.stop()
        finally:
            stream.close()
            if self.frames:
                self._save()

    def _save(self) -> None:
        folder = self.root / GROUPS[self.group][0]
        used = [int(p.stem[-3:]) for p in folder.glob(f"{self.group}-*.wav")]
        name = f"{self.group}-{max(used, default=0) + 1:03d}.wav"
        self.path(name).write_bytes(_frames_to_wav(self.frames, RATE))

    def delete(self, name: str) -> None:
        self.path(name).unlink(missing_ok=True)
        self.reviews.pop(name, None)

    def clips(self) -> list[dict]:
        found = []
        for group, (folder, *_) in GROUPS.items():
            for path in sorted((self.root / folder).glob(f"{group}-*.wav")):
                if not CLIP.fullmatch(path.name):
                    continue
                if path.name not in self.reviews:
                    with wave.open(str(path)) as wav:
                        data = wav.readframes(wav.getnframes())
                    self.reviews[path.name] = review(
                        np.frombuffer(data, dtype=np.int16),
                        folder == "wake",
                        self.detector,
                        self.voice,
                    )
                found.append(
                    {"name": path.name, "group": group, **self.reviews[path.name]}
                )
        return found

    def level(self) -> dict:
        frames = self.frames
        rms = 0.0
        if self.stream is not None and frames:
            last = np.frombuffer(frames[-1], dtype=np.int16).astype(float)
            rms = float(np.sqrt((last**2).mean()))
        return {
            "recording": self.group if self.stream is not None else None,
            "seconds": len(frames) * CHUNK / RATE,
            "level": rms,
        }


class Handler(BaseHTTPRequestHandler):
    recorder: Recorder

    def _allowed(self) -> bool:
        # Other websites must not reach the microphone or the clips: a foreign Host
        # is DNS rebinding, and a page elsewhere cannot send the extra header.
        port = self.server.server_address[1]
        ok = self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")
        if self.command == "POST":
            ok = ok and self.headers.get("X-Wake-Recorder") == "1"
        if not ok:
            self._reply(b"Forbidden", "text/plain", 403)
        return ok

    def do_GET(self) -> None:
        if not self._allowed():
            return
        rec = self.recorder
        try:
            if self.path == "/":
                self._reply(PAGE.read_bytes(), "text/html; charset=utf-8")
            elif self.path == "/level":
                self._json(rec.level())
            elif self.path == "/state":
                self._state()
            elif self.path.startswith("/clip/"):
                clip = rec.path(unquote(self.path[len("/clip/") :]))
                self._reply(clip.read_bytes(), "audio/wav")
            else:
                self._reply(b"Not found", "text/plain", 404)
        except (ValueError, FileNotFoundError):
            self._reply(b"Not found", "text/plain", 404)

    def do_POST(self) -> None:
        if not self._allowed():
            return
        rec = self.recorder
        action, _, value = unquote(self.path).strip("/").partition("/")
        if action == "finish":
            self._json({})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return
        try:
            with rec.lock:
                if action == "start":
                    rec.start(value)
                elif action == "stop":
                    rec.stop()
                elif action == "delete":
                    rec.delete(value)
                else:
                    raise ValueError("Unknown action")
        except Exception as exc:  # e.g. no microphone: show it on the page
            self._json({"error": str(exc)}, 400)
            return
        self._state()

    def _state(self) -> None:
        with self.recorder.lock:
            clips = self.recorder.clips()
        groups = [
            {"id": key, "folder": g[0], "title": g[1], "want": g[2], "how": g[3]}
            for key, g in GROUPS.items()
        ]
        self._json({"groups": groups, "clips": clips})

    def _json(self, data: dict, status: int = 200) -> None:
        self._reply(json.dumps(data).encode(), "application/json", status)

    def _reply(self, body: bytes, content_type: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args) -> None:
        pass


def systemctl(*args: str) -> bool:
    try:
        done = subprocess.run(["systemctl", "--user", *args], capture_output=True)
    except FileNotFoundError:
        return False
    return done.returncode == 0


def main() -> None:
    # Closing the terminal must also save the clip and bring Jarvis back.
    for name in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(name, signal.default_int_handler)
    Handler.recorder = recorder = Recorder(get_config_dir() / "wake-recordings")
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    paused = systemctl("is-active", SERVICE)
    try:
        if paused and not systemctl("stop", SERVICE):
            raise SystemExit("Could not pause Jarvis, so it would answer you.")
        url = f"http://127.0.0.1:{server.server_address[1]}/"
        print(f"Recorder: {url}\nClick Finish on the page, or press Ctrl-C, to end.")
        webbrowser.open(url)
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            with recorder.lock:
                recorder.stop()
        finally:
            if paused:
                ok = systemctl("start", SERVICE)
                print("Jarvis is running again." if ok else "Could not restart Jarvis.")


if __name__ == "__main__":
    main()
