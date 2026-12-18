import http.server
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from daemon.proxy import EgressProxy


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
