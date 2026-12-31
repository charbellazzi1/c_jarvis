"""The recorder must not lose clips, and only its own page may use the microphone."""

import importlib.util
import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("sounddevice")

_PATH = Path(__file__).parents[2] / "scripts" / "wake_recorder.py"


class FakeStream:
    def __init__(self, callback, **_):
        self.callback = callback

    def start(self):
        for _ in range(25):  # 2 seconds
            self.callback(
                np.full(1280, 900, dtype=np.int16).tobytes(), 1280, None, None
            )

    def stop(self):
        pass

    close = stop


class FakeDetector:
    def reset(self):
        pass

    def predict(self, _):
        return {"hey_jarvis": 0.3}


@pytest.fixture
def script(monkeypatch):
    spec = importlib.util.spec_from_file_location("wake_recorder", _PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "load_wake_detector", lambda _: FakeDetector())
    monkeypatch.setattr(module, "load_speech_detector", lambda: None)
    monkeypatch.setattr(module.sd, "RawInputStream", FakeStream)
    return module


@pytest.fixture
def call(script, tmp_path):
    script.Handler.recorder = script.Recorder(tmp_path)
    server = script.ThreadingHTTPServer(("127.0.0.1", 0), script.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def _call(path, method="POST", **headers):
        headers = {"X-Wake-Recorder": "1"} if not headers else headers
        url = f"http://127.0.0.1:{server.server_address[1]}{path}"
        request = urllib.request.Request(url, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=5) as reply:
                return reply.status, reply.read()
        except urllib.error.HTTPError as error:
            return error.code, error.read()

    yield _call
    server.shutdown()
    server.server_close()


def test_record_play_and_delete(call, tmp_path):
    for _ in range(3):
        assert call("/start/near")[0] == 200
        assert call("/stop")[0] == 200
    clips = json.loads(call("/state", "GET")[1])["clips"]
    assert [c["name"] for c in clips] == [f"near-00{n}.wav" for n in (1, 2, 3)]
    assert clips[0]["seconds"] == 2.0
    assert call("/clip/near-001.wav", "GET")[1].startswith(b"RIFF")
    call("/delete/near-001.wav")
    kept = (tmp_path / "wake" / "near-003.wav").read_bytes()
    call("/start/near")
    call("/stop")  # must take a new number, not overwrite clip 3
    assert (tmp_path / "wake" / "near-003.wav").read_bytes() == kept
    assert (tmp_path / "wake" / "near-004.wav").exists()


def test_other_websites_are_refused(call):
    assert call("/start/near", Origin="http://evil.example")[0] == 403
    assert call("/state", "GET", Host="evil.example")[0] == 403


def test_paths_outside_the_recordings_are_refused(call, tmp_path):
    secret = tmp_path / "secret.wav"
    secret.write_bytes(b"x")
    assert call("/clip/..%2Fsecret.wav", "GET")[0] == 404
    assert call("/delete/..%2Fsecret.wav")[0] == 400
    assert secret.exists()


def test_jarvis_comes_back_and_open_clip_is_saved(script, monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(script, "systemctl", lambda *a: calls.append(a[0]) or True)
    monkeypatch.setattr(script, "get_config_dir", lambda: tmp_path)
    monkeypatch.setattr(script.signal, "signal", lambda *_: None)

    def opened(_):
        script.Handler.recorder.start("near")
        raise KeyboardInterrupt

    monkeypatch.setattr(script.webbrowser, "open", opened)
    script.main()
    assert calls == ["is-active", "stop", "start"]
    assert (tmp_path / "wake-recordings" / "wake" / "near-001.wav").exists()
