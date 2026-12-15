import json
import os
import socket
import socketserver
import threading


class HubClient:
    def __init__(self, path):
        self.path = path

    def request(self, payload):
        if not self.path:
            return {}
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                connection.connect(self.path)
                connection.sendall((json.dumps(payload) + "\n").encode())
                with connection.makefile("r") as reader:
                    return json.loads(reader.readline() or "{}")
        except OSError:
            return {}


class _Handler(socketserver.StreamRequestHandler):
    def handle(self):
        line = self.rfile.readline()
        if not line:
            return
        try:
            response = self.server.respond(json.loads(line))
        except Exception as error:
            response = {"error": str(error)}
        self.wfile.write((json.dumps(response) + "\n").encode())


class _Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


class HubServer:
    def __init__(self, path, respond):
        if os.path.exists(path):
            os.remove(path)
        self.server = _Server(path, _Handler)
        self.server.respond = respond
        self.path = path

    def start(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        if os.path.exists(self.path):
            os.remove(self.path)
