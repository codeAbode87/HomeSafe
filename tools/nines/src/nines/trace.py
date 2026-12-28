"""The trace: what a run did, one JSON object per line. Coverage is computed from traces and nothing else, so any
runner that writes these events (nines' own, or an app's in-process tests replaying a plan) counts.

Events of one walk, in order:

  walk_start  scene, walk, contexts
  arrive      node (None: no node recognised the screen), via ("start", an edge id, or "perturb:<name>"),
              fingerprint, activity, params {name: class or None}, assumed [param names taken from `when`, not seen],
              ok, failures [text]
  edge        edge, src, dst (expected), node (where it actually led), ok, failures
  perturb     node (where it was applied), perturb, ok, failures, lenient (true when the applied phase was lenient)
  finding     rule, detail, node, fingerprint, bundle (a folder with the screen and its tree)
  walk_end    status: passed | failed | blocked | crashed, failures, steps_run, steps_total

An `edge` or `perturb` event is followed by the `arrive` it caused. `blocked` is a walk that could not go on through
no fault of the app (a guard that did not hold once the screen was seen): what it had not reached stays uncovered.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable, Iterator

KINDS = ("walk_start", "arrive", "edge", "perturb", "finding", "walk_end")
STATUSES = ("passed", "failed", "blocked", "crashed")


@dataclass
class Event:
    kind: str
    scene: str = ""
    walk: str = ""
    seq: int = 0
    t: float = 0.0
    contexts: dict | None = None
    node: str | None = None
    via: str | None = None
    fingerprint: str | None = None
    activity: str | None = None
    params: dict | None = None
    assumed: list | None = None
    ok: bool | None = None
    failures: list | None = None
    edge: str | None = None
    src: str | None = None
    dst: str | None = None
    perturb: str | None = None
    lenient: bool | None = None  # a `perturb` made under the reduced rules (only set when true)
    rule: str | None = None
    detail: str | None = None
    bundle: str | None = None
    status: str | None = None
    steps_run: int | None = None
    steps_total: int | None = None
    ms: int | None = None
    source: str | None = None  # who wrote it: "nines", or an external runner's name

    def to_json(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v is not None and not (k in ("scene", "walk") and v == "")
                and not (k in ("seq", "t") and not v)}

    @staticmethod
    def from_json(d: dict) -> "Event":
        known = Event.__dataclass_fields__
        return Event(**{k: v for k, v in d.items() if k in known})


class TraceWriter:
    """Appends events to a .jsonl file, flushing each, so a run that dies leaves what it did."""

    def __init__(self, path: str, source: str = "nines"):
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.path = path
        self.source = source
        self._f = open(path, "a")
        self._seq = 0

    def write(self, event: Event) -> Event:
        self._seq += 1
        event.seq = event.seq or self._seq
        event.t = event.t or round(time.time(), 3)
        event.source = event.source or self.source
        self._f.write(json.dumps(event.to_json(), sort_keys=True) + "\n")
        self._f.flush()
        return event

    def close(self):
        self._f.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def read_trace(path: str) -> Iterator[Event]:
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line:
                yield Event.from_json(json.loads(line))


def read_traces(paths: Iterable[str]) -> list[Event]:
    """Every event of the files (a folder means every *.jsonl in it, sorted), in file then line order."""
    out: list[Event] = []
    for p in paths:
        if os.path.isdir(p):
            for name in sorted(os.listdir(p)):
                if name.endswith(".jsonl"):
                    out.extend(read_trace(os.path.join(p, name)))
        else:
            out.extend(read_trace(p))
    return out


def walks(events: Iterable[Event]) -> Iterator[tuple[Event, list[Event]]]:
    """Groups events into walks: (the walk_start, every event after it up to and including its walk_end). Events of
    different walks may interleave in one file (parallel workers); they are told apart by scene and walk."""
    open_: dict[tuple[str, str], tuple[Event, list[Event]]] = {}
    order: list[tuple[str, str]] = []
    done: list[tuple[Event, list[Event]]] = []
    for e in events:
        key = (e.scene, e.walk)
        if e.kind == "walk_start":
            if key in open_:
                done.append(open_.pop(key))
                order.remove(key)
            open_[key] = (e, [])
            order.append(key)
        elif key in open_:
            open_[key][1].append(e)
            if e.kind == "walk_end":
                done.append(open_.pop(key))
                order.remove(key)
    return iter(done + [open_[k] for k in order])
