import json
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

from daemon.agent import ClaudeAgent
from daemon.codex import CodexAgent
from daemon.desktop import Desktop
from daemon.hub import HubServer
from daemon.listener import Listener
from daemon.memory import Memory
from daemon.safety import reply_intent
from daemon.speech import Whisper
from daemon.vad import RATE

REPO = Path(__file__).resolve().parent.parent
MEMORY_PATH = REPO / "memory" / "workflow.md"
HOME = Path.home()
CONFIG_PATH = HOME / ".config" / "omadive" / "config.json"
STATE_DIR = HOME / ".local" / "state" / "omadive"
RUNTIME_DIR = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "omadive"
EXTRA_PATH = [HOME / ".local" / "bin", HOME / ".local" / "state" / "omarchy" / "agent-accounts" / "bin"]
WHISPER_MODEL_CANDIDATES = [
    HOME / ".local" / "share" / "omadive" / "ggml-small-q5_1.bin",
    HOME / ".local" / "share" / "omadive" / "ggml-large-v3-turbo-q5_0.bin",
    HOME / ".config" / "Interview Trainer" / "whisper" / "ggml-large-v3-turbo-q5_0.bin",
    HOME / ".config" / "Interview Grill" / "whisper" / "models" / "ggml-large-v3-turbo-q5_0.bin",
]
DEFAULTS = {
    "backend": "claude",
    "model": "",
    "effort": "low",
    "language": "en",
    "whisper_model": "",
}
REPLY_TIMEOUT_SECONDS = 300
ATTENTION_SOUND = "/usr/share/sounds/freedesktop/stereo/window-question.oga"
HALLUCINATIONS = {"thank you", "thanks", "thanks for watching", "thank you for watching", "thank you very much", "you", "bye", "děkuji", "děkuji za pozornost"}
CLOSE_VERB = re.compile(r"\b(?:close|quit|exit|off|shut down|hide|goodbye|bye)\b")
CLOSE_TARGET = re.compile(r"\b(?:yourself|omadive)\b")
MAX_CLOSE_COMMAND_WORDS = 6
STOP_PHRASES = {"stop", "stop it", "stop stop", "cancel", "cancel it", "wait", "hold on", "zastav", "stůj", "stop omadive"}


