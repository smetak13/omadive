import os
import queue
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from daemon.files import OMADIVE_DIR
from daemon.memory import Memory
from daemon.strings import Strings

from daemon.omadive import APPS_PATH, MEMORY_PATH, ATTENTION_SOUND, CONTEXT_BUDGET, Daemon, action_status, load_config, remove_older_transcripts, higher_effort, is_close_command, is_stop_command, job_notice, load_websites


class MemoryFolderTest(unittest.TestCase):
    def test_memory_and_app_catalog_are_written_outside_the_plugin_folder(self):
        for path in (MEMORY_PATH, APPS_PATH):
            self.assertFalse(path.resolve().is_relative_to(OMADIVE_DIR), path)

    def test_notes_left_in_the_plugin_folder_are_carried_over_at_start(self):
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as runtime, mock.patch.dict(os.environ, XDG_RUNTIME_DIR=runtime):
            old, new = Path(root) / "plugin" / "memory", Path(root) / "data" / "memory"
            Memory(old / "workflow.md").remember("Email app: Omamail")
            with (
                mock.patch("daemon.omadive.LEGACY_MEMORY_DIR", old),
                mock.patch("daemon.omadive.MEMORY_DIR", new),
                mock.patch("daemon.omadive.MEMORY_PATH", new / "workflow.md"),
                mock.patch("daemon.omadive.APPS_PATH", new / "apps.md"),
            ):
                daemon = Daemon({"backend": "claude", "language": "en", "model": "", "effort": "low", "whisper_model": ""})
                self.addCleanup(daemon.runtime.cleanup)
                self.addCleanup(daemon.hub.server.server_close)

            self.assertEqual(daemon.memory.notes(), ["Email app: Omamail"])


class RuntimeDirectoryTest(unittest.TestCase):
    def test_refuses_a_shared_runtime_parent(self):
        with tempfile.TemporaryDirectory() as runtime, mock.patch.dict(os.environ, XDG_RUNTIME_DIR=runtime):
            Path(runtime).chmod(0o777)

            with self.assertRaises(PermissionError):
                Daemon({"language": "en"})

            self.assertEqual(list(Path(runtime).iterdir()), [])

    def test_daemons_without_a_runtime_directory_get_separate_private_directories(self):
        with (
            tempfile.TemporaryDirectory() as state,
            mock.patch.dict(os.environ, XDG_RUNTIME_DIR=""),
            mock.patch("daemon.omadive.STATE_DIR", Path(state)),
            mock.patch("daemon.omadive.MEMORY_DIR", Path(state) / "memory"),
            mock.patch("daemon.omadive.APPS_PATH", Path(state) / "apps.md"),
        ):
            config = {"backend": "claude", "language": "en", "model": "", "effort": "low", "whisper_model": ""}

            first = Daemon(config)
            second = Daemon(config)

            for daemon in (first, second):
                self.addCleanup(daemon.runtime.cleanup)
                self.addCleanup(daemon.hub.server.server_close)
            self.assertNotEqual(Path(first.hub.path).parent, Path(second.hub.path).parent)
            for daemon in (first, second):
                directory = Path(daemon.hub.path).parent
                self.assertEqual(directory.stat().st_uid, os.getuid())
                self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
                self.assertEqual(Path(daemon.agent.mcp_config_path).parent, directory)


class IsStopCommandTest(unittest.TestCase):
    def test_short_stop_phrases_stop_the_agent(self):
        for text in ["Stop.", "stop it", "Cancel!", "Hold on", "Wait.", "Zastav", "Stop, stop."]:
            self.assertTrue(is_stop_command(text), text)

    def test_instructions_that_mention_stopping_are_not_stop_commands(self):
        for text in ["Stop the music and open Spotify", "Cancel my order on Amazon", "Wait for the page to load and then click buy"]:
            self.assertFalse(is_stop_command(text), text)


class IsCloseCommandTest(unittest.TestCase):
    def test_asking_omadive_to_close_itself(self):
        for text in ["Close yourself.", "Okay, close yourself.", "Quit Omadive", "Turn yourself off", "Goodbye Omadive.", "Exit Omadive!"]:
            self.assertTrue(is_close_command(text), text)

    def test_closing_an_app_is_not_closing_omadive(self):
        for text in ["Close this application.", "Quit Spotify", "Close the tab and turn off the music"]:
            self.assertFalse(is_close_command(text), text)


