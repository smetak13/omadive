import json
import unittest

from daemon.agent import ClaudeAgent, claude_command, claude_events, user_message_line


class ClaudeEventsTest(unittest.TestCase):
    def test_init_reports_the_session(self):
        events = claude_events({"type": "system", "subtype": "init", "session_id": "abc"})

        self.assertEqual(events, [{"type": "session", "id": "abc"}])

    def test_assistant_text_is_said(self):
        line = {"type": "assistant", "message": {"content": [{"type": "text", "text": "Otevírám Firefox."}]}}

        events = claude_events(line)

        self.assertEqual(events, [{"type": "say", "text": "Otevírám Firefox."}])

    def test_desktop_tool_use_becomes_an_action_without_the_mcp_prefix(self):
        line = {"type": "assistant", "message": {"content": [
            {"type": "thinking", "thinking": ""},
            {"type": "tool_use", "name": "mcp__omadive__launch_app", "input": {"command": "firefox"}},
        ]}}

        events = claude_events(line)

        self.assertEqual(events, [{"type": "action", "tool": "launch_app", "input": {"command": "firefox"}}])

    def test_result_ends_the_turn_with_cost_and_usage(self):
        line = {"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 0.0123, "num_turns": 4, "duration_ms": 9000}

        events = claude_events(line)

        self.assertEqual(events, [{"type": "done", "cost_usd": 0.0123, "turns": 4, "duration_ms": 9000}])

    def test_failed_result_reports_an_error_before_ending(self):
        line = {"type": "result", "subtype": "error_during_execution", "is_error": True, "result": "boom"}

        events = claude_events(line)

        self.assertEqual(events[0], {"type": "error", "text": "boom"})
        self.assertEqual(events[1]["type"], "done")

    def test_assistant_usage_reports_the_context_size(self):
        usage = {"input_tokens": 2, "cache_read_input_tokens": 30000, "cache_creation_input_tokens": 1500, "output_tokens": 100}
        line = {"type": "assistant", "message": {"content": [], "usage": usage}}

        events = claude_events(line)

        self.assertEqual(events, [{"type": "context", "tokens": 31602}])

    def test_tool_results_and_unknown_lines_are_ignored(self):
        self.assertEqual(claude_events({"type": "user", "message": {"content": []}}), [])
        self.assertEqual(claude_events({"type": "rate_limit_event"}), [])


class ClaudeCommandTest(unittest.TestCase):
    def test_resumes_a_known_session(self):
        command = claude_command("claude", "sonnet", "low", "/tmp/mcp.json", "prompt", session_id="abc")

        self.assertEqual(command[command.index("--resume") + 1], "abc")

    def test_only_desktop_tools_are_available(self):
        command = claude_command("claude", "sonnet", "low", "/tmp/mcp.json", "prompt")

        self.assertEqual(command[command.index("--tools") + 1], "")
        self.assertEqual(command[command.index("--allowedTools") + 1], "mcp__omadive")
        self.assertIn("--strict-mcp-config", command)
        self.assertNotIn("--resume", command)


class UserMessageLineTest(unittest.TestCase):
    def test_wraps_text_as_a_stream_json_user_message(self):
        line = user_message_line("Otevři Spotify")

        self.assertEqual(line, '{"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": "Otevři Spotify"}]}}\n')

    def test_attaches_the_current_screen_before_the_text(self):
        message = json.loads(user_message_line("Open Spotify", image=b"jpeg"))

        image, text = message["message"]["content"]
        self.assertEqual(image["type"], "image")
        self.assertEqual(image["source"], {"type": "base64", "media_type": "image/jpeg", "data": "anBlZw=="})
        self.assertEqual(text, {"type": "text", "text": "Open Spotify"})


if __name__ == "__main__":
    unittest.main()


class StoppedProcess:
    def __init__(self, lines):
        self.stdout = lines

    def wait(self):
        return -9


class ClaudeAgentTest(unittest.TestCase):
    def test_events_from_a_stopped_process_are_ignored(self):
        events = []
        agent = ClaudeAgent("claude", "", "medium", "mcp.json", "", "/tmp", events.append)
        result = json.dumps({"type": "result", "num_turns": 2, "duration_ms": 10, "total_cost_usd": 0.1})

        agent._read(StoppedProcess([result + "\n"]))

        self.assertEqual(events, [])
