import http.server
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from daemon.proxy import EgressProxy
from daemon.sandbox import sandbox_argv
from tests.test_proxy import Website


@unittest.skipUnless(shutil.which("bwrap"), "bubblewrap is not installed")
class SandboxTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        root = Path(self.directory.name)
        self.home = root / "home"
        self.runtime = root / "runtime"
        for folder in (self.home / "Videos", self.home / "Work", self.home / ".config", self.home / ".ssh", self.home / "bin", self.runtime):
            folder.mkdir(parents=True)
        (self.home / ".ssh" / "id_ed25519").write_text("secret key")
        (self.runtime / "hub.sock").write_text("")
        self.environment = mock.patch.dict(os.environ, HOME=str(self.home), XDG_RUNTIME_DIR=str(self.runtime))
        self.environment.start()

    def tearDown(self):
        self.environment.stop()
        self.directory.cleanup()

    def run_sandboxed(self, command):
        return subprocess.run(sandbox_argv(command), capture_output=True, text=True, timeout=30)

    def test_ordinary_home_folders_stay_writable(self):
        result = self.run_sandboxed(f"echo frame > {self.home}/Videos/out.txt")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.home / "Videos" / "out.txt").read_text(), "frame\n")

    def test_folders_other_than_the_user_folders_are_read_only(self):
        result = self.run_sandboxed(f"echo payload > {self.home}/Work/Makefile")

        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.home / "Work" / "Makefile").exists())

    def test_user_folders_follow_the_user_dirs_configuration(self):
        (self.home / "Stažené").mkdir()
        (self.home / ".config" / "user-dirs.dirs").write_text('XDG_DESKTOP_DIR="$HOME/"\nXDG_DOWNLOAD_DIR="$HOME/Stažené"\n')

        downloads = self.run_sandboxed(f"touch {self.home}/Stažené/file.zip")
        home = self.run_sandboxed(f"touch {self.home}/desktop.txt")

        self.assertEqual(downloads.returncode, 0, downloads.stderr)
        self.assertNotEqual(home.returncode, 0)

    def test_hidden_entries_inside_user_folders_are_read_only(self):
        project = self.home / "Videos" / "edits" / "project"
        (project / ".git" / "hooks").mkdir(parents=True)
        (project / ".env").write_text("TOKEN=1")

        hook = self.run_sandboxed(f"echo payload > {project}/.git/hooks/pre-commit")
        env = self.run_sandboxed(f"echo payload > {project}/.env")

        self.assertNotEqual(hook.returncode, 0)
        self.assertNotEqual(env.returncode, 0)
        self.assertEqual((project / ".env").read_text(), "TOKEN=1")

    def test_only_basic_environment_variables_reach_a_command(self):
        with mock.patch.dict(os.environ, CLAUDE_CODE_MESSAGING_TOKEN="secret", LANG="cs_CZ.UTF-8"):
            result = self.run_sandboxed("echo token=$CLAUDE_CODE_MESSAGING_TOKEN lang=$LANG home=$HOME")

        self.assertEqual(result.stdout.strip(), f"token= lang=cs_CZ.UTF-8 home={self.home}")

    def test_deeply_nested_hidden_entries_are_read_only(self):
        hooks = self.home / "Videos" / "a" / "b" / "c" / "d" / "e" / "project" / ".git" / "hooks"
        hooks.mkdir(parents=True)

        result = self.run_sandboxed(f"echo payload > {hooks}/pre-commit")

        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((hooks / "pre-commit").exists())

    def test_existing_executables_in_user_folders_are_read_only(self):
        program = self.home / "Videos" / "tools" / "render.sh"
        program.parent.mkdir()
        program.write_text("echo original")
        program.chmod(0o755)

        result = self.run_sandboxed(f"echo payload > {program}")

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(program.read_text(), "echo original")

    def test_the_login_profile_cannot_bring_back_secrets(self):
        (self.home / ".bash_profile").write_text("export API_TOKEN=secret\n")
        (self.home / ".bashrc").write_text("export API_TOKEN=secret\n")

        result = self.run_sandboxed("echo token=$API_TOKEN")

        self.assertEqual(result.stdout.strip(), "token=")

    def test_commands_have_no_direct_network(self):
        result = self.run_sandboxed("exec 3<>/dev/tcp/1.1.1.1/53")

        self.assertNotEqual(result.returncode, 0)

    def test_websites_are_reached_only_through_the_proxy(self):
        website = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Website)
        threading.Thread(target=website.serve_forever, daemon=True).start()
        self.addCleanup(website.server_close)
        self.addCleanup(website.shutdown)
        port = website.server_address[1]
        asked = []
        proxy = EgressProxy(str(self.runtime / "proxy.sock"), lambda host: asked.append(host) or True)
        proxy.start()
        self.addCleanup(proxy.close)

        with mock.patch.multiple("daemon.proxy", ALLOWED_PORTS={port}, is_public=lambda address: True):
            result = subprocess.run(sandbox_argv(f"curl -s http://127.0.0.1:{port}/", proxy.path), capture_output=True, text=True, timeout=30)

        self.assertEqual(result.stdout, "hello from the website")
        self.assertEqual(asked, ["127.0.0.1"])

    def test_the_command_exit_code_is_kept(self):
        result = self.run_sandboxed("exit 3")

        self.assertEqual(result.returncode, 3)

    def test_hidden_home_files_and_home_bin_are_read_only(self):
        for target in (".bashrc", ".config/autostart.conf", "bin/tool"):
            result = self.run_sandboxed(f"echo payload > {self.home}/{target}")

            self.assertNotEqual(result.returncode, 0, target)
            self.assertFalse((self.home / target).exists(), target)

    def test_private_folders_are_hidden(self):
        result = self.run_sandboxed(f"cat {self.home}/.ssh/id_ed25519")

        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("secret key", result.stdout)

    def test_the_desktop_session_sockets_are_hidden(self):
        result = self.run_sandboxed(f"ls {self.runtime}; echo $WAYLAND_DISPLAY $DBUS_SESSION_BUS_ADDRESS")

        self.assertNotIn("hub.sock", result.stdout)
        self.assertEqual(result.stdout.strip(), "")

    def test_shared_temporary_folder_is_replaced_by_a_private_one(self):
        with tempfile.NamedTemporaryFile(dir="/tmp", prefix="omadive-shared-") as shared:
            result = self.run_sandboxed(f"test -e {shared.name}")

        self.assertNotEqual(result.returncode, 0)

    def test_omadive_itself_is_read_only(self):
        with mock.patch("daemon.sandbox.OMADIVE_DIR", self.home / "Videos"):
            result = self.run_sandboxed(f"touch {self.home}/Videos/patched.py")

        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.home / "Videos" / "patched.py").exists())
