import json
import os
import queue
import signal
import subprocess
import threading
import tomllib
from pathlib import Path

SESSION_VARIABLES = ("HYPRLAND_INSTANCE_SIGNATURE", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")
DISABLED_FEATURES = (
    "apps", "hooks", "plugins", "browser_use", "in_app_browser", "computer_use",
    "image_generation", "shell_tool", "unified_exec", "goals", "multi_agent",
)
REQUEST_TIMEOUT_SECONDS = 60
INTERRUPT_TIMEOUT_SECONDS = 5
NOT_SUPPORTED = -32601
TOOL_SERVER_MODULE = "daemon.mcp_server"


def done(duration_ms=None):
    return {"type": "done", "cost_usd": None, "turns": None, "duration_ms": duration_ms}


def user_mcp_servers(codex_home):
    try:
        with open(Path(codex_home) / "config.toml", "rb") as config:
            return list(tomllib.load(config).get("mcp_servers", {}))
    except (OSError, tomllib.TOMLDecodeError):
        return []


def thread_config(python, repo, hub_path, user_servers):
    omadive = {
        "command": python,
        "args": ["-m", "daemon.mcp_server"],
        "env": {"PYTHONPATH": repo, "OMADIVE_HUB": hub_path},
        "env_vars": list(SESSION_VARIABLES),
        "tool_timeout_sec": 600,
        "default_tools_approval_mode": "approve",
    }
    return {
        "mcp_servers": {**{name: {"enabled": False} for name in user_servers}, "omadive": omadive},
        "features": {feature: False for feature in DISABLED_FEATURES},
    }


def codex_events(message):
    method = message.get("method")
    params = message.get("params", {})
    item = params.get("item", {})
    if method == "item/started" and item.get("type") == "mcpToolCall":
        return [{"type": "action", "tool": item.get("tool", ""), "input": item.get("arguments") or {}}]
    if method == "item/completed" and item.get("type") == "agentMessage" and item.get("text", "").strip():
        return [{"type": "say", "text": item["text"].strip()}]
    if method == "thread/tokenUsage/updated":
        return [{"type": "context", "tokens": params["tokenUsage"]["last"]["totalTokens"]}]
    if method == "turn/completed":
        turn = params["turn"]
        if turn["status"] == "interrupted":
            return []
        failed = [{"type": "error", "text": (turn.get("error") or {}).get("message", "turn failed")}] if turn["status"] == "failed" else []
        return failed + [done(turn.get("durationMs"))]
    return []


def tool_server_processes(parent_pid):
    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            parent = int((entry / "stat").read_text().rsplit(")", 1)[1].split()[1])
            command = (entry / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        if parent == parent_pid and TOOL_SERVER_MODULE.encode() in command:
            found.append(int(entry.name))
    return found


def message_turn(message):
    params = message.get("params", {})
    return params.get("turnId") or params.get("turn", {}).get("id")


class CodexAgent:
    def __init__(self, executable, model, effort, python, repo, hub_path, system_prompt, workdir, emit):
        self.executable = executable
        self.model = model
        self.effort = effort
        self.python = python
        self.repo = repo
        self.hub_path = hub_path
        self.system_prompt = system_prompt
        self.workdir = workdir
        self.emit = emit
        self.process = None
        self.codex_home = None
        self.thread_id = None
        self.turn_id = None
        self.stopped_turns = set()
        self.running_tools = set()
        self.responses = {}
        self.next_id = 0
        self.changed = threading.Condition()
        self.start_lock = threading.Lock()
        self.outbox = queue.Queue()
        threading.Thread(target=self._deliver, daemon=True).start()

    def warm(self):
        try:
            self._ensure_thread()
        except (OSError, RuntimeError) as error:
            self.outbox.put({"type": "error", "text": f"Codex did not start: {error}"})

    def send(self, text, image=None):
        inputs = [{"type": "text", "text": text}]
        if image is not None:
            image_path = os.path.join(self.workdir, "screen.jpg")
            with open(image_path, "wb") as screen:
                screen.write(image)
            inputs.append({"type": "localImage", "path": image_path})
        try:
            self._ensure_thread()
            self._request("turn/start", {"threadId": self.thread_id, "input": inputs, "effort": self.effort})
        except (OSError, RuntimeError) as error:
            self.outbox.put({"type": "error", "text": str(error)})
            self.outbox.put(done())

    def set_effort(self, effort):
        self.effort = effort

    def stop(self):
        with self.changed:
            turn_id = self.turn_id
            if turn_id is None or not self._running():
                return
            self.stopped_turns.add(turn_id)
            tool_was_running = bool(self.running_tools)
            self.running_tools.clear()
        try:
            self._request("turn/interrupt", {"threadId": self.thread_id, "turnId": turn_id})
            with self.changed:
                self.changed.wait_for(lambda: self.turn_id != turn_id, INTERRUPT_TIMEOUT_SECONDS)
            if tool_was_running:
                self._restart_tool_server()
        except RuntimeError:
            return

    def _restart_tool_server(self):
        for pid in tool_server_processes(self.process.pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        self._request("config/mcpServer/reload", None)

    def reset(self, system_prompt):
        self.stop()
        self.system_prompt = system_prompt
        self.thread_id = None

    def close(self):
        process, self.process = self.process, None
        if process and process.poll() is None:
            process.kill()
            process.wait()

    def _running(self):
        return self.process is not None and self.process.poll() is None

    def _ensure_thread(self):
        with self.start_lock:
            if not self._running():
                self._start_process()
            if self.thread_id is None:
                params = {
                    "cwd": self.workdir,
                    "approvalPolicy": "never",
                    "sandbox": "read-only",
                    "config": thread_config(self.python, self.repo, self.hub_path, user_mcp_servers(self.codex_home)),
                    "developerInstructions": self.system_prompt,
                    "ephemeral": True,
                }
                if self.model:
                    params["model"] = self.model
                self.thread_id = self._request("thread/start", params)["thread"]["id"]

    def _start_process(self):
        self.thread_id = None
        self.turn_id = None
        self.process = subprocess.Popen(
            [self.executable, "app-server"], cwd=self.workdir, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, bufsize=1,
        )
        threading.Thread(target=self._read, args=(self.process,), daemon=True).start()
        self.codex_home = self._request("initialize", {"clientInfo": {"name": "omadive", "version": "1"}})["codexHome"]
        self._write({"method": "initialized", "params": {}})

    def _write(self, message):
        with self.changed:
            self.process.stdin.write(json.dumps(message) + "\n")
            self.process.stdin.flush()

    def _request(self, method, params):
        with self.changed:
            self.next_id += 1
            request_id = self.next_id
        self._write({"id": request_id, "method": method, "params": params})
        with self.changed:
            answered = self.changed.wait_for(lambda: request_id in self.responses or not self._running(), REQUEST_TIMEOUT_SECONDS)
            response = self.responses.pop(request_id, None)
        if not answered or response is None:
            raise RuntimeError(f"Codex did not answer {method}")
        if "error" in response:
            raise RuntimeError(response["error"].get("message", f"{method} failed"))
        return response["result"]

    def _read(self, process):
        for raw in process.stdout:
            try:
                message = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if "id" in message and "method" in message:
                self._write({"id": message["id"], "error": {"code": NOT_SUPPORTED, "message": "Omadive does not handle this request"}})
            elif "id" in message:
                with self.changed:
                    self.responses[message["id"]] = message
                    self.changed.notify_all()
            else:
                self._on_notification(message)
        with self.changed:
            active = self.turn_id is not None and self.turn_id not in self.stopped_turns and process is self.process
            self.turn_id = None
            self.changed.notify_all()
        if active:
            self.outbox.put({"type": "error", "text": "Codex stopped unexpectedly"})
            self.outbox.put(done())

    def _on_notification(self, message):
        method = message.get("method")
        item = message.get("params", {}).get("item", {})
        with self.changed:
            if item.get("type") == "mcpToolCall" and method == "item/started":
                self.running_tools.add(item.get("id"))
            elif item.get("type") == "mcpToolCall" and method == "item/completed":
                self.running_tools.discard(item.get("id"))
            if method == "turn/started":
                self.turn_id = message["params"]["turn"]["id"]
            elif method == "turn/completed" and self.turn_id == message["params"]["turn"]["id"]:
                self.turn_id = None
            self.changed.notify_all()
            stopped = message_turn(message) in self.stopped_turns
        if not stopped:
            for event in codex_events(message):
                self.outbox.put(event)

    def _deliver(self):
        while True:
            self.emit(self.outbox.get())
