# Gemini errors

[← Everything we added](../../FORK.md)

## Trying again

One brief "503, model overloaded" from Google used to end the whole request. The Gemini library can retry,
but upstream never turned that on. We set `retry_options` when the client is created:

- up to 4 attempts, waiting between 1 and about 4 seconds
- only for temporary errors: 429, 500, 502, 503 and 504

Only the question to the model is repeated. Tools are not run again, so nothing is saved twice.

A 429 means a usage limit was reached. The free plan allowed 15 requests a minute when we hit it, and one
spoken question can use several. A per-minute limit may clear in time; a daily one will not.

## Saying it aloud

A failure used to be silent in voice mode. Now `chat_cmd.py` says "Sorry, the AI service is too busy right
now, so I couldn't finish my answer", with other wording for a usage limit or another error. In
`--wake` mode with follow-ups on, it then keeps listening, so you can just ask again.

It only says the *answer* is missing, because a tool may already have done its job.

## Where

| Code | File |
|---|---|
| `genai.Client(...)` with `retry_options` | [`engine/cloud.py`](../../src/openjarvis/engine/cloud.py) |
| The `except` at the end of the main loop | [`cli/chat_cmd.py`](../../src/openjarvis/cli/chat_cmd.py) |
| Tests: `test_only_temporary_errors_are_retried`, `test_a_failed_answer_is_said_aloud_and_can_be_retried` | [`tests/engine/test_gemini_retry.py`](../../tests/engine/test_gemini_retry.py), [`tests/cli/test_chat_cmd.py`](../../tests/cli/test_chat_cmd.py) |

## Limits

- These retry settings apply to Gemini only. Other providers keep their own library's defaults.
- There is no backup model yet. A local Qwen model is planned.