class LoadConfigTest(unittest.TestCase):
    def test_each_provider_gets_its_default_model_unless_one_is_chosen(self):
        logged_in = {"claude": {"installed": True, "loggedIn": True}, "codex": {"installed": True, "loggedIn": True}}
        offered = {"claude": [{"id": "sonnet", "name": "Sonnet"}], "codex": [{"id": "gpt-6.2-sol", "name": "GPT-6.2-Sol"}]}
        cases = [({"backend": "codex"}, "gpt-6.2-sol"), ({"backend": "claude"}, "sonnet"), ({"backend": "claude", "model": "opus"}, "opus")]
        for saved, model in cases:
            with mock.patch("daemon.omadive.read_config", return_value=saved), mock.patch("daemon.omadive.provider_status", return_value=logged_in), \
                    mock.patch("daemon.omadive.available_models", side_effect=offered.get):
                config = load_config()

            self.assertEqual(config["model"], model, saved)


class HigherEffortTest(unittest.TestCase):
    def test_escalates_one_level(self):
        self.assertEqual(higher_effort("low"), "medium")

    def test_stays_at_the_top(self):
        self.assertEqual(higher_effort("max"), "max")


class JobNoticeTest(unittest.TestCase):
    def test_names_the_job_its_exit_code_and_output(self):
        notice = job_notice({"id": 2, "command": "ffmpeg -i a b", "code": 0, "output": "done"})

        self.assertIn("job 2", notice)
        self.assertIn("exit code 0", notice)
        self.assertIn("done", notice)


if __name__ == "__main__":
    unittest.main()


class FakeAgent:
    def __init__(self):
        self.calls = []

    def stop(self):
        self.calls.append(("stop",))

    def send(self, text, image=None):
        self.calls.append(("send", text))

    def reset(self, system_prompt):
        self.calls.append(("reset",))
        self.system_prompt = system_prompt


class FakeMemory:
    def __init__(self):
        self.prompt = ""

    def as_prompt(self):
        return self.prompt


class FakeDesktop:
    def screenshot(self):
        return None, None


def busy_daemon(request):
    daemon = Daemon.__new__(Daemon)
    daemon.lock = threading.Lock()
    daemon.output_lock = threading.Lock()
    daemon.busy = True
    daemon.waiter = None
    daemon.inbox = []
    daemon.notices = []
    daemon.request = request
    daemon.last_said = ""
    daemon.context_tokens = 0
    daemon.context_start = 0
    daemon.recent_actions = []
    daemon.last_told = ""
    daemon.conversation = []
    daemon.instructions = "Instructions"
    daemon.memory = FakeMemory()
    daemon.agent = FakeAgent()
    daemon.strings = Strings("en")
    daemon.config = {"language": "en"}
    daemon.desktop = FakeDesktop()
    daemon.sent = []
    daemon.send = daemon.sent.append
    daemon.host_lock = threading.Lock()
    daemon.approved_hosts = set()
    daemon.refused_hosts = set()
    return daemon


class WebsiteApprovalTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.websites = Path(self.directory.name) / "websites.json"

    def daemon(self):
        daemon = busy_daemon("compare keyboard prices")
        daemon.websites_path = self.websites
        daemon.approved_hosts = load_websites(self.websites)
        return daemon

    def test_an_approved_website_is_remembered_in_later_sessions(self):
        first = self.daemon()
        first._wait_for_reply = mock.Mock(return_value="yes")
        first.respond({"op": "approve_host", "host": "www.amazon.it"})
        later = self.daemon()
        later._wait_for_reply = mock.Mock()

        answer = later.respond({"op": "approve_host", "host": "www.amazon.it"})

        self.assertEqual(answer, {"approved": True})
        later._wait_for_reply.assert_not_called()

    def test_a_website_with_or_without_www_is_asked_about_once(self):
        daemon = self.daemon()
        daemon._wait_for_reply = mock.Mock(return_value="yes")

        daemon.respond({"op": "approve_host", "host": "fragrantica.com"})
        answer = daemon.respond({"op": "approve_host", "host": "www.fragrantica.com"})

        self.assertEqual(answer, {"approved": True})
        daemon._wait_for_reply.assert_called_once_with("confirm", "Connect to a website: fragrantica.com")

    def test_subdomains_of_one_site_are_asked_about_once(self):
        daemon = self.daemon()
        daemon._wait_for_reply = mock.Mock(return_value="yes")

        daemon.respond({"op": "approve_host", "host": "platform.openai.com"})
        answer = daemon.respond({"op": "approve_host", "host": "openai.com"})

        self.assertEqual(answer, {"approved": True})
        daemon._wait_for_reply.assert_called_once_with("confirm", "Connect to a website: openai.com")

    def test_sites_on_shared_hosting_are_asked_about_separately(self):
        daemon = self.daemon()
        daemon._wait_for_reply = mock.Mock(return_value="yes")

        daemon.respond({"op": "approve_host", "host": "someone.github.io"})
        daemon.respond({"op": "approve_host", "host": "attacker.github.io"})

        self.assertEqual(daemon._wait_for_reply.call_count, 2)

    def test_a_refused_website_is_not_remembered_in_later_sessions(self):
        first = self.daemon()
        first._wait_for_reply = mock.Mock(return_value="no")
        first.respond({"op": "approve_host", "host": "tracker.example"})
        later = self.daemon()
        later._wait_for_reply = mock.Mock(return_value="yes")

        later.respond({"op": "approve_host", "host": "tracker.example"})

        later._wait_for_reply.assert_called_once()

    def test_a_website_is_asked_about_only_once(self):
        daemon = self.daemon()
        daemon._wait_for_reply = mock.Mock(return_value="yes")

        first = daemon.respond({"op": "approve_host", "host": "www.amazon.it"})
        second = daemon.respond({"op": "approve_host", "host": "www.amazon.it"})

        self.assertEqual((first, second), ({"approved": True}, {"approved": True}))
        daemon._wait_for_reply.assert_called_once_with("confirm", "Connect to a website: amazon.it")

    def test_a_refused_website_is_not_asked_again_until_the_user_speaks(self):
        daemon = self.daemon()
        daemon._wait_for_reply = mock.Mock(return_value="no")

        refused = daemon.respond({"op": "approve_host", "host": "tracker.example"})
        daemon.respond({"op": "approve_host", "host": "tracker.example"})
        asked_before = daemon._wait_for_reply.call_count
        daemon.on_utterance("actually, go ahead")
        daemon.respond({"op": "approve_host", "host": "tracker.example"})

        self.assertEqual(refused, {"approved": False})
        self.assertEqual(asked_before, 1)
        self.assertEqual(daemon._wait_for_reply.call_count, 2)


class InterruptTest(unittest.TestCase):
    def test_speaking_while_working_interrupts_and_hands_over_the_new_words(self):
        daemon = busy_daemon("open the browser")

        daemon.on_utterance("open firefox instead")

        self.assertEqual(daemon.agent.calls[0], ("stop",))
        sent = daemon.agent.calls[1][1]
        self.assertIn("open the browser", sent)
        self.assertIn("open firefox instead", sent)
        self.assertTrue(daemon.busy)


class LaunchingDesktop(FakeDesktop):
    def __init__(self):
        self.launched = []

    def launch(self, command):
        self.launched.append(command)


class InstantCommandTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.catalog = Path(self.temp.name) / "apps.md"
        self.catalog.write_text("# Installed apps\n\n- Spotify [spotify]: Music\n")
        self.daemon = busy_daemon("")
        self.daemon.busy = False
        self.daemon.config = {"language": "cs"}
        self.daemon.desktop = LaunchingDesktop()

    def tearDown(self):
        self.temp.cleanup()

    def test_a_simple_command_runs_at_once_without_the_agent(self):
        with mock.patch("daemon.omadive.APPS_PATH", self.catalog):
            self.daemon.on_utterance("Otevři Spotify")

        self.assertEqual(self.daemon.desktop.launched, ["gtk-launch spotify"])
        self.assertEqual(self.daemon.agent.calls, [])
        self.assertFalse(self.daemon.busy)

    def test_a_command_it_cannot_resolve_goes_to_the_agent(self):
        with mock.patch("daemon.omadive.APPS_PATH", self.catalog):
            self.daemon.on_utterance("Otevři poslední e-mail od Anny")

        self.assertEqual(self.daemon.desktop.launched, [])
        self.assertEqual(self.daemon.agent.calls[0][0], "send")


class RunNow:
    def __init__(self, delay, function):
        self.function = function

    def start(self):
        self.function()


