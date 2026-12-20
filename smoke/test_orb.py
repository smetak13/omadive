import json
import secrets
import subprocess
import time
import unittest
from pathlib import Path

PLUGIN = "smetak13.omadive"
LAYER = "omarchy-omadive"
STARTUP_SECONDS = 60
INSTANT_SECONDS = 10
AGENT_SECONDS = 240
POLL_SECONDS = 0.25


def run(*command):
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout.strip()


def orb():
    return json.loads(run("omarchy-shell", PLUGIN, "state"))


def hyprland(kind):
    return json.loads(run("hyprctl", "-j", kind))


def orb_layer_shown():
    return any(
        layer["namespace"] == LAYER
        for monitor in hyprland("layers").values()
        for level in monitor["levels"].values()
        for layer in level
    )


def daemon_pid():
    found = subprocess.run(["pgrep", "-f", "python3 -m daemon.omadive"], capture_output=True, text=True).stdout.split()
    return int(found[0]) if found else None


def children(pid, name):
    return [int(child) for child in subprocess.run(["pgrep", "-P", str(pid), "-x", name], capture_output=True, text=True).stdout.split()]


def running(pid):
    try:
        return Path(f"/proc/{pid}/stat").read_text().split()[2] != "Z"
    except FileNotFoundError:
        return False


def focused_monitor():
    return next(monitor for monitor in hyprland("monitors") if monitor["focused"])


def workspace_number(workspace_id):
    return (workspace_id - 1) % 10 + 1


def show_workspace(number, monitor):
    run("hyprctl", "dispatch", f"o.workspaces.focus({number}, '{monitor}')")


def documents_folder():
    return Path(run("xdg-user-dir", "DOCUMENTS"))


def wait_for(condition, seconds, what):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        state = orb()
        if state["bubbleKind"] == "error":
            raise AssertionError(f"orb showed an error while waiting for {what}: {state['bubbleText']}")
        if condition(state):
            return state
        time.sleep(POLL_SECONDS)
    raise AssertionError(f"timed out after {seconds}s waiting for {what}; orb state: {orb()}")


def hide_orb():
    run("omarchy-shell", "shell", "hide", PLUGIN)
    wait_for(lambda state: not state["opened"], INSTANT_SECONDS, "the orb to close")


class OrbSmokeTest(unittest.TestCase):
    def setUp(self):
        run("omarchy-shell", "shell", "ping")
        if orb()["opened"]:
            hide_orb()
        run("omarchy-shell", "shell", "summon", PLUGIN, "{}")
        self.addCleanup(hide_orb)
        wait_for(lambda state: state["mic"] not in ("off", ""), STARTUP_SECONDS, "the orb to start listening")
        self.daemon = daemon_pid()
        run("omarchy-shell", PLUGIN, "mute")
        wait_for(lambda state: state["mic"] == "off", INSTANT_SECONDS, "the microphone to mute")

    def ask(self, text):
        run("omarchy-shell", PLUGIN, "ask", text)

    def test_the_orb_opens_listens_and_cleans_up_when_hidden(self):
        speech_servers = children(self.daemon, "whisper-server")

        self.assertTrue(orb_layer_shown())
        self.assertEqual(len(speech_servers), 1)

        hide_orb()

        deadline = time.monotonic() + INSTANT_SECONDS
        while time.monotonic() < deadline and (orb_layer_shown() or running(self.daemon) or running(speech_servers[0])):
            time.sleep(POLL_SECONDS)
        self.assertFalse(orb_layer_shown())
        self.assertFalse(running(self.daemon))
        self.assertFalse(running(speech_servers[0]))

    def test_an_instant_command_switches_workspace_without_the_agent(self):
        monitor = focused_monitor()
        start = workspace_number(monitor["activeWorkspace"]["id"])
        target = 8 if start == 7 else 7
        self.addCleanup(show_workspace, start, monitor["name"])

        self.ask(f"go to workspace {target}")

        deadline = time.monotonic() + INSTANT_SECONDS
        while time.monotonic() < deadline and workspace_number(focused_monitor()["activeWorkspace"]["id"]) != target:
            time.sleep(POLL_SECONDS)
        state = orb()
        self.assertEqual(workspace_number(focused_monitor()["activeWorkspace"]["id"]), target)
        self.assertEqual(state["task"], "")
        self.assertEqual(state["work"], "idle")

    def test_the_agent_creates_a_file_and_reports_back(self):
        token = f"pineapple-{secrets.token_hex(3)}"
        path = documents_folder() / f"omadive-smoke-{token}.txt"
        self.addCleanup(path.unlink, missing_ok=True)

        self.ask(f"Create a text file named {path.name} in my Documents folder containing only the word {token}, then tell me it's done.")

        def reported(state):
            if state["bubbleKind"] in ("ask", "confirm"):
                raise AssertionError(f"the orb asked instead of acting: {state['bubbleText']}")
            return path.exists() and state["work"] == "idle" and state["bubbleKind"] == "tell"

        state = wait_for(reported, AGENT_SECONDS, "the file and the agent's report")
        self.assertEqual(path.read_text().strip(), token)
        self.assertNotEqual(state["bubbleText"], "")


if __name__ == "__main__":
    unittest.main()
