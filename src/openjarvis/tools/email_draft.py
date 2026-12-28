"""Email draft tool — opens a filled-in Gmail compose window; never sends.

Recipients are looked up by name in ``contacts.toml`` in the config directory
(``brother = "name@example.com"``). The lookup happens here, so addresses never
reach a cloud model, whose input has them redacted anyway.
"""

from __future__ import annotations

import re
import webbrowser
from typing import Any
from urllib.parse import quote, urlencode

import tomllib

from openjarvis.core.paths import get_config_dir
from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec

_COMPOSE_URL = "https://mail.google.com/mail/?"
_ADDRESS = re.compile(r"[^\s@,;<>\"]+@[^\s@,;<>\"]+\.[^\s@,;<>\"]+")
_MAX_URL_CHARS = 8000  # longer links are cut off or refused


def _load_contacts() -> dict[str, str]:
    """Return lower-cased contact name -> address; empty without a file."""
    try:
        text = (get_config_dir() / "contacts.toml").read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    return {
        name.strip().lower(): str(address).strip()
        for name, address in tomllib.loads(text).items()
    }


def _resolve(recipient: str, contacts: dict[str, str]) -> str | None:
    if _ADDRESS.fullmatch(recipient):
        return recipient
    name = recipient.lower().removeprefix("my ").strip()
    address = contacts.get(name, "")
    return address if _ADDRESS.fullmatch(address) else None


@ToolRegistry.register("email_draft")
class EmailDraftTool(BaseTool):
    """Write an email for the user to review and send themselves."""

    # ponytail: the draft travels in a link, so it is limited in length and kept
    # in browser history; use Gmail's drafts API if either becomes a problem.

    tool_id = "email_draft"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="email_draft",
            description=(
                "Write an email and open it in the user's Gmail, filled in and"
                " ready to review. It does NOT send: the user presses Send."
                " Use it whenever the user asks to write or send an email, and"
                " write the full subject and body yourself. Never say the email"
                " was sent."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "to": {
                        "type": "string",
                        "description": (
                            "Who it is for, as the user said it, e.g. 'brother' or"
                            " 'Sara'; comma-separated if several. The address is"
                            " looked up in the user's contacts. Never invent an"
                            " address."
                        ),
                    },
                    "subject": {"type": "string", "description": "Subject line."},
                    "body": {
                        "type": "string",
                        "description": "Plain text body, without markdown.",
                    },
                },
                "required": ["subject", "body"],
            },
            category="email",
        )

    def execute(self, **params: Any) -> ToolResult:
        subject = str(params.get("subject") or "").strip()
        body = str(params.get("body") or "").strip()
        if "\n" not in body:  # models sometimes escape line breaks twice
            body = body.replace("\\n", "\n")
        if not body:
            return self._result("Error: the email needs a body.", success=False)

        try:
            contacts = _load_contacts()
        except (OSError, ValueError) as exc:
            return self._result(f"Error: contacts.toml: {exc}", success=False)
        wanted = [p.strip() for p in str(params.get("to") or "").split(",")]
        found = {p: _resolve(p, contacts) for p in wanted if p}
        addresses = [address for address in found.values() if address]
        unknown = [p for p, address in found.items() if not address]

        query = {"view": "cm", "fs": "1", "su": subject, "body": body}
        if addresses:
            query["to"] = ",".join(addresses)
        url = _COMPOSE_URL + urlencode(query, quote_via=quote)
        if len(url) > _MAX_URL_CHARS:
            return self._result(
                "Error: the email is too long to open. Write a shorter one.",
                success=False,
            )
        if not webbrowser.open(url):
            return self._result("Error: could not open a browser.", success=False)

        message = "The draft is open in the browser. It has NOT been sent."
        if unknown:
            message += f" No saved contact for: {', '.join(unknown)}."
        if not addresses:
            message += " The user still has to fill in the recipient."
        return self._result(message, success=True)

    @staticmethod
    def _result(content: str, *, success: bool) -> ToolResult:
        return ToolResult(tool_name="email_draft", content=content, success=success)


__all__ = ["EmailDraftTool"]