class ContextBudgetTest(unittest.TestCase):
    def test_a_finished_action_over_the_budget_continues_the_task_in_a_fresh_session(self):
        daemon = busy_daemon("play solitaire")
        daemon.on_agent_event({"type": "action", "tool": "click", "input": {"x": 66, "y": 273}})
        daemon.on_agent_event({"type": "context", "tokens": CONTEXT_BUDGET + 1})

        with mock.patch("daemon.omadive.threading.Timer", RunNow):
            daemon.respond({"op": "inbox"})

        self.assertEqual(daemon.agent.calls[0], ("reset",))
        sent = daemon.agent.calls[1][1]
        self.assertIn("play solitaire", sent)
        self.assertIn("click", sent)

    def test_a_finished_action_under_the_budget_keeps_the_session(self):
        daemon = busy_daemon("play solitaire")
        daemon.on_agent_event({"type": "context", "tokens": CONTEXT_BUDGET - 1})

        with mock.patch("daemon.omadive.threading.Timer", RunNow):
            daemon.respond({"op": "inbox"})

        self.assertEqual(daemon.agent.calls, [])

    def test_a_new_request_over_the_budget_starts_fresh_but_knows_the_last_answer(self):
        daemon = busy_daemon("find a pink blanket")
        daemon.busy = False
        daemon.on_agent_event({"type": "action", "tool": "tell_user", "input": {"message": "Best pick: SEEGU blanket"}})
        daemon.on_agent_event({"type": "context", "tokens": CONTEXT_BUDGET + 1})

        daemon.on_utterance("open the best one")

        self.assertEqual(daemon.agent.calls[0], ("reset",))
        sent = daemon.agent.calls[1][1]
        self.assertIn("find a pink blanket", sent)
        self.assertIn("Best pick: SEEGU blanket", sent)
        self.assertIn("open the best one", sent)


class DrawingTest(unittest.TestCase):
    def test_a_drawing_is_passed_to_the_orb(self):
        daemon = busy_daemon("where is export")
        marks = [{"x": 20, "y": 40, "width": 200, "height": 60, "label": "Export"}]

        daemon.respond({"op": "draw", "monitor": "eDP-2", "marks": marks})

        self.assertIn({"type": "draw", "monitor": "eDP-2", "marks": marks}, daemon.sent)

    def test_acting_on_the_screen_clears_the_drawing(self):
        daemon = busy_daemon("click export")

        daemon.on_agent_event({"type": "action", "tool": "click", "input": {"x": 1, "y": 2}})

        self.assertIn({"type": "draw", "monitor": "", "marks": []}, daemon.sent)


class VoiceLevelTest(unittest.TestCase):
    def test_the_voice_level_is_passed_to_the_orb(self):
        daemon = busy_daemon("")

        daemon.on_listener_event(("level", 0.42))

        self.assertIn({"type": "level", "value": 0.42}, daemon.sent)


class FakeJobs:
    def __init__(self):
        self.started = []

    def start(self, command, label="", sandboxed=False):
        self.started.append((command, label, sandboxed))
        return 7

    def status(self, job_id):
        return f"job {job_id}: running"

    def running(self):
        return [{"id": 7, "program": "ffmpeg", "label": "trim", "started": 100.0}]


class BackgroundJobsTest(unittest.TestCase):
    def test_starting_a_job_shows_it_on_the_orb(self):
        daemon = busy_daemon("trim the video")
        daemon.jobs = FakeJobs()

        answer = daemon.respond({"op": "start_job", "command": "ffmpeg -i a b", "label": "trim", "sandboxed": True})

        self.assertEqual(answer, {"id": 7})
        self.assertEqual(daemon.jobs.started, [("ffmpeg -i a b", "trim", True)])
        self.assertIn({"type": "jobs", "jobs": [{"id": 7, "program": "ffmpeg", "label": "trim", "started": 100.0}]}, daemon.sent)

    def test_job_status_is_answered_by_the_daemon(self):
        daemon = busy_daemon("trim the video")
        daemon.jobs = FakeJobs()

        self.assertEqual(daemon.respond({"op": "job_status", "id": 7}), {"status": "job 7: running"})

    def test_a_finished_job_updates_the_orb_and_tells_the_agent(self):
        daemon = busy_daemon("trim the video")
        daemon.jobs = FakeJobs()

        daemon.on_job_done({"id": 7, "command": "ffmpeg -i a b", "code": 0, "output": "done"})

        self.assertEqual(daemon.sent[0]["type"], "jobs")
        self.assertIn("job 7", daemon.notices[0])


