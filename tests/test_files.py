import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from daemon.files import OMADIVE_DIR, edit_file, path_risk, read_file, read_risk, write_file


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
    def test_files_in_user_folders_and_tmp_are_safe(self):
        for path in ["~/Documents/talk.md", "~/Downloads/x.py", "/tmp/out.txt"]:
            self.assertIsNone(path_risk(path), path)

    def test_files_elsewhere_in_home_need_approval_like_in_the_sandbox(self):
        for path in [str(Path.home() / "x.py"), "~/Work/project/Makefile"]:
            self.assertIsNotNone(path_risk(path), path)

    def test_home_configuration_and_programs_need_approval(self):
        paths = [
            "~/.bashrc", "~/.config/hypr/hyprland.conf", "~/.config/systemd/user/app.service",
            "~/.local/bin/tool", "~/bin/tool", "~/project/.git/hooks/pre-commit", "~/project/.env",
        ]

        for path in paths:
            self.assertIsNotNone(path_risk(path), path)

    def test_existing_executables_need_approval(self):
        with tempfile.TemporaryDirectory() as directory:
            program = Path(directory) / "tool"
            program.touch(mode=0o755)

            self.assertIsNotNone(path_risk(program))

    def test_a_symlink_cannot_hide_a_sensitive_source_or_target(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch.dict(os.environ, HOME=directory):
            home = Path(directory)
            (home / ".bashrc").symlink_to(home / "startup")
            (home / "notes").symlink_to(home / ".profile")

            self.assertIsNotNone(path_risk(home / ".bashrc"))
            self.assertIsNotNone(path_risk(home / "notes"))

    def test_files_elsewhere_are_system_files(self):
        for path in ["/etc/hosts", "/usr/share/x", "~/../other/x", "/tmp/../etc/passwd"]:
            self.assertEqual(path_risk(path), "modify system files", path)


if __name__ == "__main__":
    unittest.main()


class ReadRiskTest(unittest.TestCase):
    def test_private_credentials_need_approval_to_read(self):
        for path in ["~/.ssh/id_ed25519", "~/.config/BraveSoftware/Default/Cookies", "~/.claude.json", "~/.codex/auth.json"]:
            self.assertIsNotNone(read_risk(path), path)

    def test_ordinary_files_are_read_freely(self):
        for path in ["~/Documents/notes.md", "~/.config/hypr/hyprland.conf", "/etc/os-release"]:
            self.assertIsNone(read_risk(path), path)


class OmadiveItselfTest(unittest.TestCase):
    def test_changing_omadive_itself_needs_approval(self):
        self.assertIsNotNone(path_risk(OMADIVE_DIR / "daemon" / "safety.py"))
