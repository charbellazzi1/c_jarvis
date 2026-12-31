"""Show saved voice conversations in the browser, newest first.

Run: .venv/bin/python scripts/chat_history.py

Reads ~/.openjarvis/chat-history/*.jsonl and writes index.html next to them. To forget a
day, delete its .jsonl file and run this again.
"""

from __future__ import annotations

import json
import os
import webbrowser
from html import escape
from itertools import groupby

from openjarvis.cli._chat_log import history_dir

STYLE = """
:root { color-scheme: light dark; --dim: light-dark(#5a686e, #93a2a8);
  --line: light-dark(#d5dcdf, #2c373b); --accent: light-dark(#0a7488, #4fc3d9); }
body { max-width: 760px; margin: auto; padding: 20px;
  font: 16px/1.5 system-ui, sans-serif;
  background: light-dark(#f4f6f7, #101517); color: light-dark(#172024, #e4ebed); }
h1 { font-size: 22px; } h2 { font-size: 18px; margin: 32px 0 8px; }
section { border: 1px solid var(--line); border-radius: 8px; margin-bottom: 14px;
  padding: 4px 16px; background: light-dark(#fff, #181f22); }
p { margin: 10px 0; white-space: pre-wrap; overflow-wrap: anywhere; }
pre { white-space: pre-wrap; overflow-wrap: anywhere; font-size: 13px; }
summary { color: var(--dim); cursor: pointer; font-size: 14px; }
b { color: var(--accent); } small { color: var(--dim); display: block; }
"""


def steps_of(turn: dict) -> list[dict]:
    return [call["output"] for call in turn.get("calls", [])]


def details(turn: dict, steps: list[dict]) -> str:
    """Thinking, tool calls and tool results of one exchange, in order."""
    # The last call was given every earlier tool result.
    results = [m for m in turn["calls"][-1]["messages"] if m["role"] == "tool"]
    count = sum(len(step["tool_calls"]) for step in steps)
    results = results[-count:] if count else []
    lines = []
    for number, step in enumerate(steps, 1):
        lines.append(f"Step {number}")
        if step.get("thinking"):
            lines.append(f"Thinking (summary): {step['thinking']}")
        for call in step["tool_calls"]:
            lines.append(f"Tool: {call['name']} {call['arguments']}")
            if results:
                lines.append(f"Result: {results.pop(0)['content']}")
        if step["content"]:
            lines.append(f"Answer: {step['content']}")
        lines.append("")
    return "\n".join(lines).strip()


def render(turns: list[dict]) -> str:
    parts = []
    turns = sorted(turns, key=lambda t: (t["conversation"], t["time"]))
    chats = [list(g) for _, g in groupby(turns, key=lambda t: t["conversation"])]
    for day, group in groupby(reversed(chats), key=lambda c: c[0]["time"][:10]):
        parts.append(f"<h2>{escape(day)}</h2>")
        for chat in group:
            parts.append("<section>")
            for turn in chat:
                note = turn["time"][11:16]
                if turn.get("voice_score") is not None:
                    note += f" · voice match {turn['voice_score']:.2f}"
                steps = steps_of(turn)
                names = [call["name"] for step in steps for call in step["tool_calls"]]
                if names:
                    note += " · used " + ", ".join(names)
                parts.append(
                    f"<p><small>{escape(note)}</small>{escape(turn['user'])}</p>"
                    f"<p><b>Jarvis</b> {escape(turn['reply'])}</p>"
                )
                if steps:
                    parts.append(
                        "<details><summary>What the model did</summary>"
                        f"<pre>{escape(details(turn, steps))}</pre></details>"
                    )
            parts.append("</section>")
    body = "\n".join(parts) or "<p>No conversations saved yet.</p>"
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>Jarvis conversations</title><style>{STYLE}</style></head>"
        f"<body><h1>Jarvis conversations</h1>{body}</body></html>"
    )


def main() -> None:
    folder = history_dir()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    turns = []
    for path in sorted(folder.glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                turns.append(json.loads(line))
            except ValueError:  # cut off by a crash
                print(f"Skipped a damaged line in {path}")
    page = folder / "index.html"
    page.touch(mode=0o600)
    os.chmod(page, 0o600)
    page.write_text(render(turns), encoding="utf-8")
    print(f"{len(turns)} exchanges: {page}")
    webbrowser.open(page.as_uri())


if __name__ == "__main__":
    main()
