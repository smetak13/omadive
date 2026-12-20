import json
import os
import queue
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path

from daemon.agent import ClaudeAgent
from daemon.apps import launch_ids, update_catalog
from daemon.codex import CodexAgent
from daemon.desktop import Desktop, focused_app
from daemon.files import STATE_DIR
from daemon.hub import HubServer
from daemon.instant import parse as parse_instant, run as run_instant, whisper_prompt
from daemon.jobs import Jobs, program_name
from daemon.listener import Listener
from daemon.memory import MEMORY_DIR, Memory, carry_over_memory
from daemon.proxy import SOCKET_NAME, EgressProxy
from daemon.safety import reply_intent
from daemon.sites import site_of
from daemon.setup import LANGUAGES, WHISPER_MODEL_PATH, available_models, default_model, choose_backend, download_whisper_model, find, pointer_allowed, provider_status, read_config
from daemon.speech import Whisper
from daemon.strings import Strings
from daemon.vad import RATE

REPO = Path(__file__).resolve().parent.parent
LEGACY_MEMORY_DIR = REPO / "memory"
MEMORY_PATH = MEMORY_DIR / "workflow.md"
APPS_PATH = MEMORY_DIR / "apps.md"
WEBSITES_PATH = Path.home() / ".config" / "omadive" / "websites.json"
DEFAULTS = {
    "backend": "",
    "model": "",
    "effort": "low",
    "language": "en",
    "whisper_model": "",
    "sound": "on",
}
REPLY_TIMEOUT_SECONDS = 300
ESCALATE_DELAY_SECONDS = 0.2
CONTEXT_BUDGET = 40000
CONVERSATION_LINES = 12
CONVERSATION_LINE_CHARS = 300
NO_RESPONSE = "No response requested."
SESSION_NAME = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}(\.jsonl)?")
RECENT_ACTIONS = 12
SCREEN_ACTIONS = {"click", "drag", "scroll", "type_text", "press_keys", "do_actions", "launch_app", "focus_window", "show_workspace", "close_window", "move_window"}
EFFORT_LEVELS = ["low", "medium", "high", "xhigh", "max"]
PROVIDER_NAMES = {"claude": "Claude", "codex": "OpenAI Codex"}
ATTENTION_SOUND = "/usr/share/sounds/freedesktop/stereo/window-question.oga"
HALLUCINATIONS = {"thank you", "thanks", "thanks for watching", "thank you for watching", "thank you very much", "you", "bye", "děkuji", "děkuji za pozornost"}
CLOSE_VERB = re.compile(r"\b(?:close|quit|exit|off|shut down|hide|goodbye|bye)\b")
CLOSE_TARGET = re.compile(r"\b(?:yourself|omadive)\b")
MAX_CLOSE_COMMAND_WORDS = 6
STOP_PHRASES = {"stop", "stop it", "stop stop", "cancel", "cancel it", "wait", "hold on", "zastav", "stůj", "stop omadive"}


def higher_effort(effort):
    return EFFORT_LEVELS[min(EFFORT_LEVELS.index(effort) + 1, len(EFFORT_LEVELS) - 1)]


def fresh_session_note(request, actions):
    return (
        f"Go on with this task: {request}\n"
        "Your earlier steps were cleared from your memory to save tokens; they are done. "
        f"Your last actions, oldest first: {'; '.join(actions) or 'none'}.\n"
        "Look at the screen and continue from how things are now, without redoing finished steps."
    )


