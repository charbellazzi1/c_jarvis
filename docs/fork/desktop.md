# Documents, apps and your screen

[← Everything we added](../../FORK.md)

"Write me a packing list", "open Mousepad", "what does this error on my screen mean?"

| Tool | What it does |
|---|---|
| `write_document` | Saves text as a new file in `Documents/Jarvis` and opens it in Mousepad (or the default editor). Never overwrites a file |
| `open_app` | Opens an app from the app menu by its spoken name. It cannot click or type in it |
| `look_at_screen` | Takes a screenshot of every monitor and lets the local Qwen model answer a question about it |

Jarvis decides itself whether you would rather **hear** an answer (a fact, an opinion, one or two items) or **see** it
(codes, a recipe, steps, a long list). In the second case it writes a document and only says what it thinks of it. "Read it to
me" or "write it down" overrides that. The instruction is in `~/.openjarvis/SOUL.md`. Worded as a choice, Qwen got 11
of 12 test requests right; as a strict rule ("never say codes") it was ignored in the first live try.

## Good to know

- **The screen stays on this computer.** `look_at_screen` refuses when `[engine] default` is not `ollama`. The
  picture is deleted right away, but the answer is saved in the [chat history](chat-history.md) if that is on.
- **Permission:** GNOME asks once per app that starts Jarvis whether it may take screenshots. Change it in
  Settings > Apps.
- Wayland does not tell which window is in use, so Jarvis sees all monitors, not only the active window.
- None of the three asks for a "yes" first: nothing is overwritten, sent or deleted.
- `web_search` now tells the model that it can open a page by passing its link. Some fallback results (Brave) had links that
  could not be opened; those are searched again with Yahoo.

## Running Jarvis in a terminal window

Only one Jarvis can listen at a time, so stop the background one first:

```bash
systemctl --user stop jarvis-voice
.venv/bin/jarvis chat --wake
systemctl --user start jarvis-voice   # afterwards
```

## Where

| Code | File |
|---|---|
| The three tools | [`tools/desktop.py`](../../src/openjarvis/tools/desktop.py) |
| Tests | [`tests/tools/test_desktop.py`](../../tests/tools/test_desktop.py) |
