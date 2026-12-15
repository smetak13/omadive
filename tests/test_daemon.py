import threading
import unittest

from daemon.omadive import Daemon, higher_effort, is_close_command, is_stop_command, job_notice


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
