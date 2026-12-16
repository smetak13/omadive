import unittest

from daemon.codex import codex_command, codex_events


class CodexEventsTest(unittest.TestCase):
    def test_thread_start_reports_the_session(self):
        events = codex_events({"type": "thread.started", "thread_id": "t-1"})

        self.assertEqual(events, [{"type": "session", "id": "t-1"}])

    def test_agent_message_is_said(self):
        line = {"type": "item.completed", "item": {"id": "item_3", "type": "agent_message", "text": "Opening Firefox."}}

        events = codex_events(line)

        self.assertEqual(events, [{"type": "say", "text": "Opening Firefox."}])

    def test_started_mcp_call_becomes_an_action(self):
        line = {"type": "item.started", "item": {"type": "mcp_tool_call", "server": "omadive", "tool": "click", "arguments": {"x": 1, "y": 2}}}

        events = codex_events(line)

        self.assertEqual(events, [{"type": "action", "tool": "click", "input": {"x": 1, "y": 2}}])

    def test_completed_turn_ends_without_a_dollar_cost(self):
        line = {"type": "turn.completed", "usage": {"input_tokens": 100, "cached_input_tokens": 50, "output_tokens": 10}}

        events = codex_events(line)

        self.assertEqual(events, [{"type": "done", "cost_usd": None, "turns": None, "duration_ms": None, "usage": line["usage"]}])

    def test_failed_turn_reports_the_error(self):
        events = codex_events({"type": "turn.failed", "error": {"message": "usage limit reached"}})

        self.assertEqual(events[0], {"type": "error", "text": "usage limit reached"})
        self.assertEqual(events[1]["type"], "done")


class CodexCommandTest(unittest.TestCase):
    def test_desktop_tools_run_without_codex_asking_for_approval(self):
        command = codex_command("codex", "", "/usr/bin/python3", "/repo", "/run/hub.sock", "hello")

        self.assertIn('mcp_servers.omadive.default_tools_approval_mode="approve"', command)

    def test_desktop_tools_get_the_session_variables_they_need(self):
        command = codex_command("codex", "", "/usr/bin/python3", "/repo", "/run/hub.sock", "hello")

        self.assertIn('mcp_servers.omadive.env_vars=["HYPRLAND_INSTANCE_SIGNATURE", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS"]', command)

    def test_the_users_own_codex_config_is_not_loaded(self):
        command = codex_command("codex", "", "/usr/bin/python3", "/repo", "/run/hub.sock", "hello")

        self.assertIn("--ignore-user-config", command)

    def test_first_turn_registers_the_desktop_mcp_server(self):
        command = codex_command("codex", "", "/usr/bin/python3", "/repo", "/run/hub.sock", "hello")

        self.assertIn('mcp_servers.omadive.command="/usr/bin/python3"', command)
        self.assertEqual(command[-1], "hello")
        self.assertNotIn("resume", command)

    def test_later_turns_resume_the_thread(self):
        command = codex_command("codex", "gpt-6", "/usr/bin/python3", "/repo", "/run/hub.sock", "next", thread_id="t-1")

        self.assertEqual(command[-3:], ["resume", "t-1", "next"])
        self.assertEqual(command[command.index("--model") + 1], "gpt-6")

    def test_screen_image_is_attached(self):
        command = codex_command("codex", "", "/usr/bin/python3", "/repo", "/run/hub.sock", "next", image_path="/run/screen.jpg")

        self.assertEqual(command[command.index("--image") + 1], "/run/screen.jpg")

    def test_the_screen_image_does_not_swallow_the_prompt(self):
        command = codex_command("codex", "", "/usr/bin/python3", "/repo", "/run/hub.sock", "next", thread_id="t-1", image_path="/run/screen.jpg")

        after_image = command[command.index("--image") + 2]
        self.assertTrue(after_image.startswith("--"), after_image)
        self.assertEqual(command[-3:], ["resume", "t-1", "next"])

    def test_desktop_tools_may_wait_for_the_user(self):
        command = codex_command("codex", "", "/usr/bin/python3", "/repo", "/run/hub.sock", "hello")

        self.assertIn("mcp_servers.omadive.tool_timeout_sec=600", command)
        self.assertIn('mcp_servers.omadive.env={PYTHONPATH="/repo", OMADIVE_HUB="/run/hub.sock"}', command)


    def test_reasoning_effort_is_passed_on(self):
        command = codex_command("codex", "", "python3", "/repo", "/hub", "hi", effort="medium")

        self.assertIn('model_reasoning_effort="medium"', command)


if __name__ == "__main__":
    unittest.main()
