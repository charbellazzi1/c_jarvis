# Starting at login

[← Everything we added](../../FORK.md)

Jarvis can start by itself when you log in, so the wake word and [reminders](reminders.md) always work. It is
a systemd *user* service, for Linux desktops.

## Install

From the repository folder:

```bash
mkdir -p ~/.config/systemd/user
sed "s|@REPO@|$PWD|" deploy/systemd/jarvis-voice.service > ~/.config/systemd/user/jarvis-voice.service
systemctl --user daemon-reload
systemctl --user enable --now jarvis-voice
```

It runs `jarvis chat --wake` through `zsh -ic`, so API keys set in `~/.zshrc` are found. With another shell,
change that line.

With a local model, also start Ollama at login (this expects it in `~/.local/bin`):

```bash
cp deploy/systemd/ollama.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now ollama
```

In `--wake` mode Jarvis never swaps a missing engine for another one, so a stopped Ollama cannot send emails to a cloud model. It
stops instead, and the service tries again after 30 seconds.

## Use

| To | Run |
|---|---|
| Turn Jarvis (and its microphone) off for now | `systemctl --user stop jarvis-voice` |
| Turn it back on | `systemctl --user start jarvis-voice` |
| Load new code or settings | `systemctl --user restart jarvis-voice` |
| Never start at login, and stop now | `systemctl --user disable --now jarvis-voice` |
| See whether it runs | `systemctl --user status jarvis-voice` |
| Read what it heard and said | `tail -f $XDG_RUNTIME_DIR/jarvis-voice.log` |

To use the [debug page](debug-page.md), stop the service, run `uv run jarvis chat --wake --debug`, and start the
service again afterwards.

## Good to know

- **Only one Jarvis listens at a time.** `hold_wake_lock()` locks `~/.openjarvis/wake.lock`. A second
  `jarvis chat --wake` says that Jarvis is already listening and stops. The system releases the lock when the
  process ends, even after a crash.
- If Jarvis stops, for example because the microphone disappeared, it starts again after 30 seconds.
- The log contains whole conversations. It is kept in memory, only readable by the user, and is gone after
  logout.
- Jarvis keeps listening while the screen is locked, so anyone in the room can ask it about email and calendar.

## Where

| Code | File |
|---|---|
| Service | [`deploy/systemd/jarvis-voice.service`](../../deploy/systemd/jarvis-voice.service) |
| `hold_wake_lock()` | [`cli/_voice_chat.py`](../../src/openjarvis/cli/_voice_chat.py) |
| Test | `test_only_one_jarvis_listens` in [`tests/cli/test_chat_cmd.py`](../../tests/cli/test_chat_cmd.py) |
