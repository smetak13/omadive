import json
import tempfile
import unittest
from pathlib import Path

from daemon.setup import OCR_CODES, LANGUAGES, choose_backend, claude_logged_in, codex_logged_in, save_setting


class LoginStatusTest(unittest.TestCase):
    def test_claude_reads_logged_in_from_auth_status(self):
        self.assertTrue(claude_logged_in(0, json.dumps({"loggedIn": True, "authMethod": "claude.ai"})))
        self.assertFalse(claude_logged_in(0, json.dumps({"loggedIn": False})))

    def test_claude_with_unreadable_status_is_logged_out(self):
        self.assertFalse(claude_logged_in(1, "error: unknown command"))

    def test_codex_reads_its_login_status(self):
        self.assertTrue(codex_logged_in(0, "Logged in using ChatGPT"))
        self.assertFalse(codex_logged_in(1, "Not logged in"))


class ChooseBackendTest(unittest.TestCase):
    def test_configured_backend_wins(self):
        providers = {"claude": {"loggedIn": True}, "codex": {"loggedIn": True}}

        self.assertEqual(choose_backend("codex", providers), "codex")

    def test_first_run_picks_the_provider_that_is_logged_in(self):
        providers = {"claude": {"loggedIn": False}, "codex": {"loggedIn": True}}

        self.assertEqual(choose_backend("", providers), "codex")

    def test_claude_is_preferred_when_both_are_logged_in(self):
        providers = {"claude": {"loggedIn": True}, "codex": {"loggedIn": True}}

        self.assertEqual(choose_backend("", providers), "claude")


class SaveSettingTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "omadive" / "config.json"

    def tearDown(self):
        self.directory.cleanup()

    def test_saving_keeps_other_settings(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({"whisper_model": "/models/x.bin"}))

        save_setting(self.path, "language", "de")

        self.assertEqual(json.loads(self.path.read_text()), {"whisper_model": "/models/x.bin", "language": "de"})

    def test_unknown_values_are_refused(self):
        for key, value in [("backend", "gemini"), ("language", "xx"), ("whisper_model", "/tmp/evil")]:
            with self.assertRaises(ValueError, msg=key):
                save_setting(self.path, key, value)


class OcrCodesTest(unittest.TestCase):
    def test_every_language_has_a_tesseract_code(self):
        self.assertEqual(set(OCR_CODES), set(LANGUAGES))


if __name__ == "__main__":
    unittest.main()