def play_attention_sound():
    if os.path.exists(ATTENTION_SOUND):
        subprocess.Popen(["pw-play", ATTENTION_SOUND], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def load_config():
    config = dict(DEFAULTS)
    if CONFIG_PATH.exists():
        config.update(json.loads(CONFIG_PATH.read_text()))
    if not config["whisper_model"]:
        config["whisper_model"] = next((str(path) for path in WHISPER_MODEL_CANDIDATES if path.exists()), "")
    config["whisper_model"] = os.path.expanduser(config["whisper_model"])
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


class Daemon:
    def __init__(self, config):
        self.config = config
        self.output_lock = threading.Lock()
        self.lock = threading.Lock()
        self.ask_lock = threading.Lock()
        self.busy = False
        self.inbox = []
        self.waiter = None
        self.last_said = ""
        RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        self.hub = HubServer(str(RUNTIME_DIR / f"hub-{os.getpid()}.sock"), self.respond)
        self.desktop = Desktop(pointer=None)
        self.whisper = Whisper(config["whisper_model"], config["language"]) if config["whisper_model"] else None
        self.speech = queue.Queue()
        self.listener = Listener(self.on_listener_event)
        self.agent = self._make_agent()

    def _make_agent(self):
        system_prompt = "\n\n".join(part for part in [(REPO / "daemon" / "system_prompt.md").read_text(), Memory(MEMORY_PATH).as_prompt()] if part)
        if self.config["backend"] == "codex":
            return CodexAgent(
                executable=self._find("codex"),
                model=self.config["model"],
                python=sys.executable,
                repo=str(REPO),
                hub_path=self.hub.path,
                system_prompt=system_prompt,
                workdir=str(STATE_DIR),
                emit=self.on_agent_event,
            )
        return ClaudeAgent(
            executable=self._find("claude"),
            model=self.config["model"] or "sonnet",
            effort=self.config["effort"],
            mcp_config_path=self._write_mcp_config(),
            system_prompt=system_prompt,
            workdir=str(STATE_DIR),
            emit=self.on_agent_event,
        )

    def _find(self, name):
        path = os.pathsep.join([os.environ.get("PATH", "")] + [str(extra) for extra in EXTRA_PATH])
        found = shutil.which(name, path=path)
        if not found:
            raise RuntimeError(f"{name} not found on PATH")
        return found

    def _write_mcp_config(self):
        path = RUNTIME_DIR / f"mcp-{os.getpid()}.json"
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
        if event[0] == "start":
            self.mic("hearing")
        elif event[0] == "discard":
            self.mic("idle")
        elif event[0] == "utterance":
            self.mic("transcribing")
            self.speech.put(event[1])

    def _transcribe_forever(self):
        while True:
            audio = self.speech.get()
            path = RUNTIME_DIR / f"speech-{os.getpid()}.wav"
            with wave.open(str(path), "wb") as recording:
                recording.setnchannels(1)
                recording.setsampwidth(2)
                recording.setframerate(RATE)
                recording.writeframes(audio)
            try:
                transcript = clean_transcript(self.whisper.transcribe(str(path)))
            except Exception as error:
                self.send({"type": "error", "text": f"Transcription failed: {error}"})
                transcript = ""
            if self.listener.running:
                self.mic("idle")
            if is_speech(transcript) and not is_noise(transcript):
                self.on_utterance(transcript)

    def on_utterance(self, text):
        self.send({"type": "heard", "text": text})
        with self.lock:
            if self.waiter is not None:
                self.waiter.put(text)
                return
            if is_close_command(text):
                self._quit_locked()
                return
            if self.busy and is_stop_command(text):
                self._stop_locked()
                return
            if self.busy:
                self.inbox.append(text)
                return
            self.busy = True
        self._start_turn(text)

    def _start_turn(self, text):
        self.work("working")
        self.last_said = ""
        try:
            _, image = self.desktop.screenshot()
        except Exception:
            image = None
        note = "\n\n(The current screen is attached.)" if image else ""
        self.agent.send(text + note, image)

    def on_agent_event(self, event):
        if event["type"] == "say":
            self.last_said = event["text"]
        elif event["type"] in ("action", "error"):
            self.send(event)
        elif event["type"] == "done":
            self._log_usage(event)
            if self.last_said.rstrip().endswith("?"):
                self.send({"type": "tell", "text": self.last_said})
            with self.lock:
                follow_up = " / ".join(self.inbox)
                self.inbox = []
                self.busy = bool(follow_up)
            if follow_up:
                self._start_turn(follow_up)
            else:
                self.work("idle")

    def _log_usage(self, event):
        with open(STATE_DIR / "usage.jsonl", "a") as log:
            entry = {"time": time.time(), "backend": self.config["backend"], "model": self.config["model"], **event}
            log.write(json.dumps(entry) + "\n")

    def respond(self, request):
        op = request.get("op")
        if op == "inbox":
            with self.lock:
                messages, self.inbox = self.inbox, []
            return {"messages": messages}
        if op == "tell":
            self.send({"type": "tell", "text": request.get("message", "")})
            return {}
        if op == "quit":
            with self.lock:
                self._quit_locked()
            return {}
        if op == "ask":
            return {"reply": self._wait_for_reply("ask", request.get("question", ""))}
        if op == "confirm":
            reply = self._wait_for_reply("confirm", request.get("action", ""))
            return {"approved": reply_intent(reply) == "yes", "reply": reply}
        return {"error": f"unknown op {op}"}

    def _wait_for_reply(self, kind, text):
        with self.ask_lock:
            waiter = queue.Queue()
            with self.lock:
                self.waiter = waiter
            self.work("waiting")
            self.send({"type": kind, "text": text})
            play_attention_sound()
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

    def run(self):
        self.hub.start()
        self.agent.warm()
        if self.whisper:
            self.whisper.start()
            threading.Thread(target=self._transcribe_forever, daemon=True).start()
            self.set_muted(False)
        else:
            self.mic("off")
            self.send({"type": "error", "text": "No Whisper model found. Set whisper_model in ~/.config/omadive/config.json."})
        self.work("idle")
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
            (RUNTIME_DIR / f"mcp-{os.getpid()}.json").unlink(missing_ok=True)
            if self.whisper:
                self.whisper.close()


def main():
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    Daemon(load_config()).run()


if __name__ == "__main__":
    main()
