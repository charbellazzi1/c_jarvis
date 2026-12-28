"""Gemini requests survive a brief overload."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from openjarvis.core.types import Message, Role
from openjarvis.engine.cloud import CloudEngine


@pytest.mark.parametrize(("status", "requests"), [(503, 2), (429, 2), (400, 1)])
def test_only_temporary_errors_are_retried(monkeypatch, status, requests):
    pytest.importorskip("google.genai")
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            seen.append(self.path)
            ok = len(seen) > 1
            answer = {"candidates": [{"content": {"parts": [{"text": "hi"}]}}]}
            body = json.dumps(answer if ok else {"error": {"code": status}}).encode()
            self.send_response(200 if ok else status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_port}"
        monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", url)
        monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
        monkeypatch.setenv("GEMINI_API_KEY", "test")
        ask = [Message(role=Role.USER, content="hello")]
        engine = CloudEngine()
        if requests == 2:
            assert engine.generate(ask, model="gemini-test")["content"] == "hi"
        else:
            with pytest.raises(Exception, match="400"):
                engine.generate(ask, model="gemini-test")
    finally:
        server.shutdown()
        server.server_close()
    assert len(seen) == requests
