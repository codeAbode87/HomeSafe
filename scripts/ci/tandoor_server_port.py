"""Wait until the fake Frigate's port is free, so a leftover listener cannot stand in for the server."""
import socket
import time


def wait_for_port():
    deadline = time.monotonic() + 10
    while True:
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind(("127.0.0.1", 8971))
                probe.listen()
                return
            except OSError:
                if time.monotonic() >= deadline:
                    raise
        time.sleep(0.1)


if __name__ == "__main__":
    wait_for_port()
