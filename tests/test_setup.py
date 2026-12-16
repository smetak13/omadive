import json
import tempfile
import unittest
from pathlib import Path

from daemon.setup import DEFAULT_MODELS, OCR_CODES, LANGUAGES, choose_backend, claude_logged_in, claude_models, codex_logged_in, codex_models, save_setting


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

    def test_a_model_offered_by_the_provider_is_saved(self):
        save_setting(self.path, "model", "opus", ["sonnet", "opus"])

        self.assertEqual(json.loads(self.path.read_text()), {"model": "opus"})

    def test_a_model_the_provider_does_not_offer_is_refused(self):
        with self.assertRaises(ValueError):
            save_setting(self.path, "model", "gpt-6-luna", ["sonnet", "opus"])

    def test_switching_provider_goes_back_to_its_default_model(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({"backend": "claude", "model": "opus"}))

        save_setting(self.path, "backend", "codex")

        self.assertEqual(json.loads(self.path.read_text()), {"backend": "codex"})

    def test_unknown_values_are_refused(self):
        for key, value in [("backend", "gemini"), ("language", "xx"), ("whisper_model", "/tmp/evil")]:
            with self.assertRaises(ValueError, msg=key):
                save_setting(self.path, key, value)


CATALOG = {"models": [
    {"slug": "gpt-reserve", "display_name": "GPT-Reserve", "visibility": "hide", "priority": 1},
    {"slug": "gpt-5.6-luna", "display_name": "GPT-5.6-Luna", "visibility": "list", "priority": 4},
    {"slug": "gpt-6-luna", "display_name": "GPT-6-Luna", "visibility": "list", "priority": 2},
]}


class ModelsTest(unittest.TestCase):
    def test_claude_offers_sonnet_first(self):
        models = claude_models()

        self.assertEqual(models[0], {"id": "sonnet", "name": "Sonnet"})
        self.assertEqual(DEFAULT_MODELS["claude"], "sonnet")

    def test_codex_offers_the_models_its_catalog_lists_with_the_default_first(self):
        models = codex_models(json.dumps(CATALOG))

        self.assertEqual(models, [{"id": "gpt-6-luna", "name": "GPT-6-Luna"}, {"id": "gpt-5.6-luna", "name": "GPT-5.6-Luna"}])
        self.assertEqual(DEFAULT_MODELS["codex"], "gpt-6-luna")

    def test_an_unreadable_codex_catalog_still_offers_the_default(self):
        models = codex_models("Not logged in")

        self.assertEqual(models, [{"id": "gpt-6-luna", "name": "gpt-6-luna"}])


class OcrCodesTest(unittest.TestCase):
    def test_every_language_has_a_tesseract_code(self):
        self.assertEqual(set(OCR_CODES), set(LANGUAGES))


if __name__ == "__main__":
    unittest.main()
