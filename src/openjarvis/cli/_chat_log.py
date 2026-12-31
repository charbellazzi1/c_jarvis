"""Saves voice conversations, one JSON line per exchange, one file per day.

Each line has what was said plus every model call behind it: all messages the model was
given, the tools it was offered, its thinking (when the provider shares it), tool calls
and answer. That is enough to review a conversation, or to train a model on it later.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from openjarvis.core.paths import get_config_dir

logger = logging.getLogger(__name__)


def history_dir() -> Path:
    return get_config_dir() / "chat-history"


def _append(path: Path, text: str) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Private from the start: readable by this user only.
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as file:
        file.write(text)


def _tool_call(call: Any) -> dict[str, Any]:
    if isinstance(call, dict):
        call = call.get("function") or call
        return {"name": call.get("name"), "arguments": call.get("arguments")}
    return {"name": call.name, "arguments": call.arguments}


class ChatLog:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []  # model calls of this exchange
        self.new_conversation()

    def new_conversation(self) -> None:
        self._conversation = datetime.now().astimezone().isoformat(timespec="seconds")

    def trace_engine(self, engine: Any) -> None:
        """Record every ``engine.generate``, and ask Gemini to share its thinking."""
        generate = engine.generate

        def traced(messages: Any, **kwargs: Any) -> Any:
            model = str(kwargs.get("model", ""))
            given = [
                {
                    "role": getattr(m.role, "value", str(m.role)),
                    "content": m.content,
                    **({"name": m.name} if getattr(m, "name", None) else {}),
                    **(
                        {"tool_calls": [_tool_call(c) for c in m.tool_calls]}
                        if getattr(m, "tool_calls", None)
                        else {}
                    ),
                }
                for m in messages
            ]
            tools = kwargs.get("tools") or []
            if model.startswith("gemini"):
                kwargs["include_thoughts"] = True
            started = time.perf_counter()
            result = generate(messages, **kwargs)
            reply = result if isinstance(result, dict) else {"content": str(result)}
            self.calls.append(
                {
                    "model": model,
                    "seconds": round(time.perf_counter() - started, 2),
                    "tools": self._save_tools(tools),
                    "messages": given,
                    "output": {
                        "thinking": reply.get("thoughts", ""),
                        "content": reply.get("content", ""),
                        "tool_calls": [
                            _tool_call(c) for c in reply.get("tool_calls") or []
                        ],
                    },
                    "usage": reply.get("usage") or {},
                }
            )
            return result

        engine.generate = traced

    def _save_tools(self, tools: list) -> str | None:
        """Tool descriptions are long and rarely change: save each version once."""
        if not tools:
            return None
        text = json.dumps(tools, ensure_ascii=False, default=str, indent=1)
        name = f"tools-{hashlib.sha256(text.encode()).hexdigest()[:12]}.json"
        path = history_dir() / name
        try:
            if not path.exists():
                _append(path, text)
        except OSError:
            logger.warning("Could not save the tool descriptions", exc_info=True)
        return name

    def save(self, user: str, reply: str, voice_score: float | None) -> None:
        now = datetime.now().astimezone()
        line = json.dumps(
            {
                "time": now.isoformat(timespec="seconds"),
                "conversation": self._conversation,
                "voice_score": None if voice_score is None else round(voice_score, 2),
                "user": user,
                "reply": reply,
                "calls": self.calls,
            },
            ensure_ascii=False,
            default=str,
        )
        try:
            _append(history_dir() / f"{now:%Y-%m-%d}.jsonl", line + "\n")
        except OSError:  # a full disk must not stop the conversation
            logger.warning("Could not save the conversation", exc_info=True)
