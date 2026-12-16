#!/usr/bin/env python3
import json
import os
import subprocess
import sys

LOG = os.environ["FAKE_CODEX_LOG"]
HOME = os.environ["FAKE_CODEX_HOME"]


def write(message):
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


def turn(turn_id, status):
    return {"id": turn_id, "status": status, "error": {"message": "usage limit reached"} if status == "failed" else None, "durationMs": 1200}


turns = 0
for raw in sys.stdin:
    message = json.loads(raw)
    with open(LOG, "a") as log:
        log.write(json.dumps(message) + "\n")
    method = message.get("method")
    if method == "initialize":
        write({"id": message["id"], "result": {"codexHome": HOME}})
    elif method == "thread/start":
        write({"id": message["id"], "result": {"thread": {"id": f"thread-{turns}"}}})
    elif method == "turn/start":
        turns += 1
        turn_id = f"turn-{turns}"
        text = message["params"]["input"][0]["text"]
        write({"method": "turn/started", "params": {"threadId": "thread-0", "turn": turn(turn_id, "inProgress")}})
        write({"id": message["id"], "result": {"turn": turn(turn_id, "inProgress")}})
        if text == "wait":
            continue
        if text == "slow tool":
            tool_server = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", "daemon.mcp_server"])
            with open(os.environ["FAKE_CODEX_LOG"] + ".pid", "w") as pid_file:
                pid_file.write(str(tool_server.pid))
            write({"method": "item/started", "params": {"turnId": turn_id, "item": {"id": "call-1", "type": "mcpToolCall", "tool": "wait_for_change", "arguments": {}}}})
            continue
        write({"method": "item/started", "params": {"turnId": turn_id, "item": {"type": "mcpToolCall", "tool": "click", "arguments": {"x": 1, "y": 2}}}})
        write({"method": "thread/tokenUsage/updated", "params": {"turnId": turn_id, "tokenUsage": {"last": {"totalTokens": 5000}, "total": {"totalTokens": 9000}}}})
        write({"method": "item/completed", "params": {"turnId": turn_id, "item": {"type": "agentMessage", "text": "Done."}}})
        write({"method": "turn/completed", "params": {"threadId": "thread-0", "turn": turn(turn_id, "failed" if text == "fail" else "completed")}})
    elif method == "config/mcpServer/reload":
        write({"id": message["id"], "result": {}})
    elif method == "turn/interrupt":
        turn_id = message["params"]["turnId"]
        write({"method": "item/completed", "params": {"turnId": turn_id, "item": {"type": "agentMessage", "text": "Too late."}}})
        write({"method": "turn/completed", "params": {"threadId": "thread-0", "turn": turn(turn_id, "interrupted")}})
        write({"id": message["id"], "result": {}})
