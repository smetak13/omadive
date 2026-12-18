import http.server
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from daemon.proxy import EgressProxy, relay_both_ways


class Website(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"hello from the website"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class EgressProxyTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.asked = []
        self.answer = True
        self.proxy = EgressProxy(str(Path(self.directory.name) / "proxy.sock"), self.approve)
        self.proxy.start()
        self.website = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Website)
        threading.Thread(target=self.website.serve_forever, daemon=True).start()
        self.port = self.website.server_address[1]

    def tearDown(self):
        self.website.shutdown()
        self.website.server_close()
        self.proxy.close()
        self.directory.cleanup()

    def approve(self, host):
        self.asked.append(host)
        return self.answer

    def send(self, request):
        with socket.socket(socket.AF_UNIX) as connection:
            connection.connect(self.proxy.path)
            connection.sendall(request)
            chunks = []
            while chunk := connection.recv(65536):
                chunks.append(chunk)
            return b"".join(chunks)

    def local_website_allowed(self):
        return mock.patch.multiple("daemon.proxy", ALLOWED_PORTS={80, 443, self.port}, is_public=lambda address: True)

    def test_an_approved_website_is_reached(self):
        with self.local_website_allowed():
            response = self.send(f"GET http://127.0.0.1:{self.port}/ HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n".encode())

        self.assertIn(b"hello from the website", response)
        self.assertEqual(self.asked, ["127.0.0.1"])

    def test_a_tunnel_to_an_approved_website_relays_both_ways(self):
        with self.local_website_allowed():
            response = self.send(
                f"CONNECT 127.0.0.1:{self.port} HTTP/1.1\r\n\r\n".encode()
                + b"GET / HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n"
            )

        self.assertTrue(response.startswith(b"HTTP/1.1 200"))
        self.assertIn(b"hello from the website", response)

    def test_a_refused_website_is_not_contacted(self):
        self.answer = False

        with self.local_website_allowed():
            response = self.send(f"CONNECT 127.0.0.1:{self.port} HTTP/1.1\r\n\r\n".encode())

        self.assertTrue(response.startswith(b"HTTP/1.1 403"))

    def test_local_addresses_are_refused_without_asking(self):
        response = self.send(f"CONNECT 127.0.0.1:443 HTTP/1.1\r\n\r\n".encode())

        self.assertTrue(response.startswith(b"HTTP/1.1 403"))
        self.assertEqual(self.asked, [])

    def test_ports_other_than_web_ports_are_refused_without_asking(self):
        response = self.send(b"CONNECT example.com:25 HTTP/1.1\r\n\r\n")

        self.assertTrue(response.startswith(b"HTTP/1.1 403"))
        self.assertEqual(self.asked, [])

    def test_a_malformed_request_is_refused(self):
        response = self.send(b"CONNECT not a host HTTP/1.1\r\n\r\n")

        self.assertTrue(response.startswith(b"HTTP/1.1 400"))
        self.assertEqual(self.asked, [])

    def test_a_client_that_never_sends_its_request_is_dropped(self):
        with mock.patch("daemon.proxy.HEAD_TIMEOUT_SECONDS", 0.2), socket.socket(socket.AF_UNIX) as stalled:
            stalled.connect(self.proxy.path)
            stalled.settimeout(5)

            self.assertEqual(stalled.recv(100), b"")

    def test_a_client_trickling_its_request_is_dropped_at_the_deadline(self):
        with mock.patch("daemon.proxy.HEAD_TIMEOUT_SECONDS", 0.5), socket.socket(socket.AF_UNIX) as slow:
            slow.connect(self.proxy.path)
            started = time.monotonic()
            try:
                while time.monotonic() - started < 3:
                    slow.sendall(b"G")
                    time.sleep(0.1)
            except OSError:
                pass

            self.assertLess(time.monotonic() - started, 2)

    def test_connections_beyond_the_limit_are_closed_at_once(self):
        with mock.patch("daemon.proxy.MAX_CONNECTIONS", 2):
            proxy = EgressProxy(str(Path(self.directory.name) / "limited.sock"), self.approve)
            proxy.start()
            self.addCleanup(proxy.close)
            stalled = [socket.socket(socket.AF_UNIX) for _ in range(2)]
            for connection in stalled:
                self.addCleanup(connection.close)
                connection.connect(proxy.path)
            time.sleep(0.2)

            with socket.socket(socket.AF_UNIX) as extra:
                extra.connect(proxy.path)
                extra.settimeout(5)

                self.assertEqual(extra.recv(100), b"")

    def test_an_idle_tunnel_is_closed(self):
        with self.local_website_allowed(), mock.patch("daemon.proxy.IDLE_TIMEOUT_SECONDS", 0.3), socket.socket(socket.AF_UNIX) as tunnel:
            tunnel.connect(self.proxy.path)
            tunnel.sendall(f"CONNECT 127.0.0.1:{self.port} HTTP/1.1\r\n\r\n".encode())
            tunnel.settimeout(5)
            established = tunnel.recv(100)

            self.assertTrue(established.startswith(b"HTTP/1.1 200"))
            self.assertEqual(tunnel.recv(100), b"")


class RelayTest(unittest.TestCase):
    def test_a_steady_one_way_transfer_is_not_cut_as_idle(self):
        client, client_end = socket.socketpair()
        upstream, upstream_end = socket.socketpair()
        received = []

        def download():
            for _ in range(6):
                upstream_end.sendall(b"chunk")
                time.sleep(0.1)
            upstream_end.close()

        def read():
            while data := client.recv(100):
                received.append(data)

        threads = [threading.Thread(target=download), threading.Thread(target=read)]
        for thread in threads:
            thread.start()
        with mock.patch("daemon.proxy.IDLE_TIMEOUT_SECONDS", 0.3):
            relay_both_ways(client_end, upstream)
        client_end.close()
        for thread in threads:
            thread.join(5)

        self.assertEqual(b"".join(received), b"chunk" * 6)
