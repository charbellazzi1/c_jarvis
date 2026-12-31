"""Timer tool — countdown timers that ring on this machine."""

from __future__ import annotations

import itertools
import logging
import shutil
import subprocess
import threading
import time
from typing import Any

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec

logger = logging.getLogger(__name__)

_MAX_SECONDS = 24 * 60 * 60


def _ring(label: str, title: str = "Jarvis timer") -> None:
    """Show a desktop notification and play a chime."""
    if notify := shutil.which("notify-send"):
        try:
            subprocess.run([notify, "--", title, label], timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            logger.debug("Timer notification failed", exc_info=True)
    try:
        import numpy as np
        import sounddevice as sd

        rate = 24000
        t = np.arange(int(rate * 0.35)) / rate
        beep = 0.4 * np.sin(2 * np.pi * 880 * t) * np.exp(-6 * t)
        beep = np.concatenate([beep, np.zeros(int(rate * 0.25))]).astype("float32")
        # Its own stream: sd.play() would cut off a reply being spoken.
        with sd.OutputStream(samplerate=rate, channels=1, dtype="float32") as out:
            out.write(np.tile(beep, 6).reshape(-1, 1))
    except Exception:  # no audio device; the notification still shows
        logger.warning("Timer chime failed", exc_info=True)


def _spoken(seconds: float) -> str:
    """``3725`` -> ``1 hour 2 minutes 5 seconds``."""
    minutes, secs = divmod(max(0, round(seconds)), 60)
    hours, minutes = divmod(minutes, 60)
    parts = [
        f"{n} {unit}{'' if n == 1 else 's'}"
        for n, unit in ((hours, "hour"), (minutes, "minute"), (secs, "second"))
        if n
    ]
    return " ".join(parts) or "0 seconds"


@ToolRegistry.register("timer")
class TimerTool(BaseTool):
    """Set, list and cancel countdown timers."""

    # Timers live in this process and are lost when Jarvis stops. The reminder
    # tool is for what must survive a restart.

    tool_id = "timer"

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._ids = itertools.count(1)
        # id -> (label, monotonic deadline, thread)
        self._timers: dict[int, tuple[str, float, threading.Timer]] = {}

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="timer",
            description=(
                "Set, list or cancel countdown timers that really ring on the"
                " user's computer, up to 24 hours. Always use it for timers;"
                " never claim a timer was set, changed or"
                " cancelled without calling it."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["set", "list", "cancel"],
                    },
                    "hours": {
                        "type": "number",
                        "description": "For set. Added to minutes and seconds.",
                    },
                    "minutes": {
                        "type": "number",
                        "description": (
                            "For set, e.g. 'an hour and a quarter' is hours 1,"
                            " minutes 15."
                        ),
                    },
                    "seconds": {
                        "type": "number",
                        "description": "For set. Only if the user said seconds.",
                    },
                    "label": {
                        "type": "string",
                        "description": "For set: what it is for, e.g. 'pasta'.",
                    },
                    "timer_id": {
                        "type": "integer",
                        "description": (
                            "For cancel: which timer. Not needed if only one is set."
                        ),
                    },
                },
                "required": ["action"],
            },
            category="time",
        )

    def execute(self, **params: Any) -> ToolResult:
        action = params.get("action")
        try:
            if action == "set":
                content = self._set(
                    params.get("hours"),
                    params.get("minutes"),
                    params.get("seconds"),
                    params.get("label"),
                )
            elif action == "list":
                content = self._list()
            elif action == "cancel":
                content = self._cancel(params.get("timer_id"))
            else:
                raise ValueError("action must be set, list or cancel")
        except (TypeError, ValueError, OverflowError) as exc:
            return ToolResult(tool_name="timer", content=f"Error: {exc}", success=False)
        return ToolResult(tool_name="timer", content=content, success=True)

    def _set(self, hours: Any, minutes: Any, seconds: Any, label: Any) -> str:
        parts = [float(part or 0) for part in (hours, minutes, seconds)]
        if any(part < 0 for part in parts):
            raise ValueError("hours, minutes and seconds cannot be negative")
        delay = int(parts[0] * 3600 + parts[1] * 60 + parts[2])
        if not 0 < delay <= _MAX_SECONDS:
            raise ValueError("give a time from 1 second to 24 hours")
        name = str(label or "").strip() or f"{_spoken(delay)} timer"
        with self._lock:
            timer_id = next(self._ids)
            thread = threading.Timer(delay, self._fire, args=(timer_id,))
            thread.daemon = True
            self._timers[timer_id] = (name, time.monotonic() + delay, thread)
            thread.start()
        return f"Timer {timer_id} ({name}) set. It rings in {_spoken(delay)}."

    def _fire(self, timer_id: int) -> None:
        with self._lock:
            timer = self._timers.pop(timer_id, None)
        if timer is not None:  # else it was cancelled as it fired
            _ring(timer[0])

    def _list(self) -> str:
        with self._lock:
            timers = dict(self._timers)
        if not timers:
            return "No timers are set."
        now = time.monotonic()
        return "\n".join(
            f"Timer {timer_id} ({name}): {_spoken(deadline - now)} left"
            for timer_id, (name, deadline, _) in timers.items()
        )

    def _cancel(self, timer_id: Any) -> str:
        with self._lock:
            if not self._timers:
                return "No timers are set, so there was nothing to cancel."
            if timer_id is None and len(self._timers) > 1:
                raise ValueError("several timers are set; list them and pass timer_id")
            key = next(iter(self._timers)) if timer_id is None else int(timer_id)
            if key not in self._timers:
                raise ValueError(f"there is no timer {key}")
            name, _, thread = self._timers.pop(key)
        thread.cancel()
        return f"Timer {key} ({name}) cancelled."


__all__ = ["TimerTool"]
