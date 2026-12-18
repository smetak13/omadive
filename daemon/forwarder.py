import os
import socket
import subprocess
import sys
import threading

from daemon.proxy import relay_both_ways

PROXY_PORT = 3128


def forward(listener, proxy_path):
    while True:
        client, _ = listener.accept()
        threading.Thread(target=tunnel, args=(client, proxy_path), daemon=True).start()


def tunnel(client, proxy_path):
    with client, socket.socket(socket.AF_UNIX) as proxy:
        try:
            proxy.connect(proxy_path)
        except OSError:
            return
        relay_both_ways(client, proxy)


def main():
    proxy_path, *command = sys.argv[1:]
    listener = socket.create_server(("127.0.0.1", PROXY_PORT))
    threading.Thread(target=forward, args=(listener, proxy_path), daemon=True).start()
    environment = {name: value for name, value in os.environ.items() if name != "PYTHONPATH"}
    sys.exit(subprocess.run(command, env=environment).returncode)


if __name__ == "__main__":
    main()
