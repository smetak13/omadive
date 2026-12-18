import ipaddress
import os
import re
import selectors
import socket
import socketserver
import threading
import time
from urllib.parse import urlsplit

SOCKET_NAME = "proxy.sock"
ALLOWED_PORTS = {80, 443}
MAX_HEAD_BYTES = 65536
MAX_CONNECTIONS = 64
HEAD_TIMEOUT_SECONDS = 15
IDLE_TIMEOUT_SECONDS = 300
CONNECT_TIMEOUT_SECONDS = 15
HOST = re.compile(r"[a-z0-9.-]+|[0-9a-f:.]+")


def is_public(address):
    return ipaddress.ip_address(address).is_global


def relay_both_ways(first, second):
    peers = {first: second, second: first}
    with selectors.DefaultSelector() as selector:
        for connection in peers:
            connection.settimeout(IDLE_TIMEOUT_SECONDS)
            selector.register(connection, selectors.EVENT_READ)
        while selector.get_map():
            events = selector.select(IDLE_TIMEOUT_SECONDS)
            if not events:
                return
            for key, _ in events:
                source, target = key.fileobj, peers[key.fileobj]
                try:
                    chunk = source.recv(65536)
                    if chunk:
                        target.sendall(chunk)
                        continue
                    selector.unregister(source)
                    target.shutdown(socket.SHUT_WR)
                except OSError:
                    return


def read_head(connection):
    deadline = time.monotonic() + HEAD_TIMEOUT_SECONDS
    head = b""
    while b"\r\n\r\n" not in head:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or len(head) > MAX_HEAD_BYTES:
            return None, b""
        connection.settimeout(remaining)
        try:
            chunk = connection.recv(4096)
        except OSError:
            return None, b""
        if not chunk:
            return None, b""
        head += chunk
    end = head.index(b"\r\n\r\n") + 4
    return head[:end], head[end:]


def destination(request_line):
    parts = request_line.split(" ")
    if len(parts) != 3:
        return None
    method, target, _ = parts
    if method == "CONNECT":
        url = urlsplit("//" + target)
    elif target.startswith("http://"):
        url = urlsplit(target)
    else:
        return None
    try:
        port = url.port or (None if method == "CONNECT" else 80)
    except ValueError:
        return None
    if not url.hostname or not port or not HOST.fullmatch(url.hostname):
        return None
    return url.hostname, port


class _Handler(socketserver.BaseRequestHandler):
    def handle(self):
        head, rest = read_head(self.request)
        if not head:
            return
        target = destination(head.split(b"\r\n", 1)[0].decode("latin-1"))
        if not target:
            self.request.sendall(b"HTTP/1.1 400 Bad Request\r\n\r\n")
            return
        host, port = target
        upstream = self.server.open(host, port)
        if upstream is None:
            self.request.sendall(b"HTTP/1.1 403 Forbidden\r\n\r\n")
            return
        with upstream:
            if head.startswith(b"CONNECT "):
                self.request.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            else:
                upstream.sendall(head)
            if rest:
                upstream.sendall(rest)
            relay_both_ways(self.request, upstream)


class _Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        super().process_request(request, client_address)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def open(self, host, port):
        if port not in ALLOWED_PORTS:
            return None
        try:
            addresses = {info[4][0] for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
        except OSError:
            return None
        if not addresses or not all(is_public(address) for address in addresses):
            return None
        if not self.approve(host):
            return None
        try:
            upstream = socket.create_connection((sorted(addresses)[0], port), timeout=CONNECT_TIMEOUT_SECONDS)
        except OSError:
            return None
        upstream.settimeout(None)
        return upstream


class EgressProxy:
    def __init__(self, path, approve):
        if os.path.exists(path):
            os.remove(path)
        self.server = _Server(path, _Handler)
        self.server.approve = approve
        self.server.slots = threading.BoundedSemaphore(MAX_CONNECTIONS)
        self.path = path

    def start(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        if os.path.exists(self.path):
            os.remove(self.path)
