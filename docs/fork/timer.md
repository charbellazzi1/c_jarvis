# Timer

[← Everything we added](../../FORK.md)

"Set a timer for ten minutes", "how long is left?", "cancel the timer."

We added it because, without a timer tool, the model simply *said* it had set one.

## How it works

One tool, `timer`, with three actions:

| Action | Arguments |
|---|---|
| `set` | `hours`, `minutes`, `seconds` (added up, 1 second to 24 hours), optional `label` |
| `list` | none |
| `cancel` | `timer_id`, only needed when several are set |

The model passes hours and minutes as they were said. When it had to convert to seconds, Qwen turned "an hour and a quarter" into
75 seconds.

Each timer is a background `threading.Timer`. When it ends, `_ring()` shows a desktop notification
(`notify-send`) and plays a chime. The chime uses its own audio stream, so it does not cut off a reply that
is being spoken.

## Where

| Code | File |
|---|---|
| `TimerTool`, `_ring()` | [`tools/timer.py`](../../src/openjarvis/tools/timer.py) |
| Tests | [`tests/tools/test_timer.py`](../../tests/tools/test_timer.py) |

## Limits

- Timers live in memory and are **lost when Jarvis stops**. [Reminders](reminders.md) are kept.
