import threading
import unittest

from daemon.jobs import Jobs, program_name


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

    def test_running_jobs_are_listed_with_program_and_label_until_they_finish(self):
        job_id = self.jobs.start("cd /tmp && sleep 0.3", label="trim and export")

        running = self.jobs.running()
        self.done.wait(5)

        self.assertEqual([(job["id"], job["program"], job["label"]) for job in running], [(job_id, "sleep", "trim and export")])
        self.assertIsInstance(running[0]["started"], float)
        self.assertEqual(self.jobs.running(), [])

    def test_unknown_job_is_an_error(self):
        with self.assertRaises(KeyError):
            self.jobs.status(99)


class ProgramNameTest(unittest.TestCase):
    def test_names_the_program_that_does_the_work(self):
        cases = {
            "ffmpeg -i a.mp4 b.mp4": "ffmpeg",
            "cd ~/Videos && ffmpeg -i a.mp4 b.mp4": "ffmpeg",
            "nice -n 10 /usr/bin/yt-dlp https://example.com": "yt-dlp",
            "FOO=1 python3 render.py": "python3",
            "sudo pacman -Syu": "pacman",
        }
        for command, program in cases.items():
            self.assertEqual(program_name(command), program, command)


if __name__ == "__main__":
    unittest.main()