STATUS_KEYS = {
    "screenshot": "status.looking", "find_ui": "status.looking",
    "draw_on_screen": "status.marking",
    "list_windows": "status.windows", "focus_window": "status.windows", "move_window": "status.windows", "show_workspace": "status.windows",
    "close_window": "status.closing",
    "wait_for_change": "status.waiting",
    "watch_screen": "status.watching",
    "video_keyframes": "status.video",
    "job_status": "status.job",
    "use_more_effort": "status.thinking",
    "list_apps": "status.apps",
    "remember": "status.notes", "forget": "status.notes",
}
COMMAND_STATUS_KEYS = {"run_command": "status.running", "launch_app": "status.opening"}
INPUT_STATUS_KEYS = {
    "click": ("status.using", "status.working"), "drag": ("status.using", "status.working"),
    "scroll": ("status.using", "status.working"), "press_keys": ("status.using", "status.working"),
    "do_actions": ("status.using", "status.working"), "invoke_ui": ("status.using", "status.working"), "type_text": ("status.typingIn", "status.typing"),
}
FILE_STATUS_KEYS = {"read_file": "status.reading", "write_file": "status.writing", "edit_file": "status.editing"}


def action_status(strings, tool, arguments, app=""):
    if tool in INPUT_STATUS_KEYS:
        with_app, without_app = INPUT_STATUS_KEYS[tool]
        return strings.t(with_app, app) if app else strings.t(without_app)
    if tool in COMMAND_STATUS_KEYS:
        return strings.t(COMMAND_STATUS_KEYS[tool], program_name(arguments.get("command", "")))
    if tool in FILE_STATUS_KEYS:
        return strings.t(FILE_STATUS_KEYS[tool], Path(arguments.get("path", "")).name)
    if tool in STATUS_KEYS:
        return strings.t(STATUS_KEYS[tool])
    return None


def conversation_note(lines):
    if not lines:
        return ""
    return "Conversation so far, oldest first:\n" + "".join(f"- {line}\n" for line in lines) + "\n"


def transcript_directories():
    folder = re.sub(r"[/.]", "-", str(STATE_DIR))
    return [Path.home() / ".claude" / "projects" / folder, Path(f"/tmp/claude-{os.getuid()}") / folder]


def remove_older_transcripts(directory, before):
    if not directory.exists():
        return
    for path in directory.iterdir():
        if SESSION_NAME.fullmatch(path.name) and path.stat().st_mtime < before:
            shutil.rmtree(path) if path.is_dir() else path.unlink()


def earlier_request_note(request, told):
    told_part = f" You told the user: {told}" if told else ""
    return f"(Your previous request: {request}.{told_part})\n\n"


def job_notice(job):
    return f"Background job {job['id']} ({job['command']}) finished with exit code {job['code']}. End of its output:\n{job['output']}\nCheck the result and continue the task it belongs to; tell the user only what they need."


