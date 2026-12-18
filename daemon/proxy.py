import ipaddress
import os
import re
import socket
import socketserver
import threading
from urllib.parse import urlsplit

SOCKET_NAME = "proxy.sock"
ALLOWED_PORTS = {80, 443}
MAX_HEAD_BYTES = 65536
CONNECT_TIMEOUT_SECONDS = 15
HOST = re.compile(r"[a-z0-9.-]+|[0-9a-f:.]+")


def is_public(address):
    return ipaddress.ip_address(address).is_global


def relay(source, target):
    try:
        while chunk := source.recv(65536):
            target.sendall(chunk)
    except OSError:
        pass
    finally:
        try:
            target.shutdown(socket.SHUT_WR)
        except OSError:
            pass


def relay_both_ways(first, second):
    other_way = threading.Thread(target=relay, args=(second, first), daemon=True)
    other_way.start()
    relay(first, second)
    other_way.join()


def read_head(connection):
    head = b""
    while b"\r\n\r\n" not in head:
        chunk = connection.recv(4096)
        if not chunk or len(head) > MAX_HEAD_BYTES:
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
        target = destination(head.split(b"\r\n", 1)[0].decode("latin-1")) if head else None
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
        self.path = path

    def start(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        if os.path.exists(self.path):
            os.remove(self.path)
