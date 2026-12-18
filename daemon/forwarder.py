import os
import socket
import subprocess
import sys
import threading

from daemon.proxy import relay_both_ways

PROXY_PORT = 3128
MAX_CONNECTIONS = 64


def forward(listener, proxy_path):
    slots = threading.BoundedSemaphore(MAX_CONNECTIONS)
    while True:
        client, _ = listener.accept()
        if not slots.acquire(blocking=False):
            client.close()
            continue
        threading.Thread(target=tunnel, args=(client, proxy_path, slots), daemon=True).start()


def tunnel(client, proxy_path, slots):
    try:
        with client, socket.socket(socket.AF_UNIX) as proxy:
            proxy.connect(proxy_path)
            relay_both_ways(client, proxy)
    except OSError:
        pass
    finally:
        slots.release()


def main():
    proxy_path, *command = sys.argv[1:]
    listener = socket.create_server(("127.0.0.1", PROXY_PORT))
    threading.Thread(target=forward, args=(listener, proxy_path), daemon=True).start()
    environment = {name: value for name, value in os.environ.items() if name != "PYTHONPATH"}
    sys.exit(subprocess.run(command, env=environment).returncode)


if __name__ == "__main__":
    main()
