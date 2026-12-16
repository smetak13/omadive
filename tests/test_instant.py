import unittest

from daemon.instant import GRAMMAR, HINTS, normalized, parse, run, whisper_prompt
from daemon.setup import LANGUAGES


class ParseTest(unittest.TestCase):
    def test_opening_an_app(self):
        command = parse("Open Spotify.", "en")

        self.assertEqual(command, ("open", "spotify"))

    def test_politeness_and_articles_are_ignored(self):
        command = parse("Could you open the Files, please?", "en")

        self.assertEqual(command, ("open", "files"))

    def test_closing_an_app(self):
        command = parse("Quit Spotify", "en")

        self.assertEqual(command, ("close", "spotify"))

    def test_closing_the_current_window(self):
        command = parse("Close this window.", "en")

        self.assertEqual(command, ("close_window", None))

    def test_showing_a_workspace_by_digit_or_word(self):
        commands = [parse("Go to workspace 3.", "en"), parse("workspace three", "en")]

        self.assertEqual(commands, [("workspace", 3), ("workspace", 3)])

    def test_moving_the_current_window_to_a_workspace(self):
        command = parse("Move this window to workspace 2", "en")

        self.assertEqual(command, ("move_window", 2))

    def test_workspaces_outside_one_to_ten_are_not_instant(self):
        command = parse("Go to workspace 12", "en")

        self.assertIsNone(command)

    def test_other_requests_are_not_instant(self):
        for text in ["What's on my screen?", "Can you summarize this page?", "Reply to Anna that I'm late"]:
            self.assertIsNone(parse(text, "en"), text)


SPOKEN = {
    "cs": ["Otevři Spotify, prosím.", "Zavři Spotify", "Zavři tohle okno.", "Přepni na plochu 3", "Přesuň okno na plochu dvě"],
    "de": ["Öffne bitte Spotify.", "Schließe Spotify", "Schließ das Fenster.", "Wechsle zu Arbeitsbereich 3", "Verschiebe das Fenster auf Arbeitsbereich zwei"],
    "es": ["Abre Spotify, por favor.", "Cierra Spotify", "Cierra esta ventana.", "Ve al escritorio 3", "Mueve la ventana al escritorio dos"],
    "fr": ["Ouvre Spotify, s'il te plaît.", "Ferme Spotify", "Ferme cette fenêtre.", "Va sur le bureau 3", "Déplace la fenêtre sur le bureau deux"],
    "it": ["Apri Spotify, per favore.", "Chiudi Spotify", "Chiudi questa finestra.", "Vai al desktop 3", "Sposta la finestra sul desktop due"],
    "nl": ["Open Spotify alsjeblieft.", "Sluit Spotify", "Sluit dit venster.", "Ga naar werkruimte 3", "Verplaats het venster naar werkruimte twee"],
    "pl": ["Otwórz Spotify, proszę.", "Zamknij Spotify", "Zamknij to okno.", "Przejdź na pulpit 3", "Przenieś okno na pulpit dwa"],
    "pt": ["Abre o Spotify, por favor.", "Fecha o Spotify", "Fecha esta janela.", "Vai para a área de trabalho 3", "Move a janela para a área de trabalho dois"],
    "sv": ["Öppna Spotify, tack.", "Stäng Spotify", "Stäng fönstret.", "Gå till arbetsyta 3", "Flytta fönstret till arbetsyta två"],
    "tr": ["Spotify'ı aç lütfen.", "Spotify'ı kapat", "Bu pencereyi kapat.", "Çalışma alanı 3'e geç", "Bu pencereyi çalışma alanı 2'ye taşı"],
    "uk": ["Відкрий Spotify, будь ласка.", "Закрий Spotify", "Закрий це вікно.", "Перейди на робочий стіл 3", "Перемісти вікно на робочий стіл два"],
    "ru": ["Открой Spotify, пожалуйста.", "Закрой Spotify", "Закрой это окно.", "Перейди на рабочий стол 3", "Перемести окно на рабочий стол два"],
    "ja": ["Spotifyを開いてください。", "Spotifyを閉じて", "このウィンドウを閉じて。", "ワークスペース3に移動して", "このウィンドウをワークスペース2に移動して"],
    "ko": ["스포티파이 열어줘", "스포티파이 닫아줘", "이 창 닫아줘", "워크스페이스 3으로 이동해줘", "이 창을 워크스페이스 2로 옮겨줘"],
    "zh": ["请打开Spotify。", "关闭Spotify", "关闭这个窗口。", "切换到工作区3", "把这个窗口移到工作区二"],
}


