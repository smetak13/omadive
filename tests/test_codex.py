import json
import os
import queue
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from daemon.codex import CodexAgent, thread_config, user_mcp_servers

FAKE_CODEX = str(Path(__file__).with_name("fake_codex.py"))
EVENT_TIMEOUT_SECONDS = 5


def ends_soon(pid):
    deadline = time.monotonic() + EVENT_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        try:
            if Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] == "Z":
                return True
        except FileNotFoundError:
            return True
        time.sleep(0.05)
    return False


class ThreadConfigTest(unittest.TestCase):
    def test_only_the_desktop_server_runs_and_codex_does_not_ask_for_approval(self):
        config = thread_config("/usr/bin/python3", "/repo", "/run/hub.sock", ["cua-driver"])

        omadive = config["mcp_servers"]["omadive"]
        self.assertEqual(omadive["command"], "/usr/bin/python3")
        self.assertEqual(omadive["env"], {"PYTHONPATH": "/repo", "OMADIVE_HUB": "/run/hub.sock"})
        self.assertEqual(omadive["default_tools_approval_mode"], "approve")
        self.assertEqual(config["mcp_servers"]["cua-driver"], {"enabled": False})

    def test_desktop_tools_get_the_session_variables_they_need(self):
        config = thread_config("/usr/bin/python3", "/repo", "/run/hub.sock", [])

        self.assertEqual(config["mcp_servers"]["omadive"]["env_vars"], ["HYPRLAND_INSTANCE_SIGNATURE", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS"])

    def test_codex_acts_only_through_omadive(self):
        features = thread_config("/usr/bin/python3", "/repo", "/run/hub.sock", [])["features"]

        for feature in ["apps", "hooks", "plugins", "computer_use", "browser_use", "shell_tool"]:
            self.assertIs(features[feature], False, feature)


class UserMcpServersTest(unittest.TestCase):
    def test_reads_the_server_names_from_the_codex_config(self):
        with tempfile.TemporaryDirectory() as home:
            (Path(home) / "config.toml").write_text('[mcp_servers.cua-driver]\ncommand = "cua"\n\n[tui]\nanimations = false\n')

            names = user_mcp_servers(home)

        self.assertEqual(names, ["cua-driver"])

    def test_no_config_means_no_servers(self):
        with tempfile.TemporaryDirectory() as home:
            self.assertEqual(user_mcp_servers(home), [])


class CodexAgentTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.log = Path(self.temp.name) / "requests.jsonl"
        self.events = queue.Queue()
        environment = {"FAKE_CODEX_LOG": str(self.log), "FAKE_CODEX_HOME": self.temp.name}
        self.environment = mock.patch.dict(os.environ, environment)
        self.environment.start()
        self.agent = CodexAgent(
            executable=FAKE_CODEX, model="gpt-6-luna", effort="low", python="/usr/bin/python3", repo="/repo",
            hub_path="/run/hub.sock", system_prompt="You operate the desktop.", workdir=self.temp.name, emit=self.events.put,
        )

    def tearDown(self):
        self.agent.close()
        self.environment.stop()
        self.temp.cleanup()

    def requests(self, method):
        return [json.loads(line)["params"] for line in self.log.read_text().splitlines() if json.loads(line).get("method") == method]

    def next_events(self, count):
        return [self.events.get(timeout=EVENT_TIMEOUT_SECONDS) for _ in range(count)]

    def test_a_request_becomes_a_turn_with_the_screen_attached(self):
        self.agent.send("open firefox", b"jpeg")

        events = self.next_events(4)

        turn = self.requests("turn/start")[0]
        self.assertEqual(turn["input"][0], {"type": "text", "text": "open firefox"})
        self.assertEqual(turn["input"][1]["type"], "localImage")
        self.assertEqual(Path(turn["input"][1]["path"]).read_bytes(), b"jpeg")
        self.assertEqual(turn["effort"], "low")
        self.assertEqual(events, [
            {"type": "action", "tool": "click", "input": {"x": 1, "y": 2}},
            {"type": "context", "tokens": 5000},
            {"type": "say", "text": "Done."},
            {"type": "done", "cost_usd": None, "turns": None, "duration_ms": 1200},
        ])

    def test_the_thread_carries_the_model_instructions_and_a_read_only_sandbox(self):
        self.agent.send("hi")
        self.next_events(4)

        thread = self.requests("thread/start")[0]

        self.assertEqual(thread["model"], "gpt-6-luna")
        self.assertEqual(thread["developerInstructions"], "You operate the desktop.")
        self.assertEqual((thread["approvalPolicy"], thread["sandbox"]), ("never", "read-only"))

    def test_later_requests_reuse_the_running_thread(self):
        self.agent.send("one")
        self.next_events(4)

        self.agent.send("two")
        self.next_events(4)

        self.assertEqual(len(self.requests("thread/start")), 1)
        self.assertEqual(len(self.requests("initialize")), 1)

    def test_stopping_interrupts_the_turn_and_reports_nothing_from_it(self):
        self.agent.send("wait")

        self.agent.stop()
        self.agent.send("next")
        events = self.next_events(4)

        self.assertEqual(len(self.requests("turn/interrupt")), 1)
        self.assertEqual(events[2], {"type": "say", "text": "Done."})

    def test_stopping_during_a_tool_call_frees_the_tool_server(self):
        self.agent.send("slow tool")
        self.events.get(timeout=EVENT_TIMEOUT_SECONDS)
        tool_server = int(Path(str(self.log) + ".pid").read_text())

        self.agent.stop()

        self.assertTrue(ends_soon(tool_server))
        self.assertEqual(len(self.requests("config/mcpServer/reload")), 1)

    def test_stopping_between_tool_calls_keeps_the_tool_server(self):
        self.agent.send("wait")

        self.agent.stop()

        self.assertEqual(self.requests("config/mcpServer/reload"), [])

    def test_a_failed_turn_reports_the_error_and_ends(self):
        self.agent.send("fail")

        events = self.next_events(5)

        self.assertEqual(events[3:], [{"type": "error", "text": "usage limit reached"}, {"type": "done", "cost_usd": None, "turns": None, "duration_ms": 1200}])

    def test_a_follow_up_can_be_sent_from_the_end_of_a_turn(self):
        def follow_up(event):
            self.events.put(event)
            if event["type"] == "done" and len(self.requests("turn/start")) == 1:
                self.agent.send("job finished")
        self.agent.emit = follow_up

        self.agent.send("start a job")
        events = self.next_events(8)

        self.assertEqual([event["type"] for event in events].count("done"), 2)

    def test_a_higher_effort_applies_to_the_next_turn(self):
        self.agent.set_effort("medium")

        self.agent.send("think")
        self.next_events(4)

        self.assertEqual(self.requests("turn/start")[0]["effort"], "medium")

    def test_reset_starts_a_new_thread_with_the_new_instructions(self):
        self.agent.send("one")
        self.next_events(4)

        self.agent.reset("New notes.")
        self.agent.send("two")
        self.next_events(4)

        threads = self.requests("thread/start")
        self.assertEqual([thread["developerInstructions"] for thread in threads], ["You operate the desktop.", "New notes."])


if __name__ == "__main__":
    unittest.main()
