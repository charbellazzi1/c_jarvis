# Timer

[← Everything we added](../../FORK.md)

"Set a timer for ten minutes", "how long is left?", "cancel the timer."

We added it because, without a timer tool, the model simply *said* it had set one.

## How it works

One tool, `timer`, with three actions:

| Action | Arguments |
|---|---|
| `set` | `seconds` (1 to 86400, which is 24 hours), optional `label` |
| `list` | none |
| `cancel` | `timer_id`, only needed when several are set |

Each timer is a background `threading.Timer`. When it ends, `_ring()` shows a desktop notification
(`notify-send`) and plays a chime. The chime uses its own audio stream, so it does not cut off a reply that
is being spoken.

## Where

| Code | File |
|---|---|
| `TimerTool`, `_ring()` | [`tools/timer.py`](../../src/openjarvis/tools/timer.py) |
| Tests | [`tests/tools/test_timer.py`](../../tests/tools/test_timer.py) |

## Limits

- Timers live in memory and are **lost when Jarvis stops**. Reminders that survive a restart would need to
  be stored; `openjarvis.scheduler` is a starting point.
