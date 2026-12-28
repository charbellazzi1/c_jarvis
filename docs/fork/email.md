# Email

[← Everything we added](../../FORK.md)

Two tools. **Neither can send email**: Jarvis writes, the user presses Send.

## `email_draft`: write an email

"Write an email to my brother saying I'll be late." It opens Gmail in the browser with the recipient,
subject and text filled in, using a Gmail compose link. No password or key is needed.

Recipients are looked up by name in `~/.openjarvis/contacts.toml`:

```toml
brother = "name@example.com"
```

The lookup happens inside the tool on purpose. OpenJarvis's security layer hides email addresses from cloud
models, so the model only ever handles the name. An unknown name still opens the draft, and Jarvis says the
address is missing.

## `unread_email`: read and find emails

"Do I have any new emails?", then "What does Sara want exactly?"

| Argument | Meaning |
|---|---|
| `account` | `outlook`, `gmail` or part of an address. Default: all |
| `search` | Find one email by sender or subject, and return its text |
| `days` | How far back, 1 to 30. Default 2, or 14 with `search` |
| `max_results` | Emails per account, 1 to 25. Default 10 |

A summary gets the first 200 characters of each email. A `search` gets up to 3000 characters of at most 3
matching emails per account.

**Signing in.** The accounts come from GNOME Online Accounts. The tool asks it for a short-lived token over
D-Bus with `busctl`, so Jarvis stores no password. OpenJarvis's own `outlook` connector uses app passwords,
which Microsoft no longer accepts.

**Reading:**

| | Outlook | Gmail |
|---|---|---|
| How | Microsoft Graph, `GET` only | IMAP, opened read-only |
| Which mail | Inbox | Inbox, Primary category |
| Search | Done here, over the newest 25 emails | Done by Gmail, so only matches are downloaded |

**Safety:**

- The token could also send and delete. This file must only ever read. Gmail is opened with `readonly=True`
  and fetched with `BODY.PEEK`, so nothing is even marked as read.
- `imaplib` does not check the server's certificate by default, so the tool passes
  `ssl.create_default_context()`. Keep it.
- `is_local = False`: email text is scanned for prompt injection.
- One account that fails is reported and does not hide the others.

## Where

| Code | File |
|---|---|
| `EmailDraftTool`, `_load_contacts()` | [`tools/email_draft.py`](../../src/openjarvis/tools/email_draft.py) |
| `UnreadEmailTool`; `_outlook()`, `_gmail()`; `_list_accounts()`, `_token()` (also used by the calendar) | [`tools/unread_email.py`](../../src/openjarvis/tools/unread_email.py) |
| Tests | [`tests/tools/test_email_draft.py`](../../tests/tools/test_email_draft.py), [`tests/tools/test_unread_email.py`](../../tests/tools/test_unread_email.py) |

## Limits

- Needs GNOME and `busctl`, so `unread_email` works on Linux only.
- Only *unread* mail. Once you open an email, Jarvis cannot find it.
- A draft travels in a link: at most 8000 characters, and it stays in the browser history.
- With a cloud model, the email text goes to that provider ([Privacy](setup.md#privacy)).
