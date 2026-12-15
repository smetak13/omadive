import json
import re
import unittest
from pathlib import Path

from daemon.safety import RISKS, reply_intent
from daemon.setup import LANGUAGES
from daemon.strings import Strings

I18N = Path(__file__).resolve().parent.parent / "i18n"
QUOTED = re.compile(r"[„“”«»「」\"]([^„“”«»「」\"]+)[„“”«»「」\"]")


def catalog(code):
    return json.loads((I18N / f"{code}.json").read_text())


class CatalogTest(unittest.TestCase):
    def test_every_language_has_a_catalog_with_the_english_keys(self):
        english = set(catalog("en"))
        for code in LANGUAGES:
            missing = english - set(catalog(code)) - {"tooltip", "settings.title"}
            self.assertEqual(missing, set(), code)

    def test_every_risk_has_an_english_description(self):
        for reason, _ in RISKS:
            self.assertIn(f"risk.{reason}", catalog("en"))

    def test_the_confirmation_hint_names_a_yes_and_a_no_that_are_understood(self):
        for code in LANGUAGES:
            yes, no = QUOTED.findall(catalog(code)["confirm.hint"])
            self.assertEqual((reply_intent(yes), reply_intent(no)), ("yes", "no"), code)


class StringsTest(unittest.TestCase):
    def test_looks_up_the_selected_language(self):
        self.assertEqual(Strings("de").t("confirm.title"), catalog("de")["confirm.title"])

    def test_fills_placeholders(self):
        self.assertIn("Claude", Strings("en").t("daemon.notSetUp", "Claude"))

    def test_falls_back_to_english(self):
        self.assertEqual(Strings("de").t("tooltip"), "Omadive")


if __name__ == "__main__":
    unittest.main()
