# Spoken confirmation

[← Everything we added](../../FORK.md)

A tool that changes something must ask first. The **program** enforces this, not the model: the tool does
not run until the user says yes.

> **You:** Add studying tomorrow at five.<br>
> **Jarvis:** Add Study to your Google calendar on Tuesday 29 December, 5 PM to 6 PM? Yes or no?<br>
> **You:** No. Make it two hours.<br>
> **Jarvis:** Add Study … 5 PM to 7 PM? Yes or no?<br>
> **You:** Yes.

## How it works

Upstream already had `requires_confirmation`, but it asked on the keyboard with a technical message. We
added four things.

**1. Tools word their own question.** `BaseTool.confirmation_prompt(params)` returns the sentence to ask.
If it raises `ValueError`, the call is rejected without asking, for example for a date in the past.

**2. Voice mode asks aloud.** `confirm_by_voice()` speaks the question and records the answer.

- Only an answer that exactly matches the `_YES` list approves, ignoring capitals, punctuation and the word
  "Jarvis". Silence, noise and "yes, but at two" do
  not.
- It uses its own hint words (`_YES_NO_HINT`), because the usual ones garbled short answers.
- It waits `follow_up_seconds` for an answer, or 6 seconds if that is 0.
- After a plain no, the same question is not asked again for that request, even if the model tries.
- Only one question is asked at a time, even when tools run in parallel.
- Typed chat still asks on the keyboard.

**3. Corrections are used.** An answer such as "No, make it two hours" returns `Declined(reply="...")` with the
user's words. The executor passes them to the model, which can call the tool again with the change. That
asks again. For a plain "no", another goodbye phrase or silence, the reply is empty and the model is only
told that the user declined.

**4. The program has the last word.** Told that the user refused, the model still sometimes said "I've
cancelled it". So in voice mode `truthful_reply()` corrects the answer using what was really confirmed: if
nothing was, Jarvis says "Okay, I didn't do it, because you didn't say yes."

`Declined` is always false in an `if`, so code that expects a plain yes or no still treats it as a no. Keep
it that way: returning the reply as a string would count as approval.

## Using it in a tool

```python
def confirmation_prompt(self, params: dict[str, Any]) -> str:
    return f"Delete {params['name']}?"      # also set requires_confirmation=True in the spec
```

Build the question from the same values `execute()` will use, so what is read out is what happens.

## Where

| Code | File |
|---|---|
| `BaseTool.confirmation_prompt()`, `Declined`, the check in `ToolExecutor.execute()` | [`tools/_stubs.py`](../../src/openjarvis/tools/_stubs.py) |
| `confirm_by_voice()`, `truthful_reply()`, `_YES`, `_YES_NO_HINT` | [`cli/_voice_chat.py`](../../src/openjarvis/cli/_voice_chat.py) |
| `_confirm()`, which picks voice or keyboard | [`cli/chat_cmd.py`](../../src/openjarvis/cli/chat_cmd.py) |
| Examples: `CalendarAddTool`, `CalendarChangeTool` | [`tools/calendar.py`](../../src/openjarvis/tools/calendar.py) |
| Tests: `test_only_a_clear_yes_confirms_by_voice`, `test_a_refused_action_is_never_reported_as_done`, `test_event_is_saved_only_after_a_yes`, `test_an_answer_that_is_not_yes_reaches_the_model` | [`tests/cli/test_chat_cmd.py`](../../tests/cli/test_chat_cmd.py), [`tests/tools/test_calendar.py`](../../tests/tools/test_calendar.py) |

## Limits

- It does not check *who* says yes. Anyone near the microphone can approve.
