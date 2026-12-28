# Calendar

[← Everything we added](../../FORK.md)

Two tools in one file, using the same GNOME Online Accounts sign-in as [email](email.md).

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

## Where

| Code | File |
|---|---|
| `CalendarTool`, `CalendarAddTool`, `_free_times()`, `_parse_new_event()` | [`tools/calendar.py`](../../src/openjarvis/tools/calendar.py) |
| `_list_accounts()`, `_token()` | [`tools/unread_email.py`](../../src/openjarvis/tools/unread_email.py) |
| Tests | [`tests/tools/test_calendar.py`](../../tests/tools/test_calendar.py) |

## Limits

- It cannot move or remove events yet, or add repeating ones. Asked to, it says nothing was changed.
- Reads at most 100 events per calendar.
- Needs GNOME and `busctl`, so it works on Linux only.
- Adding was used for real with Google. Adding to Outlook is only covered by automated tests.
