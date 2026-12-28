# Calendar

[← Everything we added](../../FORK.md)

Three tools in one file, using the same GNOME Online Accounts sign-in as [email](email.md).

## `calendar`: read events and free time

"What do I have tomorrow?", "When am I free today?" Arguments: `start` (default today) and `days` (1 to 60,
default 1).

- Reads Outlook through Microsoft Graph and Google through the Calendar API, and merges them in local time.
- Skips cancelled and declined events, and Google calendars that are not ticked.
- **Free time is worked out in code** by `_free_times()`, for periods up to 7 days. It starts from now,
  handles overlapping events, ignores gaps under 15 minutes, and does not count all-day events as busy.
  When this was left to the model, it offered hours that had already passed.
- If an account cannot be read, it says so and lists no free time, because that could be wrong.
- Guest lists and event notes are not passed to the model.

## `calendar_add`: add an event

"Add lunch with Marc on Friday at one." Arguments: `title`, `start`, and optionally `minutes` (default 60, at
most 1440),
`place` and `account` (`google` by default, or `outlook`). A `start` without a time makes an all-day event.

1. `_parse_new_event()` checks the details. A missing title or a past date is rejected without asking.
2. `confirmation_prompt()` words the question, and the user must say yes
   ([Spoken confirmation](confirmation.md)).
3. `_add_google()` or `_add_outlook()` saves it.

It reports exactly what happened. If the connection drops while saving, it says the event *may or may not*
have been saved, and tells the model not to try again, so that it is not added twice.

It always uses your main calendar in that account, and never invites other people.

## `calendar_change`: remove or move an event

"Remove studying tomorrow", "Move it to six", "Make it two hours."

| Argument | Meaning |
|---|---|
| `action` | `remove` or `move` |
| `title`, `start` | Which event: its title, and its day or start time |
| `new_start` | For `move`. A date alone changes the day and keeps the time |
| `minutes` | For `move`: a new length. Works without `new_start` |
| `account` | `google` or `outlook`, only if the user names one |

1. `_find_event()` looks for the event **before** asking. If nothing matches, or several events do, it
   returns an error so that Jarvis asks which one, instead of guessing.
2. `confirmation_prompt()` reads out the real title and time (for a move, `_move_question()` says only what
   changes, to keep it short), and remembers that exact event in `_asked`.
3. `execute()` only acts on a remembered event. Without a confirmation it refuses.

Safeguards:

- Of a repeating event, only that day changes.
- Events with other guests are refused, because changing them could email those people. So are read-only
  calendars. `_why_locked()` decides this.
- Error messages leave out event titles, because they skip the prompt-injection scan.

## Where

| Code | File |
|---|---|
| `CalendarTool`, `CalendarAddTool`, `CalendarChangeTool`, `_free_times()`, `_parse_new_event()`, `_find_event()`, `_moved()` | [`tools/calendar.py`](../../src/openjarvis/tools/calendar.py) |
| `_list_accounts()`, `_token()` | [`tools/unread_email.py`](../../src/openjarvis/tools/unread_email.py) |
| Tests | [`tests/tools/test_calendar.py`](../../tests/tools/test_calendar.py) |

## Limits

- It cannot add repeating events, change a whole series, or rename an event.
- An all-day event can only move to another day.
- Reads at most 100 events per calendar.
- Needs GNOME and `busctl`, so it works on Linux only.
- Adding, removing and moving were used for real with Google. In Outlook they are only covered by automated
  tests.
