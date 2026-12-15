import subprocess
import threading

from daemon.vad import FRAME_BYTES, RATE, Segmenter


class Listener:
    def __init__(self, on_event):
        self.on_event = on_event
        self.process = None

    @property
    def running(self):
        return self.process is not None and self.process.poll() is None

    def start(self):
        if self.running:
            return
        self.process = subprocess.Popen(
            ["pw-record", "--raw", "--rate", str(RATE), "--channels", "1", "--format", "s16", "-"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        threading.Thread(target=self._read, args=(self.process,), daemon=True).start()

    def _read(self, process):
        segmenter = Segmenter()
        while True:
            frame = process.stdout.read(FRAME_BYTES)
            if len(frame) < FRAME_BYTES:
                return
            for event in segmenter.feed(frame):
                self.on_event(event)

    def stop(self):
        process, self.process = self.process, None
        if process and process.poll() is None:
            process.terminate()
            process.wait(timeout=5)
