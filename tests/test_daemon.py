import threading
import unittest
from unittest import mock

from daemon.strings import Strings

from daemon.omadive import CONTEXT_BUDGET, Daemon, higher_effort, is_close_command, is_stop_command, job_notice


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

    def reset(self):
        self.calls.append(("reset",))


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
    daemon.recent_actions = []
    daemon.last_told = ""
    daemon.agent = FakeAgent()
    daemon.desktop = FakeDesktop()
    daemon.sent = []
    daemon.send = daemon.sent.append
    return daemon


class InterruptTest(unittest.TestCase):
    def test_speaking_while_working_interrupts_and_hands_over_the_new_words(self):
        daemon = busy_daemon("open the browser")

        daemon.on_utterance("open firefox instead")

        self.assertEqual(daemon.agent.calls[0], ("stop",))
        sent = daemon.agent.calls[1][1]
        self.assertIn("open the browser", sent)
        self.assertIn("open firefox instead", sent)
        self.assertTrue(daemon.busy)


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


class FakeListener:
    def start(self):
        pass


class ListeningHintTest(unittest.TestCase):
    def test_turning_the_microphone_on_shows_a_short_listening_hint(self):
        daemon = busy_daemon("")
        daemon.strings = Strings("cs")
        daemon.listener = FakeListener()
        daemon.ready_to_listen = True

        daemon.set_muted(False)

        self.assertIn({"type": "hint", "text": "Poslouchám…"}, daemon.sent)


class VoiceLevelTest(unittest.TestCase):
    def test_the_voice_level_is_passed_to_the_orb(self):
        daemon = busy_daemon("")

        daemon.on_listener_event(("level", 0.42))

        self.assertIn({"type": "level", "value": 0.42}, daemon.sent)
