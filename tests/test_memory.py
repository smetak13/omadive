import tempfile
import unittest
from pathlib import Path

from daemon.memory import Memory


class MemoryTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "memory" / "workflow.md"
        self.memory = Memory(self.path)

    def tearDown(self):
        self.directory.cleanup()

    def test_starts_empty(self):
        self.assertEqual(self.memory.notes(), [])
        self.assertEqual(self.memory.as_prompt(), "")

    def test_remembered_notes_are_kept_in_a_markdown_file(self):
        self.memory.remember("Email app: Omamail")

        self.assertEqual(Memory(self.path).notes(), ["Email app: Omamail"])
        self.assertIn("- Email app: Omamail", self.path.read_text())

    def test_a_note_can_keep_the_exact_script_next_to_it(self):
        self.memory.remember("Video effect: slow zoom", script="ffmpeg -i \"$1\" -vf zoompan out.mp4")

        note = self.memory.notes()[0]
        script = Path(note.split("(script: ")[1].rstrip(")"))
        self.assertTrue(note.startswith("Video effect: slow zoom"))
        self.assertIn("zoompan", script.read_text())

    def test_scripts_of_forgotten_notes_are_removed_when_cleaning_up(self):
        self.memory.remember("Video effect: slow zoom", script="ffmpeg -vf zoompan")
        self.memory.remember("Photo effect: grain", script="magick -noise")
        self.memory.forget("slow zoom")

        self.memory.remove_unused_scripts()

        scripts = [path.read_text() for path in (self.path.parent / "recipes").iterdir()]
        self.assertEqual(scripts, ["magick -noise"])

    def test_the_same_note_is_stored_once(self):
        self.memory.remember("Email app: Omamail")
        self.memory.remember("email app: omamail")

        self.assertEqual(len(self.memory.notes()), 1)

    def test_forget_removes_matching_notes(self):
        self.memory.remember("Email app: Omamail")
        self.memory.remember("Browser: Brave")

        removed = self.memory.forget("omamail")

        self.assertEqual(removed, 1)
        self.assertEqual(self.memory.notes(), ["Browser: Brave"])

    def test_personal_data_is_refused(self):
        for note in ["Partner's email is anna@example.com", "Phone 777123456", "Card 4111 1111 1111 1111", "GitHub password is hunter2"]:
            with self.assertRaises(ValueError, msg=note):
                self.memory.remember(note)

        self.assertEqual(self.memory.notes(), [])

    def test_long_notes_are_refused(self):
        with self.assertRaises(ValueError):
            self.memory.remember("x" * 300)

    def test_prompt_lists_the_notes(self):
        self.memory.remember("Email app: Omamail")

        self.assertIn("- Email app: Omamail", self.memory.as_prompt())


if __name__ == "__main__":
    unittest.main()
