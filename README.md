# Omadive

A floating orb for the Omarchy shell that you talk to. It sees your screen and operates your apps and terminal for you. It uses your own Claude Code or Codex login, not an API key.

## How it works

- `Omadive.qml` draws the orb and a speech bubble on an overlay layer above every window. Only the orb and the bubble take input; the rest of the screen stays click-through.
- `daemon/omadive.py` is started by the orb. It listens all the time while the orb is shown: `pw-record` feeds a voice activity detector (`daemon/vad.py`), each utterance goes to a local `whisper-server`, and noise and typical Whisper hallucinations are dropped.
- What you say starts a task, or, while a task runs, is handed to the agent with its next tool result, so you can correct or extend the task mid-way. "Stop" or "cancel" on its own stops it.
- The agent is the `claude` CLI (default) or `codex exec`, with built-in tools off and one MCP server, `daemon/mcp_server.py`, that gives it the desktop: screenshot, click, scroll, type, keys, apps, windows, shell commands. Each new request carries a screenshot, and every action returns a fresh one once the screen settles.
- The agent works silently. The bubble appears only for a question (`ask_user`), an answer or a problem (`tell_user`), or a confirmation; questions and confirmations also play a chime. You answer out loud.
- It keeps short workflow notes ("Email app: Omamail") in `memory/workflow.md` in the plugin folder and reads them at the start of each session. Notes with email addresses, long numbers or secrets are refused. Edit or delete the file freely.
- "Close yourself" (or asking it to turn off or quit Omadive) hides the orb.
- Risky shell commands (deleting, sudo, system files, installing, power, disks, git push, ssh, …) are held by `daemon/safety.py` until you say "do it" or "yes"; "no" refuses. The agent must also ask before spending money, sending, posting or deleting in apps. The decision is made from your transcribed words by code, not by the model.
- The daemon and the MCP server talk over a Unix socket (`daemon/hub.py`).
- Clicks go through a virtual mouse on `/dev/uinput`, the cursor moves with Hyprland's Lua dispatcher `hl.dsp.cursor.move`, typing and keys go through `wtype`.

## Requirements

- `claude` logged in (Claude Pro/Max), or `codex` logged in with ChatGPT for the Codex backend
- `whisper-server` (`whisper-cpp`) and a ggml Whisper model, by default `~/.local/share/omadive/ggml-small-q5_1.bin`
- `pw-record`, `grim`, `wtype`, `hyprctl`, Python 3.11+
- write access to `/dev/uinput` (logind gives it to the seat user on most setups)

## Install

```bash
ln -s ~/Work/projects/omadive ~/.config/omarchy/plugins/smetak13.omadive
omarchy plugin enable smetak13.omadive
omarchy bar put smetak13.omadive --section right
```

## Use

- Click the sparkle in the bar to show or hide the orb. Hiding it stops the microphone, Whisper and the agent.
- Then just talk. The orb pulses while it hears you, spins while it works, and fills when it waits for your answer.
- Drag the orb anywhere; it remembers the place. Left click mutes or unmutes the microphone, right click opens a text field, middle click hides the orb.
- From a keybinding or script: `omarchy-shell smetak13.omadive stop`, `... mute`, `... unmute`, `... type`, `... ask "open Spotify"`.

## Settings

`~/.config/omadive/config.json`, all keys optional:

```json
{
  "backend": "claude",
  "model": "sonnet",
  "effort": "low",
  "language": "en",
  "whisper_model": "~/.local/share/omadive/ggml-small-q5_1.bin"
}
```

`backend` is `claude` or `codex`. `model` defaults to `sonnet` for Claude and to Codex's own default. Each finished request is logged with its duration and cost to `~/.local/state/omadive/usage.jsonl`.

## Development

```bash
python3 -m unittest discover -s tests -t .
omarchy plugin validate .
```

Changes to `Omadive.qml` need `omarchy restart shell`; daemon changes apply the next time the orb opens.
