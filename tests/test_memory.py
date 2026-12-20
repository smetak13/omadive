import tempfile
import unittest
from pathlib import Path

from daemon.files import OMADIVE_DIR
from daemon.memory import MEMORY_DIR, Memory, carry_over_memory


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


class MemoryLocationTest(unittest.TestCase):
    def test_memory_is_kept_outside_the_plugin_folder(self):
        self.assertFalse(MEMORY_DIR.resolve().is_relative_to(OMADIVE_DIR))


class CarryOverMemoryTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.old = Path(self.directory.name) / "plugin" / "memory"
        self.new = Path(self.directory.name) / "data" / "memory"

    def tearDown(self):
        self.directory.cleanup()

    def test_notes_from_the_plugin_folder_are_carried_over(self):
        Memory(self.old / "workflow.md").remember("Email app: Omamail")

        carry_over_memory(self.old, self.new)

        self.assertEqual(Memory(self.new / "workflow.md").notes(), ["Email app: Omamail"])

    def test_carried_over_notes_keep_their_scripts(self):
        Memory(self.old / "workflow.md").remember("Blur a photo", "magick in.png -blur 0x8 out.png")

        carry_over_memory(self.old, self.new)
        memory = Memory(self.new / "workflow.md")
        memory.remove_unused_scripts()

        scripts = list(memory.scripts.iterdir())
        self.assertEqual(len(scripts), 1)
        self.assertIn(str(scripts[0]), memory.notes()[0])
        self.assertEqual(scripts[0].read_text(), "magick in.png -blur 0x8 out.png")

    def test_memory_already_in_the_data_folder_is_kept(self):
        Memory(self.old / "workflow.md").remember("Email app: Omamail")
        Memory(self.new / "workflow.md").remember("Email app: Gmail")

        carry_over_memory(self.old, self.new)

        self.assertEqual(Memory(self.new / "workflow.md").notes(), ["Email app: Gmail"])

    def test_the_plugin_folder_is_left_untouched(self):
        Memory(self.old / "workflow.md").remember("Email app: Omamail")
        before = (self.old / "workflow.md").read_text()

        carry_over_memory(self.old, self.new)

        self.assertEqual((self.old / "workflow.md").read_text(), before)


if __name__ == "__main__":
    unittest.main()