class ParseEveryLanguageTest(unittest.TestCase):
    def test_every_command_in_every_supported_language(self):
        for language, spoken in SPOKEN.items():
            app = normalized("스포티파이" if language == "ko" else "Spotify")
            expected = [("open", app), ("close", app), ("close_window", None), ("workspace", 3), ("move_window", 2)]

            heard = [parse(text, language) for text in spoken]

            self.assertEqual(heard, expected, language)

    def test_every_supported_language_has_a_grammar(self):
        self.assertEqual(set(GRAMMAR), set(LANGUAGES))


class MishearingTest(unittest.TestCase):
    def test_czech_commands_as_whisper_actually_heard_them(self):
        cases = [
            ("Potvřit terminal.", ("open", "terminal")),
            ("Otevřit browser.", ("open", "browser")),
            ("Odtevři obsidien.", ("open", "obsidien")),
            ("přepním na plochu 3", ("workspace", 3)),
            ("Zavřit tohle ok.", ("close_window", None)),
        ]
        for text, command in cases:
            self.assertEqual(parse(text, "cs"), command, text)

    def test_czech_workspace_requests_from_the_second_test_session(self):
        cases = [
            ("Otevře Workspace 3.", ("workspace", 3)),
            ("Potemře plochu 3.", ("workspace", 3)),
            ("Vy děnem plochu dva.", ("workspace", 2)),
            ("Dejš neplochu jedna.", ("workspace", 1)),
        ]
        for text, command in cases:
            self.assertEqual(parse(text, "cs"), command, text)

    def test_a_misheard_verb_is_never_corrected_into_a_form_its_command_lacks(self):
        command = parse("Zavře okno.", "cs")

        self.assertEqual(command, ("close_window", None))

    def test_a_short_request_ending_in_a_workspace_number_shows_it_in_any_language(self):
        cases = [("en", "Open workspace 4"), ("de", "Zeig mir Arbeitsbereich 4"), ("es", "Abre el escritorio 4")]
        for language, text in cases:
            self.assertEqual(parse(text, language), ("workspace", 4), text)

    def test_czech_infinitives_work(self):
        cases = [
            ("Otevřít Obsidian", ("open", "obsidian")),
            ("Zavřít okno", ("close_window", None)),
            ("Přepnout na plochu 2", ("workspace", 2)),
            ("Přesunout okno na plochu 4", ("move_window", 4)),
        ]
        for text, command in cases:
            self.assertEqual(parse(text, "cs"), command, text)

    def test_moving_without_naming_the_window_moves_the_focused_one(self):
        command = parse("Přesuň na plochu 2", "cs")

        self.assertEqual(command, ("move_window", 2))


class WhisperPromptTest(unittest.TestCase):
    def test_names_the_command_words_and_the_installed_apps(self):
        prompt = whisper_prompt("cs", ["Obsidian", "WhatsApp"])

        self.assertEqual(prompt, HINTS["cs"] + ", Obsidian, WhatsApp.")

    def test_stays_short_with_many_apps(self):
        prompt = whisper_prompt("en", [f"App number {index}" for index in range(200)])

        self.assertLessEqual(len(prompt), 600)

    def test_one_word_names_come_first_when_not_all_apps_fit(self):
        prompt = whisper_prompt("en", [f"Long app name {index}" for index in range(100)] + ["Obsidian"])

        self.assertIn("Obsidian", prompt)

    def test_every_supported_language_has_a_hint(self):
        self.assertEqual(set(HINTS), set(LANGUAGES))


