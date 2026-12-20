import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from daemon.omadive import clean_transcript, is_noise, is_speech
from daemon.speech import Whisper


def running(pid):
    try:
        return Path(f"/proc/{pid}/stat").read_text().split()[2] != "Z"
    except FileNotFoundError:
        return False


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


    def test_the_server_exits_when_the_daemon_is_killed(self):
        with tempfile.TemporaryDirectory() as bin_dir:
            fake = Path(bin_dir) / "whisper-server"
            fake.write_text("#!/bin/sh\nexec sleep 60\n")
            fake.chmod(0o755)
            starter = "from daemon.speech import Whisper; w = Whisper('m', 'en', ''); w.start(); print(w.process.pid, flush=True); import time; time.sleep(60)"
            daemon = subprocess.Popen([sys.executable, "-c", starter], stdout=subprocess.PIPE, text=True, env={**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"})
            server = int(daemon.stdout.readline())

            daemon.kill()
            daemon.wait()

            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and running(server):
                time.sleep(0.05)
            alive = running(server)
            if alive:
                os.kill(server, signal.SIGKILL)
            self.assertFalse(alive)


if __name__ == "__main__":
    unittest.main()
