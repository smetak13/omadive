import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from daemon.forwarder import forward


class ForwarderTest(unittest.TestCase):
    def test_connections_beyond_the_limit_are_closed_at_once(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        proxy_path = str(Path(directory.name) / "proxy.sock")
        proxy = socket.socket(socket.AF_UNIX)
        proxy.bind(proxy_path)
        proxy.listen()
        self.addCleanup(proxy.close)
        listener = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(listener.close)
        port = listener.getsockname()[1]

        with mock.patch("daemon.forwarder.MAX_CONNECTIONS", 2):
            threading.Thread(target=forward, args=(listener, proxy_path), daemon=True).start()
            stalled = [socket.create_connection(("127.0.0.1", port)) for _ in range(2)]
            for connection in stalled:
                self.addCleanup(connection.close)
            time.sleep(0.2)

            with socket.create_connection(("127.0.0.1", port)) as extra:
                extra.settimeout(5)

                self.assertEqual(extra.recv(100), b"")
