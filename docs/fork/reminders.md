# Reminders

[← Everything we added](../../FORK.md)

"Remind me to call Marc tomorrow at five", "what reminders do I have?", "cancel the oven reminder."

[Timers](timer.md) are lost when Jarvis stops. Reminders are saved, so they survive a restart.

## How it works

One tool, `reminder`, with three actions:

| Action | Arguments |
|---|---|
| `set` | `text`, and either `at` (local date and time) or `in_minutes` |
| `list` | none |
| `cancel` | `reminder_id`, only needed when several are set |

A missing time or one in the past is rejected, so Jarvis asks instead of guessing. To change a reminder, the
model sets a new one and cancels the old one.

**Saving.** Reminders are stored in `~/.openjarvis/reminders.json`, readable only by the user. A new version
is written next to the file and then swapped in, so a crash cannot leave half a file. A damaged file is
reported and never overwritten.

**Announcing.** `jarvis chat` starts a `ReminderWatcher` when the tool is enabled. Every 5 seconds it looks
for due reminders:

1. It shows a desktop notification and plays the timer's chime right away.
2. In `--wake` mode it then sets `ready`. That interrupts the wait for the wake word, and `read_wake_input()`
   reads the reminder aloud. During a conversation this happens once the conversation is over, so Jarvis
   does not talk over anyone. Without `--wake`, there is only the chime and the notification.
3. Only then is the reminder deleted. If Jarvis stops before that, it is announced again at the next start.

A reminder that is more than 5 minutes late says when it was for: "You had a reminder for yesterday at 5 PM."

## Why not `openjarvis.scheduler`

Upstream's scheduler runs an agent with a prompt for each task. That needs the model and uses tokens, and it
cannot speak in a voice chat. A reminder only has to be said, which works offline.

## Where

| Code | File |
|---|---|
| `ReminderTool`, `ReminderWatcher` | [`tools/reminder.py`](../../src/openjarvis/tools/reminder.py) |
| Reading them aloud: `read_wake_input()` | [`cli/_voice_chat.py`](../../src/openjarvis/cli/_voice_chat.py) |
| Starting the watcher | [`cli/chat_cmd.py`](../../src/openjarvis/cli/chat_cmd.py) |
| Tests | [`tests/tools/test_reminder.py`](../../tests/tools/test_reminder.py), `test_due_reminders_are_said_while_waiting` in [`tests/cli/test_chat_cmd.py`](../../tests/cli/test_chat_cmd.py) |

## Limits

- Nothing is announced while Jarvis is not running or the laptop is asleep. Missed reminders come at the next
  start or wake-up. [Starting at login](autostart.md) helps.
- Reminders cannot repeat.
- Run only one Jarvis at a time: two could overwrite each other's changes. `--wake` makes sure of this, but
  typed chat does not.