class ConversationAcrossFreshSessionsTest(unittest.TestCase):
    def over_budget(self, daemon):
        daemon.on_agent_event({"type": "context", "tokens": CONTEXT_BUDGET + 1})

    def test_a_fresh_session_for_a_new_request_gets_the_conversation_so_far(self):
        daemon = busy_daemon("")
        daemon.busy = False
        daemon.on_utterance("add an interesting effect")
        daemon.on_agent_event({"type": "action", "tool": "tell_user", "input": {"message": "Added a slow zoom"}})
        daemon.busy = False
        daemon.on_utterance("record five seconds of the screen")
        daemon.on_agent_event({"type": "say", "text": "Saved as screen_004133.mp4"})
        daemon.busy = False
        self.over_budget(daemon)

        daemon.on_utterance("apply that effect to it")

        sent = daemon.agent.calls[-1][1]
        self.assertIn("add an interesting effect", sent)
        self.assertIn("Added a slow zoom", sent)
        self.assertIn("record five seconds of the screen", sent)
        self.assertIn("Saved as screen_004133.mp4", sent)

    def test_a_fresh_session_in_the_middle_of_a_task_gets_the_conversation_so_far(self):
        daemon = busy_daemon("")
        daemon.busy = False
        daemon.on_utterance("add an interesting effect")
        daemon.on_agent_event({"type": "action", "tool": "tell_user", "input": {"message": "Added a slow zoom"}})
        self.over_budget(daemon)

        with mock.patch("daemon.omadive.threading.Timer", RunNow):
            daemon.respond({"op": "inbox"})

        sent = daemon.agent.calls[-1][1]
        self.assertIn("Added a slow zoom", sent)

    def test_a_fresh_session_sees_notes_saved_during_this_run(self):
        daemon = busy_daemon("")
        daemon.busy = False
        self.over_budget(daemon)
        daemon.memory.prompt = "- Video effect: slow zoom"

        daemon.on_utterance("apply that effect")

        self.assertIn("Instructions", daemon.agent.system_prompt)
        self.assertIn("- Video effect: slow zoom", daemon.agent.system_prompt)


