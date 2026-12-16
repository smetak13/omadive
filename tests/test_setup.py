import json
import tempfile
import unittest
from pathlib import Path

from daemon.setup import OCR_CODES, LANGUAGES, choose_backend, claude_logged_in, claude_models, codex_logged_in, codex_models, default_model, pointer_allowed, save_setting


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

    def test_sound_can_be_muted(self):
        save_setting(self.path, "sound", "off")

        self.assertEqual(json.loads(self.path.read_text()), {"sound": "off"})

    def test_sound_takes_only_on_or_off(self):
        with self.assertRaises(ValueError):
            save_setting(self.path, "sound", "loud")

    def test_unknown_values_are_refused(self):
        for key, value in [("backend", "gemini"), ("language", "xx"), ("whisper_model", "/tmp/evil")]:
            with self.assertRaises(ValueError, msg=key):
                save_setting(self.path, key, value)


CATALOG = {"models": [
    {"slug": "gpt-reserve", "display_name": "GPT-Reserve", "visibility": "hide", "priority": 1},
    {"slug": "gpt-5.6-luna", "display_name": "GPT-5.6-Luna", "visibility": "list", "priority": 4},
    {"slug": "gpt-6-luna", "display_name": "GPT-6-Luna", "visibility": "list", "priority": 2},
]}


PAID_CATALOG = {"models": CATALOG["models"] + [{"slug": "gpt-6.1-terra", "display_name": "GPT-6.1-Terra", "visibility": "list", "priority": 1}, {"slug": "gpt-6.2-sol", "display_name": "GPT-6.2-Sol", "visibility": "list", "priority": 3}]}


class ModelsTest(unittest.TestCase):
    def test_claude_defaults_to_sonnet(self):
        models = claude_models()

        self.assertEqual(default_model(models), "sonnet")

    def test_codex_defaults_to_gpt_6_2_sol_when_the_account_has_it(self):
        models = codex_models(json.dumps(PAID_CATALOG))

        self.assertEqual([model["id"] for model in models], ["gpt-6.2-sol", "gpt-6.1-terra", "gpt-6-luna", "gpt-5.6-luna"])

    def test_without_gpt_6_2_sol_codex_falls_back_to_the_accounts_own_default(self):
        models = codex_models(json.dumps(CATALOG))

        self.assertEqual(models, [{"id": "gpt-6-luna", "name": "GPT-6-Luna"}, {"id": "gpt-5.6-luna", "name": "GPT-5.6-Luna"}])

    def test_an_unreadable_codex_catalog_leaves_the_choice_to_codex(self):
        models = codex_models("Not logged in")

        self.assertEqual(default_model(models), "")


class OcrCodesTest(unittest.TestCase):
    def test_every_language_has_a_tesseract_code(self):
        self.assertEqual(set(OCR_CODES), set(LANGUAGES))


if __name__ == "__main__":
    unittest.main()


class PointerAllowedTest(unittest.TestCase):
    def test_a_writable_device_is_allowed(self):
        with tempfile.NamedTemporaryFile() as device:
            self.assertTrue(pointer_allowed(Path(device.name)))

    def test_a_missing_device_is_not_allowed(self):
        self.assertFalse(pointer_allowed(Path("/nonexistent/uinput")))
