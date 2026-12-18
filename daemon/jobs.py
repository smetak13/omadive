import itertools
import os
import re
import shlex
import subprocess
import tempfile
import threading
import time

from daemon.sandbox import sandbox_argv

OUTPUT_TAIL_CHARS = 4000
SEGMENT_SEPARATOR = re.compile(r"&&|\|\||;|\|")
WRAPPERS = {"sudo", "nice", "ionice", "env", "nohup", "time", "exec", "timeout"}
SETUP = {"cd", "export", "source", "."}


def program_name(command):
    for segment in SEGMENT_SEPARATOR.split(command):
        try:
            words = shlex.split(segment)
        except ValueError:
            words = segment.split()
        words = [word for word in words if not re.fullmatch(r"\w+=.*", word)]
        while words and (words[0] in WRAPPERS or words[0].startswith("-") or words[0].isdigit()):
            words = words[1:]
        if words and words[0] not in SETUP:
            return os.path.basename(words[0])
    return command.split()[0] if command.split() else ""


class Jobs:
    def __init__(self, notify, proxy=None):
        self.notify = notify
        self.proxy = proxy
        self.jobs = {}
        self.ids = itertools.count(1)
        self.lock = threading.Lock()

    def start(self, command, label="", sandboxed=False):
        output = tempfile.TemporaryFile()
        argv = sandbox_argv(command, self.proxy) if sandboxed else ["bash", "-lc", command]
        process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
        with self.lock:
            job_id = next(self.ids)
            self.jobs[job_id] = {
                "command": command, "process": process, "output": output, "finished": False,
                "label": label, "program": program_name(command), "started": time.time(),
            }
        threading.Thread(target=self._wait, args=(job_id,), daemon=True).start()
        return job_id

    def _tail(self, job):
        with self.lock:
            job["output"].seek(0)
            return job["output"].read().decode(errors="replace")[-OUTPUT_TAIL_CHARS:]

    def _wait(self, job_id):
        job = self.jobs[job_id]
        code = job["process"].wait()
        with self.lock:
            job["finished"] = True
        self.notify({"id": job_id, "command": job["command"], "code": code, "output": self._tail(job)})

    def running(self):
        with self.lock:
            return [
                {"id": job_id, "program": job["program"], "label": job["label"], "started": job["started"]}
                for job_id, job in self.jobs.items() if not job["finished"]
            ]

    def status(self, job_id):
        job = self.jobs[job_id]
        code = job["process"].poll()
        state = "running" if code is None else f"finished with exit code {code}"
        return f"job {job_id} ({job['command']}): {state}\n{self._tail(job)}"
