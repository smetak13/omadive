import json
import os
import subprocess
import threading

SESSION_VARIABLES = ("HYPRLAND_INSTANCE_SIGNATURE", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")


def done(usage=None):
    event = {"type": "done", "cost_usd": None, "turns": None, "duration_ms": None}
    if usage is not None:
        event["usage"] = usage
    return event


def codex_events(line):
    kind = line.get("type")
    item = line.get("item", {})
    if kind == "thread.started":
        return [{"type": "session", "id": line["thread_id"]}]
    if kind == "item.completed" and item.get("type") == "agent_message" and item.get("text", "").strip():
        return [{"type": "say", "text": item["text"].strip()}]
    if kind == "item.started" and item.get("type") == "mcp_tool_call":
        return [{"type": "action", "tool": item.get("tool", ""), "input": item.get("arguments") or {}}]
    if kind == "turn.completed":
        return [done(line.get("usage"))]
    if kind == "turn.failed":
        return [{"type": "error", "text": line.get("error", {}).get("message", "turn failed")}, done()]
    if kind == "error":
        return [{"type": "error", "text": line.get("message", "error")}]
    return []


def codex_command(executable, model, python, repo, hub_path, prompt, thread_id=None, image_path=None, effort=None):
    command = [executable, "exec"]
    if image_path:
        command += ["--image", image_path]
    command += [
        "--json",
        "--skip-git-repo-check",
        "--ignore-user-config",
        "--sandbox", "read-only",
        "-c", 'approval_policy="never"',
        "-c", f'mcp_servers.omadive.command="{python}"',
        "-c", 'mcp_servers.omadive.args=["-m", "daemon.mcp_server"]',
        "-c", f'mcp_servers.omadive.env={{PYTHONPATH="{repo}", OMADIVE_HUB="{hub_path}"}}',
        "-c", "mcp_servers.omadive.tool_timeout_sec=600",
        "-c", 'mcp_servers.omadive.default_tools_approval_mode="approve"',
        "-c", f"mcp_servers.omadive.env_vars={json.dumps(list(SESSION_VARIABLES))}",
    ]
    if model:
        command += ["--model", model]
    if effort:
        command += ["-c", f'model_reasoning_effort="{effort}"']
    if thread_id:
        command += ["resume", thread_id]
    return command + [prompt]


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
        self.thread_id = None
        self.process = None

    def warm(self):
        pass

    def send(self, text, image=None):
        self.stop()
        prompt = text if self.thread_id else f"{self.system_prompt}\n\nUser request: {text}"
        image_path = None
        if image is not None:
            image_path = os.path.join(self.workdir, "screen.jpg")
            with open(image_path, "wb") as screen:
                screen.write(image)
        command = codex_command(self.executable, self.model, self.python, self.repo, self.hub_path, prompt, self.thread_id, image_path, self.effort)
        self.process = subprocess.Popen(
            command, cwd=self.workdir, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
        threading.Thread(target=self._read, args=(self.process,), daemon=True).start()

    def _read(self, process):
        finished = False
        for raw in process.stdout:
            try:
                line = json.loads(raw)
            except json.JSONDecodeError:
                continue
            for event in codex_events(line):
                if event["type"] == "session":
                    self.thread_id = event["id"]
                    continue
                finished = finished or event["type"] == "done"
                if process is self.process:
                    self.emit(event)
        code = process.wait()
        if not finished and process is self.process:
            if code != 0:
                self.emit({"type": "error", "text": process.stderr.read()[-500:].strip() or f"codex exited with {code}"})
            self.emit(done())

    def set_effort(self, effort):
        self.effort = effort

    def stop(self):
        process, self.process = self.process, None
        if process and process.poll() is None:
            process.kill()

    def reset(self, system_prompt):
        self.stop()
        self.system_prompt = system_prompt
        self.thread_id = None
