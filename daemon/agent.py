import base64
import json
import os
import subprocess
import threading

MCP_PREFIX = "mcp__omadive__"
CLAUDE_ENV = {
    "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
    "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
    "MCP_TOOL_TIMEOUT": "600000",
}

CONTEXT_KEYS = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens")


def claude_events(line):
    kind = line.get("type")
    if kind == "system" and line.get("subtype") == "init":
        return [{"type": "session", "id": line["session_id"]}]
    if kind == "assistant":
        usage = line.get("message", {}).get("usage")
        events = [{"type": "context", "tokens": sum(usage.get(key) or 0 for key in CONTEXT_KEYS)}] if usage else []
        for block in line.get("message", {}).get("content", []):
            if block.get("type") == "text" and block.get("text", "").strip():
                events.append({"type": "say", "text": block["text"].strip()})
            elif block.get("type") == "tool_use":
                events.append({"type": "action", "tool": block["name"].removeprefix(MCP_PREFIX), "input": block.get("input", {})})
        return events
    if kind == "result":
        events = []
        if line.get("is_error"):
            events.append({"type": "error", "text": str(line.get("result") or line.get("subtype"))})
        events.append({
            "type": "done",
            "cost_usd": line.get("total_cost_usd"),
            "turns": line.get("num_turns"),
            "duration_ms": line.get("duration_ms"),
        })
        return events
    return []


def claude_command(executable, model, effort, mcp_config_path, system_prompt, session_id=None):
    command = [
        executable, "-p",
        "--input-format", "stream-json",
        "--output-format", "stream-json",
        "--verbose",
        "--model", model,
        "--effort", effort,
        "--system-prompt", system_prompt,
        "--mcp-config", mcp_config_path,
        "--strict-mcp-config",
        "--tools", "",
        "--allowedTools", "mcp__omadive",
        "--setting-sources", "project",
        "--disable-slash-commands",
    ]
    if session_id:
        command += ["--resume", session_id]
    return command


def user_message_line(text, image=None):
    content = [{"type": "text", "text": text}]
    if image is not None:
        source = {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(image).decode("ascii")}
        content.insert(0, {"type": "image", "source": source})
    message = {"type": "user", "message": {"role": "user", "content": content}}
    return json.dumps(message, ensure_ascii=False) + "\n"


class ClaudeAgent:
    def __init__(self, executable, model, effort, mcp_config_path, system_prompt, workdir, emit):
        self.executable = executable
        self.model = model
        self.effort = effort
        self.mcp_config_path = mcp_config_path
        self.system_prompt = system_prompt
        self.workdir = workdir
        self.emit = emit
        self.session_id = None
        self.process = None
        self.lock = threading.Lock()

    def warm(self):
        with self.lock:
            if self.process is None or self.process.poll() is not None:
                self._start()

    def send(self, text, image=None):
        self.warm()
        with self.lock:
            self.process.stdin.write(user_message_line(text, image))
            self.process.stdin.flush()

    def _start(self):
        command = claude_command(self.executable, self.model, self.effort, self.mcp_config_path, self.system_prompt, self.session_id)
        self.process = subprocess.Popen(
            command,
            cwd=self.workdir,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            env={**os.environ, **CLAUDE_ENV},
        )
        threading.Thread(target=self._read, args=(self.process,), daemon=True).start()

    def _read(self, process):
        for raw in process.stdout:
            try:
                line = json.loads(raw)
            except json.JSONDecodeError:
                continue
            for event in claude_events(line):
                if event["type"] == "session":
                    self.session_id = event["id"]
                elif process is self.process:
                    self.emit(event)
        code = process.wait()
        if code not in (0, -9, -15) and process is self.process:
            self.emit({"type": "error", "text": process.stderr.read()[-500:].strip() or f"claude exited with {code}"})
            self.emit({"type": "done", "cost_usd": None, "turns": None, "duration_ms": None})

    def stop(self):
        with self.lock:
            process, self.process = self.process, None
        if process and process.poll() is None:
            process.kill()

    def set_effort(self, effort):
        if effort != self.effort:
            self.effort = effort
            self.stop()

    def reset(self, system_prompt):
        self.stop()
        self.system_prompt = system_prompt
        self.session_id = None
