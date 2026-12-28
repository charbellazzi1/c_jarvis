"""Reminder tool — reminders for a date and time, kept across restarts.

They are saved in ``reminders.json`` in the config folder. ``ReminderWatcher``
announces them; ``jarvis chat`` runs it.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from openjarvis.core.paths import get_config_dir
from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools import timer
from openjarvis.tools._stubs import BaseTool, ToolSpec
from openjarvis.tools.calendar import _spoken_time

logger = logging.getLogger(__name__)

_CHECK_SECONDS = 5.0
_LATE = timedelta(minutes=5)

# ponytail: one lock per process; two Jarvis processes could overwrite each
# other's change. Use SQLite if reminders are ever edited from several places.
_lock = threading.Lock()


def _now() -> datetime:
    return datetime.now().astimezone()


def _path() -> Path:
    return get_config_dir() / "reminders.json"


def _load() -> list[dict[str, Any]]:
    """Return ``{"id", "text", "due"}`` entries, soonest first."""
    try:
        items = json.loads(_path().read_text(encoding="utf-8"))
        for item in items:
            item["due"] = datetime.fromisoformat(item["due"]).astimezone()
            item["id"], item["text"] = int(item["id"]), str(item["text"])
    except FileNotFoundError:
        return []
    except (KeyError, TypeError, ValueError) as exc:
        # Do not start afresh: saving would erase what is still in there.
        raise ValueError(f"{_path()} is damaged ({exc})") from exc
    return sorted(items, key=lambda item: item["due"])


def _save(items: list[dict[str, Any]]) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [{**item, "due": item["due"].isoformat()} for item in items]
    # Written next to it and swapped in, so a crash cannot leave half a file.
    partial = path.with_suffix(".tmp")
    partial.touch(mode=0o600)
    partial.write_text(json.dumps(rows, ensure_ascii=False, indent=1), "utf-8")
    os.replace(partial, path)


def _spoken_when(moment: datetime) -> str:
    days = (moment.date() - _now().date()).days
    near = {-1: "yesterday", 0: "today", 1: "tomorrow"}.get(days)
    day = near or f"{moment:%A} {moment.day} {moment:%B}"
    return f"{day} at {_spoken_time(moment)}"


@ToolRegistry.register("reminder")
class ReminderTool(BaseTool):
    """Set, list and cancel reminders that survive a restart."""

    tool_id = "reminder"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="reminder",
            description=(
                "Set, list or cancel reminders. Jarvis says them aloud at their time,"
                " and they are kept if it restarts. Use it whenever the user says"
                " 'remind me'; use timer only for countdowns such as cooking, and"
                " calendar_add only for calendar events. If no time was given, ask"
                " for it. Reminders cannot repeat. Never claim one was set, changed"
                " or cancelled without calling this. To change one, set the new one,"
                " then cancel the old one."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["set", "list", "cancel"]},
                    "text": {
                        "type": "string",
                        "description": "For set: what to do, e.g. 'call Marc'.",
                    },
                    "at": {
                        "type": "string",
                        "description": "For set: local time, YYYY-MM-DDTHH:MM.",
                    },
                    "in_minutes": {
                        "type": "number",
                        "description": "For set, instead of at: 'in two hours' = 120.",
                    },
                    "reminder_id": {
                        "type": "integer",
                        "description": (
                            "For cancel: its number from list. Not needed if there"
                            " is only one."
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
            with _lock:
                if action == "set":
                    content = self._set(params)
                elif action == "list":
                    content = self._list()
                elif action == "cancel":
                    content = self._cancel(params.get("reminder_id"))
                else:
                    raise ValueError("action must be set, list or cancel")
        except (OSError, TypeError, ValueError, OverflowError) as exc:
            return ToolResult(
                tool_name="reminder", content=f"Error: {exc}", success=False
            )
        return ToolResult(tool_name="reminder", content=content, success=True)

    def _set(self, params: dict[str, Any]) -> str:
        text = " ".join(str(params.get("text") or "").split())[:200]
        if not text:
            raise ValueError("text is required: what should the user be reminded of?")
        at, minutes = str(params.get("at") or "").strip(), params.get("in_minutes")
        if bool(at) == (minutes is not None):
            raise ValueError("give either at or in_minutes; ask the user when")
        if minutes is not None:
            due = _now() + timedelta(minutes=float(minutes))
        elif len(at) <= len("YYYY-MM-DD"):
            raise ValueError("at needs a time too; ask the user at what time")
        else:
            due = datetime.fromisoformat(at).astimezone()
        if due <= _now():
            raise ValueError("that time is in the past; check it with the user")
        items = _load()
        number = max((item["id"] for item in items), default=0) + 1
        _save([*items, {"id": number, "text": text, "due": due}])
        return f"Reminder {number} set for {_spoken_when(due)}: {text}"

    def _list(self) -> str:
        return (
            "\n".join(
                f"Reminder {item['id']}: {_spoken_when(item['due'])}, {item['text']}"
                for item in _load()
            )
            or "No reminders are set."
        )

    def _cancel(self, reminder_id: Any) -> str:
        items = _load()
        if not items:
            return "No reminders are set, so there was nothing to cancel."
        if reminder_id is None and len(items) > 1:
            raise ValueError("several reminders are set; list them, pass reminder_id")
        number = items[0]["id"] if reminder_id is None else int(reminder_id)
        found = next((item for item in items if item["id"] == number), None)
        if found is None:
            raise ValueError(f"there is no reminder {number}")
        _save([item for item in items if item is not found])
        return f"Reminder {number} cancelled: {found['text']}"


class ReminderWatcher:
    """Ring due reminders, including those missed while Jarvis was not running.

    With ``spoken``, a reminder is kept until ``take()`` hands it over to be read
    aloud, and ``ready`` is set while some are waiting. A reminder that was not
    handed over yet rings again after a restart.
    """

    def __init__(self, *, spoken: bool) -> None:
        self.ready = threading.Event()
        self._spoken = spoken
        self._stop = threading.Event()
        self._rung: list[dict[str, Any]] = []
        self._waiting: list[dict[str, Any]] = []  # rung, but not said yet

    def start(self) -> None:
        threading.Thread(target=self._run, name="reminders", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def take(self) -> list[str]:
        """Return the sentences to say now, and forget those reminders."""
        with _lock:
            self.ready.clear()
            waiting, self._waiting = self._waiting, []
            try:
                items = _load()
                _save([item for item in items if item not in waiting])
            except (OSError, ValueError):  # still say them
                logger.warning("Could not clear the reminders", exc_info=True)
                items = waiting
            # One that was cancelled after it rang is no longer worth saying.
            return [_sentence(item) for item in waiting if item in items]

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.check()
            except Exception:  # keep trying: the next check may work
                logger.warning("Could not check the reminders", exc_info=True)
            self._stop.wait(_CHECK_SECONDS)

    def check(self) -> None:
        with _lock:
            due = [i for i in _load() if i["due"] <= _now() and i not in self._rung]
        for item in due:
            timer._ring(_sentence(item), title="Jarvis reminder")
            with _lock:
                self._rung.append(item)
                self._waiting.append(item)
        if due and self._spoken:
            self.ready.set()
        elif due:
            self.take()


def _sentence(item: dict[str, Any]) -> str:
    if _now() - item["due"] > _LATE:
        return f"You had a reminder for {_spoken_when(item['due'])}: {item['text']}."
    return f"Reminder: {item['text']}."


__all__ = ["ReminderTool", "ReminderWatcher"]
