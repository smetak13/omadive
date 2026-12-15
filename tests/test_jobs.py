import threading
import unittest

from daemon.jobs import Jobs


class JobsTest(unittest.TestCase):
    def setUp(self):
        self.finished = []
        self.done = threading.Event()

        def notify(job):
            self.finished.append(job)
            self.done.set()

        self.jobs = Jobs(notify)

    def test_a_job_runs_in_the_background_and_reports_when_done(self):
        job_id = self.jobs.start("sleep 0.2; echo rendered")

        self.assertIn("running", self.jobs.status(job_id))
        self.assertTrue(self.done.wait(5))
        self.assertEqual(self.finished[0]["id"], job_id)
        self.assertEqual(self.finished[0]["code"], 0)
        self.assertIn("rendered", self.finished[0]["output"])

    def test_status_of_a_finished_job_shows_exit_code_and_output(self):
        job_id = self.jobs.start("echo half; exit 3")
        self.done.wait(5)

        status = self.jobs.status(job_id)

        self.assertIn("exit code 3", status)
        self.assertIn("half", status)

    def test_unknown_job_is_an_error(self):
        with self.assertRaises(KeyError):
            self.jobs.status(99)


if __name__ == "__main__":
    unittest.main()
