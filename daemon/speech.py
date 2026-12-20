import ctypes
import json
import signal
import socket
import subprocess
import time
import urllib.request
import uuid

LIBC = ctypes.CDLL(None, use_errno=True)
PR_SET_PDEATHSIG = 1


def exit_with_parent():
    LIBC.prctl(PR_SET_PDEATHSIG, signal.SIGTERM)


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def multipart_body(fields, file_field, file_path):
    boundary = uuid.uuid4().hex
    parts = []
    for name, value in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    with open(file_path, "rb") as audio:
        data = audio.read()
    parts.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; filename="speech.wav"\r\n'
        f"Content-Type: audio/wav\r\n\r\n".encode() + data + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    return boundary, b"".join(parts)


class Whisper:
    def __init__(self, model_path, language, prompt):
        self.model_path = model_path
        self.language = language
        self.prompt = prompt
        self.port = None
        self.process = None

    def start(self):
        if self.process and self.process.poll() is None:
            return
        self.port = free_port()
        self.process = subprocess.Popen(
            ["whisper-server", "-m", self.model_path, "--host", "127.0.0.1", "--port", str(self.port), "-l", self.language, "--prompt", self.prompt],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            preexec_fn=exit_with_parent,
        )

    def _wait_ready(self, timeout=60):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError("whisper-server exited, check the model path")
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=0.5):
                    return
            except OSError:
                time.sleep(0.2)
        raise RuntimeError("whisper-server did not start in time")

    def transcribe(self, wav_path):
        self.start()
        self._wait_ready()
        boundary, body = multipart_body({"response_format": "json", "temperature": "0.0"}, "file", wav_path)
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/inference",
            data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        with urllib.request.urlopen(request, timeout=120) as response:
            return json.loads(response.read()).get("text", "").strip()

    def close(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
