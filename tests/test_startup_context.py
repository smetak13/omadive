import json
import unittest
from pathlib import Path

from daemon.mcp_server import TOOLS
from daemon.memory import MAX_NOTE_CHARS, MAX_NOTES

STARTUP_TOKEN_LIMIT = 12000
CHARS_PER_TOKEN = 3


class StartupContextTest(unittest.TestCase):
    def test_instructions_tools_and_a_full_memory_stay_within_the_startup_limit(self):
        instructions = (Path(__file__).resolve().parent.parent / "daemon" / "system_prompt.md").read_text()
        full_memory = MAX_NOTES * MAX_NOTE_CHARS

        characters = len(instructions) + len(json.dumps(TOOLS)) + full_memory

        self.assertLessEqual(characters / CHARS_PER_TOKEN, STARTUP_TOKEN_LIMIT)