class FakeDesktop:
    def __init__(self, windows=()):
        self.windows = list(windows)
        self.calls = []

    def list_windows(self):
        return {"monitors": [], "windows": self.windows}

    def launch(self, command):
        self.calls.append(("launch", command))

    def close_window(self, address):
        self.calls.append(("close_window", address))

    def show_workspace(self, workspace):
        self.calls.append(("show_workspace", workspace))

    def move_window(self, address, workspace):
        self.calls.append(("move_window", address, workspace))


def window(address, window_class, focused=False):
    return {"address": address, "class": window_class, "title": "", "monitor": "DP-1", "workspace": "1", "focused": focused}


APPS = {"Google Maps": "Google Maps", "Spotify": "spotify", "Obsidian": "obsidian", "Notion": "notion", "Motion": "motion"}


class RunTest(unittest.TestCase):
    def test_opens_an_installed_app_by_its_name(self):
        desktop = FakeDesktop()

        done = run(("open", "google maps"), desktop, APPS)

        self.assertTrue(done)
        self.assertEqual(desktop.calls, [("launch", "gtk-launch 'Google Maps'")])

    def test_an_unknown_app_is_left_to_the_agent(self):
        desktop = FakeDesktop()

        done = run(("open", "mi posledni e mail od anny"), desktop, APPS)

        self.assertFalse(done)
        self.assertEqual(desktop.calls, [])

    def test_closes_every_window_of_the_app(self):
        desktop = FakeDesktop([window("0x1", "spotify"), window("0x2", "firefox"), window("0x3", "brave-web.whatsapp.com__-Default")])

        done = run(("close", "whats app"), desktop, APPS)

        self.assertTrue(done)
        self.assertEqual(desktop.calls, [("close_window", "0x3")])

    def test_closing_an_app_without_windows_is_left_to_the_agent(self):
        desktop = FakeDesktop([window("0x2", "firefox")])

        done = run(("close", "spotify"), desktop, APPS)

        self.assertFalse(done)

    def test_closes_the_focused_window(self):
        desktop = FakeDesktop([window("0x1", "spotify"), window("0x2", "firefox", focused=True)])

        run(("close_window", None), desktop, APPS)

        self.assertEqual(desktop.calls, [("close_window", "0x2")])

    def test_shows_a_workspace(self):
        desktop = FakeDesktop()

        run(("workspace", 4), desktop, APPS)

        self.assertEqual(desktop.calls, [("show_workspace", 4)])

    def test_moves_the_focused_window_to_a_workspace(self):
        desktop = FakeDesktop([window("0x2", "firefox", focused=True)])

        run(("move_window", 3), desktop, APPS)

        self.assertEqual(desktop.calls, [("move_window", "0x2", 3)])

    def test_without_a_focused_window_moving_is_left_to_the_agent(self):
        desktop = FakeDesktop([window("0x2", "firefox")])

        done = run(("move_window", 3), desktop, APPS)

        self.assertFalse(done)


class RunMisheardNamesTest(unittest.TestCase):
    def test_opens_the_one_app_whose_name_is_close(self):
        desktop = FakeDesktop()

        done = run(("open", "obsidien"), desktop, APPS)

        self.assertTrue(done)
        self.assertEqual(desktop.calls, [("launch", "gtk-launch obsidian")])

    def test_two_equally_close_apps_are_left_to_the_agent(self):
        desktop = FakeDesktop()

        done = run(("open", "lotion"), desktop, APPS)

        self.assertFalse(done)

    def test_closes_an_app_whose_name_was_misheard(self):
        desktop = FakeDesktop([window("0x1", "obsidian"), window("0x2", "firefox")])

        run(("close", "obsidien"), desktop, APPS)

        self.assertEqual(desktop.calls, [("close_window", "0x1")])


if __name__ == "__main__":
    unittest.main()