def play_sound(path):
    if os.path.exists(path):
        subprocess.Popen(["pw-play", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def load_config():
    config = {**DEFAULTS, **read_config()}
    config["providers"] = provider_status()
    config["backend"] = choose_backend(config["backend"], config["providers"])
    config["model"] = config["model"] or default_model(available_models(config["backend"]))
    config["whisper_model"] = os.path.expanduser(config["whisper_model"] or str(WHISPER_MODEL_PATH))
    return config


def clean_transcript(transcript):
    return " ".join(re.sub(r"\([^)]*\)|\[[^\]]*\]|\*[^*]*\*", " ", transcript).split())


def is_speech(transcript):
    return any(character.isalnum() for character in clean_transcript(transcript))


def plain_words(text):
    return " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())


def is_noise(text):
    return plain_words(text) in HALLUCINATIONS


def is_close_command(text):
    words = plain_words(text)
    short = len(words.split()) <= MAX_CLOSE_COMMAND_WORDS
    return short and bool(CLOSE_VERB.search(words)) and bool(CLOSE_TARGET.search(words))


def is_stop_command(text):
    return plain_words(text) in STOP_PHRASES


def interruption(request, text):
    return (
        f"You were interrupted while working on: {request}\n"
        f"The user just said: {text}\n"
        "Their new words come first: they may correct, extend or replace the task. "
        "Look at the screen and go on from how things are now, without redoing finished steps."
    )


def load_websites(path):
    try:
        return {site_of(host) for host in json.loads(path.read_text())}
    except (OSError, ValueError):
        return set()


def save_websites(path, hosts):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(sorted(hosts), indent=1) + "\n")
    temporary.replace(path)


def require_private_directory(path):
    info = path.lstat()
    if not path.is_absolute() or not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise PermissionError(f"Expected a private runtime directory owned by the current user: {path}")


class Daemon:
    def __init__(self, config):
        self.config = config
        self.strings = Strings(config["language"])
        self.output_lock = threading.Lock()
        self.lock = threading.Lock()
        self.ask_lock = threading.Lock()
        self.busy = False
        self.muted = False
        self.ready_to_listen = False
        self.inbox = []
        self.notices = []
        self.request = ""
        self.waiter = None
        self.last_said = ""
        self.context_tokens = 0
        self.context_start = None
        self.recent_actions = []
        self.last_told = ""
        runtime = os.environ.get("XDG_RUNTIME_DIR")
        if runtime:
            require_private_directory(Path(runtime))
            (Path(runtime) / "omadive").mkdir(mode=0o700, exist_ok=True)
        self.runtime = tempfile.TemporaryDirectory(prefix="omadive-", dir=runtime or "/tmp")
        self.runtime_dir = Path(self.runtime.name)
        require_private_directory(self.runtime_dir)
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        self.hub = HubServer(str(self.runtime_dir / f"hub-{os.getpid()}.sock"), self.respond)
        self.host_lock = threading.Lock()
        self.websites_path = WEBSITES_PATH
        self.approved_hosts = load_websites(WEBSITES_PATH)
        self.refused_hosts = set()
        self.proxy = EgressProxy(str(self.runtime_dir / SOCKET_NAME), self.approve_host)
        self.desktop = Desktop(pointer=None)
        self.speech = queue.Queue()
        self.listener = Listener(self.on_listener_event)
        self.jobs = Jobs(self.on_job_done, proxy=self.proxy.path)
        self.started_at = time.time()
        self.conversation = []
        carry_over_memory(LEGACY_MEMORY_DIR, MEMORY_DIR)
        self.memory = Memory(MEMORY_PATH)
        update_catalog(APPS_PATH)
        self.whisper = Whisper(config["whisper_model"], config["language"], whisper_prompt(config["language"], list(launch_ids(APPS_PATH))))
        self.instructions = (REPO / "daemon" / "system_prompt.md").read_text().replace("{language}", LANGUAGES[self.config["language"]])
        self.agent = self._make_agent()

    def _system_prompt(self):
        return "\n\n".join(part for part in [self.instructions, self.memory.as_prompt()] if part)

    def _make_agent(self):
        system_prompt = self._system_prompt()
        if self.config["backend"] == "codex":
            return CodexAgent(
                executable=find("codex") or "codex",
                model=self.config["model"],
                effort=self.config["effort"],
                python=sys.executable,
                repo=str(REPO),
                hub_path=self.hub.path,
                system_prompt=system_prompt,
                workdir=str(STATE_DIR),
                emit=self.on_agent_event,
            )
        return ClaudeAgent(
            executable=find("claude") or "claude",
            model=self.config["model"],
            effort=self.config["effort"],
            mcp_config_path=self._write_mcp_config(),
            system_prompt=system_prompt,
            workdir=str(STATE_DIR),
            emit=self.on_agent_event,
        )

    def _write_mcp_config(self):
        path = self.runtime_dir / f"mcp-{os.getpid()}.json"
        server = {
            "command": sys.executable,
            "args": ["-m", "daemon.mcp_server"],
            "env": {"PYTHONPATH": str(REPO), "OMADIVE_HUB": self.hub.path},
        }
        path.write_text(json.dumps({"mcpServers": {"omadive": server}}))
        return str(path)

    def send(self, message):
        with self.output_lock:
            sys.stdout.write(json.dumps(message, ensure_ascii=False) + "\n")
            sys.stdout.flush()

    def mic(self, value):
        self.send({"type": "mic", "value": value})

    def work(self, value):
        self.send({"type": "work", "value": value})

    def on_listener_event(self, event):
        if event[0] == "level":
            self.send({"type": "level", "value": event[1]})
        elif event[0] == "start":
            self.mic("hearing")
        elif event[0] == "discard":
            self.mic("idle")
        elif event[0] == "utterance":
            self.mic("transcribing")
            self.speech.put(event[1])

    def _transcribe_forever(self):
        while True:
            audio = self.speech.get()
            path = self.runtime_dir / f"speech-{os.getpid()}.wav"
            with wave.open(str(path), "wb") as recording:
                recording.setnchannels(1)
                recording.setsampwidth(2)
                recording.setframerate(RATE)
                recording.writeframes(audio)
            try:
                transcript = clean_transcript(self.whisper.transcribe(str(path)))
            except Exception as error:
                self.send({"type": "error", "text": self.strings.t("daemon.transcriptionFailed", error)})
                transcript = ""
            if self.listener.running:
                self.mic("idle")
            if is_speech(transcript) and not is_noise(transcript):
                self.on_utterance(transcript)

    def on_utterance(self, text):
        self.send({"type": "heard", "text": text})
        self._log("User", text)
        with self.lock:
            if self.waiter is not None:
                self.waiter.put(text)
                return
            self.refused_hosts.clear()
            if is_close_command(text):
                self._quit_locked()
                return
            if self.busy and is_stop_command(text):
                self._stop_locked()
                return
            if not self.busy and self._run_instant(text):
                return
            if self.busy:
                self.agent.stop()
                text = interruption(self.request, text)
            else:
                self.send({"type": "task", "text": text})
            self.busy = True
        self._start_turn(text)

    def _run_instant(self, text):
        command = parse_instant(text, self.config["language"])
        if command is None:
            return False
        try:
            return run_instant(command, self.desktop, launch_ids(APPS_PATH))
        except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError):
            return False

    def on_notice(self, text):
        with self.lock:
            if self.busy:
                self.notices.append(text)
                return
            self.busy = True
        self._start_turn(text)

    def _escalate(self):
        self.agent.stop()
        self.agent.set_effort(higher_effort(self.config["effort"]))
        self.agent.send(f"You now have more effort. Do the whole task from the start: {self.request}")

    def _continue_in_fresh_session(self):
        self.agent.reset(self._system_prompt())
        self._send_with_screen(conversation_note(self.conversation) + fresh_session_note(self.request, self.recent_actions))

    def _start_turn(self, text):
        if self.context_tokens > CONTEXT_BUDGET:
            self.agent.reset(self._system_prompt())
            self.context_tokens = 0
            self.context_start = None
            text = conversation_note(self.conversation[:-1]) + earlier_request_note(self.request, self.last_told) + text
        self.request = text
        self.recent_actions = []
        self.work("working")
        self.last_said = ""
        self._send_with_screen(text)

    def _send_with_screen(self, text):
        try:
            _, image = self.desktop.screenshot()
        except Exception:
            image = None
        note = "\n\n(The current screen is attached.)" if image else ""
        self.agent.send(text + note, image)

    def on_agent_event(self, event):
        if event["type"] == "say":
            self.last_said = event["text"]
            if event["text"].strip() != NO_RESPONSE:
                self._log("You", event["text"])
        elif event["type"] == "context":
            if self.context_start is None:
                self.context_start = event["tokens"]
            self.context_tokens = event["tokens"] - self.context_start
        elif event["type"] in ("action", "error"):
            if event["type"] == "action":
                self._note_action(event)
                app = focused_app() if event["tool"] in INPUT_STATUS_KEYS else ""
                status = action_status(self.strings, event["tool"], event["input"], app)
                if status:
                    self.send({"type": "status", "text": status})
                if event["tool"] in SCREEN_ACTIONS:
                    self.send({"type": "draw", "monitor": "", "marks": []})
            self.send(event)
        elif event["type"] == "done":
            self._log_usage(event)
            self.agent.set_effort(self.config["effort"])
            if self.last_said.rstrip().endswith("?"):
                self.send({"type": "tell", "text": self.last_said})
            with self.lock:
                follow_up = "\n\n".join(self.notices + ([f"The user said: {' / '.join(self.inbox)}"] if self.inbox else []))
                self.inbox = []
                self.notices = []
                self.busy = bool(follow_up)
            if follow_up:
                self._start_turn(follow_up)
            else:
                self.work("idle")

    def _chime(self, path):
        if self.config["sound"] == "on":
            play_sound(path)

    def _log(self, speaker, text):
        line = f"{speaker}: {' '.join(text.split())[:CONVERSATION_LINE_CHARS]}"
        if not self.conversation or self.conversation[-1] != line:
            self.conversation = (self.conversation + [line])[-CONVERSATION_LINES:]

    def _note_action(self, event):
        if event["tool"] in ("tell_user", "ask_user"):
            self.last_told = event["input"].get("message") or event["input"].get("question", "")
            self._log("You", self.last_told)
        compact = json.dumps(event["input"], ensure_ascii=False, separators=(",", ":"))
        self.recent_actions = (self.recent_actions + [f"{event['tool']} {compact}"])[-RECENT_ACTIONS:]

    def on_job_done(self, job):
        self._send_jobs()
        self.on_notice(job_notice(job))

    def _send_jobs(self):
        self.send({"type": "jobs", "jobs": self.jobs.running()})

    def _log_usage(self, event):
        with open(STATE_DIR / "usage.jsonl", "a") as log:
            entry = {"time": time.time(), "backend": self.config["backend"], "model": self.config["model"], **event}
            log.write(json.dumps(entry) + "\n")

    def respond(self, request):
        op = request.get("op")
        if op == "inbox":
            with self.lock:
                messages, self.inbox = self.inbox, []
                restart = self.busy and self.context_tokens > CONTEXT_BUDGET
                if restart:
                    self.context_tokens = 0
                    self.context_start = None
            if restart:
                threading.Timer(ESCALATE_DELAY_SECONDS, self._continue_in_fresh_session).start()
            return {"messages": messages}
        if op == "draw":
            self.send({"type": "draw", "monitor": request.get("monitor", ""), "marks": request.get("marks", [])})
            return {}
        if op == "tell":
            self.send({"type": "tell", "text": request.get("message", "")})
            return {}
        if op == "pointer_unavailable":
            self.tell_how_to_allow_clicking()
            return {}
        if op == "escalate":
            threading.Timer(ESCALATE_DELAY_SECONDS, self._escalate).start()
            return {}
        if op == "start_job":
            job_id = self.jobs.start(request["command"], request.get("label", ""), request["sandboxed"])
            self._send_jobs()
            return {"id": job_id}
        if op == "job_status":
            return {"status": self.jobs.status(request["id"])}
        if op == "approve_host":
            return {"approved": self.approve_host(request["host"])}
        if op == "quit":
            with self.lock:
                self._quit_locked()
            return {}
        if op == "ask":
            return {"reply": self._wait_for_reply("ask", request.get("question", ""))}
        if op == "confirm":
            action = request.get("action", "")
            if "risk" in request:
                action = f"{self.strings.t('risk.' + request['risk'])}: {request['command']}"
            reply = self._wait_for_reply("confirm", action)
            return {"approved": reply_intent(reply) == "yes", "reply": reply}
        return {"error": f"unknown op {op}"}

    def approve_host(self, host):
        host = site_of(host)
        with self.host_lock:
            if host in self.approved_hosts:
                return True
            if host in self.refused_hosts:
                return False
            reply = self._wait_for_reply("confirm", f"{self.strings.t('risk.connect to a website')}: {host}")
            approved = reply_intent(reply) == "yes"
            (self.approved_hosts if approved else self.refused_hosts).add(host)
            if approved:
                save_websites(self.websites_path, self.approved_hosts)
            return approved

    def _wait_for_reply(self, kind, text):
        with self.ask_lock:
            waiter = queue.Queue()
            with self.lock:
                self.waiter = waiter
            self.work("waiting")
            self.send({"type": kind, "text": text})
            self._chime(ATTENTION_SOUND)
            try:
                reply = waiter.get(timeout=REPLY_TIMEOUT_SECONDS)
            except queue.Empty:
                reply = None
            with self.lock:
                self.waiter = None
                still_busy = self.busy
            self.send({"type": "clear"})
            if still_busy:
                self.work("working")
            return reply or ""

    def _stop_locked(self):
        self.agent.stop()
        self.busy = False
        self.inbox = []
        if self.waiter is not None:
            self.waiter.put(None)
        self.send({"type": "clear"})
        self.work("idle")

    def _quit_locked(self):
        self._stop_locked()
        self.send({"type": "quit"})

    def stop(self):
        with self.lock:
            self._stop_locked()

    def set_muted(self, muted):
        self.muted = muted
        if not self.ready_to_listen:
            return
        if muted:
            self.listener.stop()
            self.mic("off")
        else:
            self.listener.start()
            self.mic("idle")

    def handle(self, command):
        kind = command.get("type")
        if kind == "ask" and command.get("text", "").strip():
            self.on_utterance(command["text"].strip())
        elif kind == "mute":
            self.set_muted(True)
        elif kind == "unmute":
            self.set_muted(False)
        elif kind == "stop":
            self.stop()
        elif kind == "reset":
            self.stop()
            self.agent.reset()

    def tell_how_to_allow_clicking(self):
        self.send({"type": "tell", "text": self.strings.t("daemon.needsPointer")})

    def hint_pointer_access(self):
        if not pointer_allowed():
            self.tell_how_to_allow_clicking()

    def _start_listening(self):
        if not find("whisper-server"):
            self.send({"type": "error", "text": self.strings.t("daemon.needsWhisper")})
            return
        if not os.path.exists(self.config["whisper_model"]):
            self.send({"type": "tell", "text": self.strings.t("daemon.downloading")})
            try:
                download_whisper_model(Path(self.config["whisper_model"]))
            except Exception as error:
                self.send({"type": "error", "text": self.strings.t("daemon.downloadFailed", error)})
                return
            self.send({"type": "clear"})
        self.whisper.start()
        threading.Thread(target=self._transcribe_forever, daemon=True).start()
        self.ready_to_listen = True
        if not self.muted:
            self.set_muted(False)

    def run(self):
        self.hub.start()
        self.proxy.start()
        provider = self.config["providers"][self.config["backend"]]
        if provider["loggedIn"]:
            self.agent.warm()
            self.hint_pointer_access()
        else:
            self.send({"type": "error", "text": self.strings.t("daemon.notSetUp", PROVIDER_NAMES[self.config["backend"]])})
        self.mic("off")
        self.work("idle")
        threading.Thread(target=self._start_listening, daemon=True).start()
        try:
            for line in sys.stdin:
                if line.strip():
                    try:
                        self.handle(json.loads(line))
                    except Exception as error:
                        self.send({"type": "error", "text": str(error)})
        finally:
            self.listener.stop()
            self.agent.stop()
            self.hub.close()
            self.proxy.close()
            self.runtime.cleanup()
            self.whisper.close()
            self.memory.remove_unused_scripts()
            for directory in transcript_directories():
                remove_older_transcripts(directory, self.started_at)


def main():
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    Daemon(load_config()).run()


if __name__ == "__main__":
    main()
