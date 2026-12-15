import tempfile
import unittest
from pathlib import Path

from daemon.files import edit_file, path_risk, read_file, write_file


class FilesTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "notes" / "talk.md"

    def tearDown(self):
        self.directory.cleanup()

    def test_write_creates_folders_and_read_returns_numbered_lines(self):
        write_file(str(self.path), "# Title\nSecond line\n")

        self.assertEqual(read_file(str(self.path)), "1\t# Title\n2\tSecond line")

    def test_read_can_start_at_a_line(self):
        write_file(str(self.path), "a\nb\nc\n")

        self.assertEqual(read_file(str(self.path), offset=2, limit=1).splitlines()[0], "2\tb")

    def test_read_names_the_size_of_a_long_file(self):
        write_file(str(self.path), "".join(f"line {n}\n" for n in range(1, 1001)))

        self.assertIn("1000 lines", read_file(str(self.path), limit=10))

    def test_edit_replaces_text_that_occurs_once(self):
        write_file(str(self.path), "color: red;\nsize: 2;\n")

        edit_file(str(self.path), "red", "blue")

        self.assertEqual(self.path.read_text(), "color: blue;\nsize: 2;\n")

    def test_edit_refuses_missing_or_ambiguous_text(self):
        write_file(str(self.path), "a a\n")

        for old in ["a", "b"]:
            with self.assertRaises(ValueError, msg=old):
                edit_file(str(self.path), old, "c")


class PathRiskTest(unittest.TestCase):
    def test_files_in_home_and_tmp_are_safe(self):
        for path in ["~/Documents/talk.md", str(Path.home() / "x.py"), "/tmp/out.txt"]:
            self.assertIsNone(path_risk(path), path)

    def test_files_elsewhere_are_system_files(self):
        for path in ["/etc/hosts", "/usr/share/x", "~/../other/x", "/tmp/../etc/passwd"]:
            self.assertEqual(path_risk(path), "modify system files", path)


if __name__ == "__main__":
    unittest.main()
