import itertools
import subprocess
import tempfile
import threading

OUTPUT_TAIL_CHARS = 4000


class Jobs:
    def __init__(self, notify):
        self.notify = notify
        self.jobs = {}
        self.ids = itertools.count(1)
        self.lock = threading.Lock()

    def start(self, command):
        output = tempfile.TemporaryFile()
        process = subprocess.Popen(["bash", "-lc", command], stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
        with self.lock:
            job_id = next(self.ids)
            self.jobs[job_id] = {"command": command, "process": process, "output": output}
        threading.Thread(target=self._wait, args=(job_id,), daemon=True).start()
        return job_id

    def _tail(self, job):
        with self.lock:
            job["output"].seek(0)
            return job["output"].read().decode(errors="replace")[-OUTPUT_TAIL_CHARS:]

    def _wait(self, job_id):
        job = self.jobs[job_id]
        code = job["process"].wait()
        self.notify({"id": job_id, "command": job["command"], "code": code, "output": self._tail(job)})

    def status(self, job_id):
        job = self.jobs[job_id]
        code = job["process"].poll()
        state = "running" if code is None else f"finished with exit code {code}"
        return f"job {job_id} ({job['command']}): {state}\n{self._tail(job)}"
