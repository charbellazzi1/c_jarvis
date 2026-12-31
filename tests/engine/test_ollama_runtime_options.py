"""Tests for Ollama runtime option wiring (num_ctx / num_gpu)."""

from __future__ import annotations

from openjarvis.engine.ollama import _ollama_request_options


def test_with_explicit_runtime_kwargs() -> None:
    opts = _ollama_request_options(
        temperature=0.5,
        max_tokens=512,
        kwargs={"num_ctx": 64000, "num_gpu": 12},
    )
    assert opts["num_ctx"] == 64000
    assert opts["num_gpu"] == 12


def test_default_num_ctx_when_omitted(monkeypatch) -> None:  # noqa: ANN001
    monkeypatch.setenv("JARVIS_NUM_CTX", "24576")
    opts = _ollama_request_options(
        temperature=0.7,
        max_tokens=1024,
        kwargs={},
    )
    assert opts["num_ctx"] == 24576
    assert "num_gpu" not in opts


def test_think_setting_reaches_ollama_and_thoughts_come_back():
    import json

    import httpx

    from openjarvis.core.config import JarvisConfig
    from openjarvis.core.registry import EngineRegistry
    from openjarvis.core.types import Message, Role
    from openjarvis.engine._discovery import _make_engine
    from openjarvis.engine.ollama import OllamaEngine

    EngineRegistry.register_value("ollama", OllamaEngine)
    sent = []

    def reply(request):
        sent.append(json.loads(request.content))
        message = {"content": "Hi", "thinking": "A greeting."}
        return httpx.Response(200, json={"message": message})

    config = JarvisConfig()
    for think in (False, True):
        config.engine.ollama.think = think
        engine = _make_engine("ollama", config)
        engine._client = httpx.Client(
            base_url="http://test", transport=httpx.MockTransport(reply)
        )
        result = engine.generate([Message(role=Role.USER, content="hi")], model="m")
    assert [payload["think"] for payload in sent] == [False, True]
    assert (result["content"], result["thoughts"]) == ("Hi", "A greeting.")
