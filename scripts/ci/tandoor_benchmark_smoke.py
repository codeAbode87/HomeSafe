"""Check Nines' single optimized admin walk before accepting a smoke run."""
import json
from pathlib import Path
import socket
import sys
import time


def require(condition):
    if not condition:
        raise ValueError("invalid optimized smoke evidence")


def verify(trace):
    # Nines appends to this file. Accept only the complete, serial J1 walk.
    require(trace.resolve(strict=True) == trace and trace.is_file() and trace.stat().st_size <= 1048576)
    events = [json.loads(line) for line in trace.read_bytes().splitlines()]
    start, home, *steps, end = events
    require(start["kind"] == "walk_start" and start["contexts"] == {
        "data": "household", "relay": "off", "role": "admin", "window": "phone"})
    for index, event in enumerate(events, 1):
        require(event["source"] == "nines" and event["seq"] == index
                and event["walk"] == start["walk"] and event["scene"] == start["scene"]
                and not event.get("failures"))
    require(home["kind"] == "arrive" and home["node"] == "home" and home["via"] == "start"
            and home["ok"] is True and len(steps) % 2 == 0)
    seen = {"home"}
    node = "home"
    for edge, arrival in zip(steps[::2], steps[1::2]):
        require(edge["kind"] == "edge" and edge["ok"] is True and edge["src"] == node
                and arrival["kind"] == "arrive" and arrival["ok"] is True
                and arrival["via"] == edge["edge"] and arrival["node"] == edge["node"] == edge["dst"])
        node = arrival["node"]
        seen.add(node)
    require({"moments", "settings", "quick_switcher"} <= seen)
    require(end["kind"] == "walk_end" and end["status"] == "passed"
            and end["steps_run"] == end["steps_total"] == len(steps) // 2)


def wait_for_port():
    # Nines accepts any TCP listener as ready. Require the previous service to
    # release the port before the next scene or the persistent launch server.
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
    if len(sys.argv) > 1:
        verify(Path.cwd() / "build/nines/smoke/trace.jsonl")
    wait_for_port()
