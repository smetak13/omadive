# Omadive

**Inspired by OpenAI's Skydive, built natively for Omarchy.** A floating orb you talk to: it sees your screen and operates your apps and terminal for you until the job is done. It runs on your Claude or Codex subscription, no API key needed.

![Omadive](preview.png)

Just say what you want:

- "Find the part of this YouTube video where the man with glasses is talking and download just that section."
- "Open Kdenlive, give this clip a warmer look, trim and crop it, and export it as a Facebook story."
- "Find the three best-rated Bluetooth gaming mice on Amazon, sort them by price and put them in my Google Sheet."
- "Resize every photo from today's trip for the web and sort them into folders by place."
- "Show me what each panel in this app does."

Listening costs nothing. Speech is recognised locally in 16 languages, and nothing reaches the model until you say something; Skydive, by contrast, streams your screen and audio to the model the whole time. Simple commands like opening apps or switching workspaces run instantly without the model, commands run in a sandbox, and anything that leaves it waits for your spoken "yes".

Omadive is an independent project, not affiliated with OpenAI.

## How it works

- `Omadive.qml` draws the orb and a speech bubble on an overlay layer above every window. Only the orb and the bubble take input; the rest of the screen stays click-through.
- `daemon/omadive.py` is started by the orb. It listens all the time while the orb is shown: `pw-record` feeds a voice activity detector (`daemon/vad.py`), each utterance goes to a local `whisper-server`, and noise and typical Whisper hallucinations are dropped.
- What you say starts a task, or, while a task runs, is handed to the agent with its next tool result, so you can correct or extend the task mid-way. "Stop" or "cancel" on its own stops it.
- Simple commands run at once, without the agent or any tokens: opening an installed app by its name, closing an app's windows, closing the focused window, showing workspace 1–10 and moving the focused window there ("open Obsidian", "close Spotify", "go to workspace 3", "move this window to workspace 2"). `daemon/instant.py` holds the phrases for every supported language, and English always works too. Slightly misheard words and app names still match ("open obsidion"), as long as only one app is that close. Anything else, or an app it cannot find, goes to the agent as usual. Whisper is started with these command words and the installed app names as its initial prompt, so it hears them more reliably.
- The agent is the `claude` CLI (default) or Codex (one long-running `codex app-server` that keeps its thread between requests), with built-in tools off and one MCP server, `daemon/mcp_server.py`, that gives it the desktop: screenshot, click, drag, scroll, type, keys, several of these in one call, apps, windows, shell commands (long ones as background jobs that report back when they finish), and reading, writing and editing files. Each new request carries a screenshot, and every action returns a fresh one once the screen settles. There is no live video stream (subscriptions only take images per turn), so three local tools stand in for it at no extra model calls: `wait_for_change` watches tiny frames locally five times a second, or reads text with `tesseract` (in English plus the selected language when its `tesseract-data-*` package is installed, which settings offers; case and accents are ignored), and wakes the agent only when the screen or a region changes or a text appears; `watch_screen` records a few seconds and tiles the frames into one timestamped image to show motion; `video_keyframes` picks scene changes and regular samples from a file or a YouTube URL (via `yt-dlp` and `ffmpeg`) into timestamped grids. The orb publishes the area it covers so its own animation never counts as a change.
- `draw_on_screen` draws boxes, points and labels over the screen on the orb's own overlay layer, aligned with the screenshot the agent sees, to show where something is or what the parts of an app do. The drawing lets clicks through and disappears when you speak or the agent acts.
- At each start Omadive lists the installed apps from their `.desktop` files in `~/.local/share/omadive/memory/apps.md`, keeping lines already there (edit the descriptions freely), adding new apps and dropping removed ones, and the agent reads the list with `list_apps` when it needs an app your notes don't name.
- While the agent works, the orb gets an accent ring and a clock showing how long the task has run; pointing at the orb shows a card with your request and the step it is on ("Running ffmpeg", "Opening omacut"). For anything longer than a few quick steps the agent first says in one sentence what it will do.
- Background jobs (ffmpeg, downloads, builds) run in the daemon, so they survive session restarts. Each running job gets a thin ring around the orb in a theme colour (up to five, the oldest outside) and the orb shows the longest running time. The bubble that announces a job lists the running jobs; afterwards, pointing at the orb shows a card with the agent's current step and every job with its time.
- The agent works silently. The bubble appears only for a question (`ask_user`), an answer, a problem or the end of a task (`tell_user`), or a confirmation. Questions and confirmations play a chime, which the bar's right-click menu can turn off. You answer out loud.
- It keeps short workflow notes ("Email: Gmail in the browser") in `~/.local/share/omadive/memory/workflow.md` and reads them at the start of each session, including the fresh sessions it starts to keep the context small. A note can carry the exact command for an effect or conversion you asked it to remember, saved next to it in `memory/recipes/`. Notes with email addresses, long numbers or secrets are refused. Edit or delete the file freely. Older versions kept this folder inside the plugin folder; it is copied over on the first start.
- When a session has added 40k tokens on top of what it started with, the agent continues in a fresh session that gets the last few exchanges of the conversation. On close, Omadive deletes the agent's session transcripts from earlier runs (keeping the run that just ended) and recipe scripts no note points to.
- "Close yourself" (or asking it to turn off or quit Omadive) hides the orb.
- Commands the agent runs go through a [bubblewrap](https://github.com/containers/bubblewrap) sandbox (`daemon/sandbox.py`) and run without asking. Inside it your user folders (Documents, Downloads, Music, Pictures, Videos, Desktop) are writable, while the system, your settings and startup files, Omadive itself, your keys and logins, and the desktop session are out of reach. Commands reach the internet only through Omadive, which asks the first time a website is used ("Connect to a website: example.com"; one approval covers the site's subdomains, but not other sites on shared hosting like `github.io`) and remembers your "yes" in `~/.config/omadive/websites.json`; opening a web page in the browser asks the same way. Remove a website from that file to be asked again. Text the agent reads on a web page or in a file therefore cannot make it install something that starts at login, read your keys, send your files to a website you did not approve or take over the desktop. Without `bwrap`, every command asks.
- Risky commands (deleting, git push, …), anything that has to leave the sandbox (sudo, installing software, commands that need the desktop), most app launches, reading private files and writing outside your user folders wait until you say "do it" or "yes"; "no" refuses. The agent must also ask before spending money, sending, posting or deleting in apps. The decision is made from your transcribed words by code, not by the model. Closing an app is not risky: the agent closes its windows the way Super + W does.
- Omadive works with your files and controls your mouse and keyboard, so keep an eye on what it does, keep backups of folders that matter, and say "stop" whenever something looks wrong.
- The daemon and the MCP server talk over a Unix socket (`daemon/hub.py`).
- Clicks go through a virtual mouse on `/dev/uinput`, the cursor moves with Hyprland's Lua dispatcher `hl.dsp.cursor.move`, typing and keys go through `wtype`.

## Requirements

- Omarchy (it ships `grim`, `wtype`, PipeWire and Python)
- `claude` signed in with a Claude subscription, or `codex` signed in with ChatGPT
- `whisper-cpp`, from Arch's `extra` repository
- write access to `/dev/uinput` for clicking, which settings sets up for you (see below)

## Install

```bash
omarchy plugin add https://github.com/smetak13/omadive --enable
```

Right-click the comet in the bar for settings; it closes when the pointer leaves it, or with another click on the comet (a left click also opens the orb). It shows which providers are signed in, greys out the others and offers to install or sign in to them in a terminal (`omarchy-install-ai-cli`, `claude auth login`, `codex login`). It also offers to install `whisper-cpp` when it is missing. When Omadive cannot use the virtual mouse, settings shows Allow clicking and the orb says so on start: it installs a one-line udev rule (`udev/70-omadive-uinput.rules`, which gives the logged-in user access to `/dev/uinput`) after you type your password in a terminal. Clicking works right after, without a restart. Until then everything except clicking, dragging and scrolling works, and when the agent tries to click, Omadive itself shows how to allow it. On first start Omadive picks the provider you are signed in to, and downloads the speech model (Whisper small, 190 MB, checked against its SHA-256) to `~/.local/share/omadive/`.

## Uninstall

```bash
omarchy plugin remove smetak13.omadive
rm -rf ~/.config/omadive ~/.local/share/omadive ~/.local/state/omadive
sudo rm -f /etc/udev/rules.d/70-omadive-uinput.rules
```

The second line removes the settings, the speech model and the usage log. The third removes the udev rule, if you allowed clicking from settings.

## Use

- Click the comet in the bar to show or hide the orb. Hiding it stops the microphone, Whisper and the agent.
- Then just talk. A glow behind the comet breathes while it listens and grows with your voice. The orb pulses while it hears you, spins while it works, and fills when it waits for your answer. Speaking while it works interrupts it: it stops at once and goes on with your new words, keeping what it was doing in mind.
- Drag the orb anywhere; it remembers the place on each monitor and opens on the focused one. Left click mutes or unmutes the microphone, right click opens a text field, middle click hides the orb.
- From a keybinding or script: `omarchy-shell smetak13.omadive stop`, `... mute`, `... unmute`, `... type`, `... ask "open Spotify"`.

## Settings

The bar's right-click menu sets the provider, its model and the language. The model list starts with the default, followed by the other models the provider offers. For Claude the default is Sonnet. For Codex it is GPT-6.2-Sol, the closest match to Sonnet in price and quality, when your account's catalog lists it, and otherwise the first model the catalog lists, Codex's own default for your plan (GPT-6-Luna on the Free plan). Switching the provider goes back to its default. Omadive listens, answers, asks for confirmation and shows its own text (settings, hints, errors) in that language, independently of Omarchy's language: English, Czech, German, Spanish, French, Italian, Dutch, Polish, Portuguese, Swedish, Turkish, Ukrainian, Russian, Japanese, Korean or Chinese. These are languages Whisper small recognises well and that have spoken yes and no words for confirmations.

Everything is stored in `~/.config/omadive/config.json`, which also takes `effort` (default `low`; for a complex task the agent asks for one level more and resumes its session at it) and `whisper_model` (a path to another ggml Whisper model). Each finished request is logged with its duration and cost to `~/.local/state/omadive/usage.jsonl`.

## Development

```bash
python3 -m unittest discover -s tests -t .
omarchy plugin validate .
```

Changes to `Omadive.qml` need `omarchy restart shell`; daemon changes apply the next time the orb opens.

Smoke tests drive the real orb in the running Omarchy shell: they open it, check that it listens and cleans up when hidden, run an instant workspace command, and give the agent one small task (a file in Documents, which counts against your Claude or Codex subscription). They switch workspaces and use the desktop, so run them only when you are not using the computer, after `omarchy restart shell` if `Omadive.qml` changed:

```bash
python3 -m unittest discover -s smoke -t .
```