class TranscriptCleanupTest(unittest.TestCase):
    OLD = "0b8f2d3e-1111-4222-8333-944455556666"
    CURRENT = "51cffa88-0924-4314-b8fd-085e885e5b7e"

    def test_sessions_from_earlier_runs_are_removed_and_everything_else_kept(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            for name in (f"{self.OLD}.jsonl", self.OLD, "notes.md"):
                path = folder / name
                path.mkdir() if name == self.OLD else path.write_text("{}")
                os.utime(path, (1000, 1000))
            (folder / f"{self.CURRENT}.jsonl").write_text("{}")

            remove_older_transcripts(folder, 2000)

            self.assertEqual(sorted(path.name for path in folder.iterdir()), [f"{self.CURRENT}.jsonl", "notes.md"])


class ContextGrowthTest(unittest.TestCase):
    def test_the_budget_counts_only_what_the_session_added_after_it_started(self):
        daemon = busy_daemon("play solitaire")
        daemon.busy = False
        daemon.context_start = None
        daemon.on_agent_event({"type": "context", "tokens": 30000})
        daemon.on_agent_event({"type": "context", "tokens": 30000 + CONTEXT_BUDGET - 1})

        daemon.on_utterance("next move")

        self.assertNotIn(("reset",), daemon.agent.calls)

    def test_a_fresh_session_measures_its_own_start_again(self):
        daemon = busy_daemon("play solitaire")
        daemon.busy = False
        daemon.on_agent_event({"type": "context", "tokens": CONTEXT_BUDGET + 1})
        daemon.on_utterance("next move")
        daemon.busy = False

        daemon.on_agent_event({"type": "context", "tokens": 20000})
        daemon.on_agent_event({"type": "context", "tokens": 20000 + CONTEXT_BUDGET - 1})
        daemon.on_utterance("and the next one")

        self.assertEqual(daemon.agent.calls.count(("reset",)), 1)


class ActionStatusTest(unittest.TestCase):
    def test_each_action_is_described_in_a_few_words(self):
        strings = Strings("en")
        cases = [
            ("run_command", {"command": "cd ~/Videos && ffmpeg -i a.mp4 b.mp4"}, "Running ffmpeg"),
            ("launch_app", {"command": "omacut ~/Videos/a.mp4"}, "Opening omacut"),
            ("do_actions", {"steps": []}, "Using Firefox"),
            ("type_text", {"text": "hi"}, "Typing in Firefox"),
            ("wait_for_change", {}, "Waiting"),
            ("write_file", {"path": "/home/simon/talk/slides.html"}, "Writing slides.html"),
            ("list_apps", {}, "Finding apps"),
        ]
        for tool, arguments, status in cases:
            self.assertEqual(action_status(strings, tool, arguments, "Firefox"), status, tool)

    def test_input_without_a_known_app_still_says_what_happens(self):
        self.assertEqual(action_status(Strings("en"), "click", {}, ""), "Working")

    def test_messages_to_the_user_are_not_a_status(self):
        self.assertIsNone(action_status(Strings("en"), "tell_user", {"message": "Done"}))


class TaskProgressTest(unittest.TestCase):
    def test_a_new_request_is_shown_as_the_task(self):
        daemon = busy_daemon("")
        daemon.busy = False

        daemon.on_utterance("add a slow zoom")

        self.assertIn({"type": "task", "text": "add a slow zoom"}, daemon.sent)

    def test_every_action_updates_the_status(self):
        daemon = busy_daemon("add a slow zoom")

        daemon.on_agent_event({"type": "action", "tool": "run_command", "input": {"command": "ffmpeg -i a b"}})

        self.assertIn({"type": "status", "text": "Running ffmpeg"}, daemon.sent)


class SoundTest(unittest.TestCase):
    def setUp(self):
        self.state = tempfile.TemporaryDirectory()
        self.daemon = busy_daemon("open kdenlive")
        self.daemon.config = {"language": "en", "backend": "codex", "model": "gpt-6.1-terra", "effort": "low", "sound": "on"}
        self.daemon.agent.set_effort = lambda effort: None
        self.daemon.ask_lock = threading.Lock()
        self.played = []
        patches = [
            mock.patch("daemon.omadive.STATE_DIR", Path(self.state.name)),
            mock.patch("daemon.omadive.REPLY_TIMEOUT_SECONDS", 0),
            mock.patch("daemon.omadive.os.path.exists", return_value=True),
            mock.patch("daemon.omadive.subprocess.Popen", side_effect=lambda command, **options: self.played.append(command[-1])),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def tearDown(self):
        self.state.cleanup()

    def test_finishing_a_task_plays_nothing(self):
        self.daemon.on_agent_event({"type": "done"})

        self.assertEqual(self.played, [])

    def test_a_question_plays_the_attention_chime(self):
        self.daemon.respond({"op": "ask", "question": "Which video?"})

        self.assertEqual(self.played, [ATTENTION_SOUND])

    def test_muted_sound_plays_nothing(self):
        self.daemon.config["sound"] = "off"

        self.daemon.respond({"op": "ask", "question": "Which video?"})

        self.assertEqual(self.played, [])


class SpeechServerTest(unittest.TestCase):
    def test_the_speech_server_is_started_from_a_thread_that_outlives_it(self):
        daemon = busy_daemon("")
        daemon.muted = True
        daemon.config = {"language": "en", "whisper_model": "/models/small.bin"}
        daemon.speech = queue.Queue()
        started = threading.Event()
        starters = []
        daemon.whisper = mock.Mock(start=lambda: (starters.append(threading.current_thread()), started.set()))

        with mock.patch("daemon.omadive.find", return_value=True), mock.patch("daemon.omadive.os.path.exists", return_value=True):
            threading.Thread(target=daemon._start_listening, daemon=True).start()
            started.wait(5)
            time.sleep(0.2)

        self.assertTrue(starters[0].is_alive())


class PointerAccessHintTest(unittest.TestCase):
    def test_without_access_to_the_virtual_mouse_it_says_how_to_allow_clicking(self):
        daemon = busy_daemon("")

        with mock.patch("daemon.omadive.pointer_allowed", return_value=False):
            daemon.hint_pointer_access()

        self.assertEqual(daemon.sent, [{"type": "tell", "text": Strings("en").t("daemon.needsPointer")}])

    def test_with_access_it_says_nothing(self):
        daemon = busy_daemon("")

        with mock.patch("daemon.omadive.pointer_allowed", return_value=True):
            daemon.hint_pointer_access()

        self.assertEqual(daemon.sent, [])

    def test_a_failed_click_shows_how_to_allow_clicking(self):
        daemon = busy_daemon("click the button")

        daemon.respond({"op": "pointer_unavailable"})

        self.assertEqual(daemon.sent, [{"type": "tell", "text": Strings("en").t("daemon.needsPointer")}])
