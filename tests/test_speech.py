import unittest
from unittest import mock

from daemon.omadive import clean_transcript, is_noise, is_speech
from daemon.speech import Whisper


class IsSpeechTest(unittest.TestCase):
    def test_words_are_speech(self):
        self.assertTrue(is_speech(" Open Firefox. "))

    def test_blank_audio_markers_are_not_speech(self):
        self.assertFalse(is_speech("[BLANK_AUDIO]"))

    def test_sound_descriptions_are_not_speech(self):
        for text in ["(electronic beeping)", "*music*", "[MUSIC]"]:
            self.assertFalse(is_speech(text), text)

    def test_punctuation_alone_is_not_speech(self):
        self.assertFalse(is_speech(" . "))


class CleanTranscriptTest(unittest.TestCase):
    def test_sound_descriptions_are_removed(self):
        self.assertEqual(clean_transcript(" (bell dings) Yes. [MUSIC]"), "Yes.")


class IsNoiseTest(unittest.TestCase):
    def test_typical_whisper_hallucinations_are_noise(self):
        for text in ["Thank you.", "Thanks for watching!", "you", "Děkuji."]:
            self.assertTrue(is_noise(text), text)

    def test_clear_speech_is_not_noise(self):
        for text in ["Open Spotify and play some jazz", "No.", "Yeah."]:
            self.assertFalse(is_noise(text), text)


class WhisperStartTest(unittest.TestCase):
    def test_starts_the_server_with_the_hint_as_its_initial_prompt(self):
        with mock.patch("daemon.speech.subprocess.Popen") as popen:
            Whisper("/models/small.bin", "cs", "otevři, Obsidian.").start()

        arguments = popen.call_args.args[0]
        self.assertEqual(arguments[arguments.index("--prompt") + 1], "otevři, Obsidian.")


if __name__ == "__main__":
    unittest.main()
