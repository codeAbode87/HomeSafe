"""Draft a model from apksim's crawl, and say where a model and a crawl disagree.

A crawl is a map of what the app does; a model is what a person decided to test. The draft makes the first a
starting point for the second (every screen a node recognised by the crawler's own id, every transition an edge), and
`reconcile` keeps the two honest afterwards: screens the model never heard of, nodes the crawl never reached, and
transitions the model has no edge for.

Edge layout in a crawl (scripts/crawl.py): an edge's `steps` are relative to its *source* screen, not the start of the
app, and already end with the control's own command; before it come the fills and scrolls that were needed to bring
the control into view. A screen's `path.steps` is the full route from `path.start` (a URL, or null for the launcher).
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Callable

import yaml

from .model import EXIT, Model

PSEUDO = ("EXIT", "CRASH", "SKIPPED", "FAILED")
_SLUG_MAX = 32


def _slug(text: str, limit: int = _SLUG_MAX) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (text or "").lower()).strip("_")[:limit].strip("_")


def _short_activity(activity: str) -> str:
    name = (activity or "").rsplit(".", 1)[-1]
    # "MainActivity" reads as "main": the suffix is on every one of them.
    stem = name[:-len("Activity")] if name.endswith("Activity") and len(name) > len("Activity") else name
    return _slug(stem)


def _fingerprints(screen: dict) -> list[str]:
    return [screen["id"]] + [a for a in (screen.get("aliases") or []) if a != screen["id"]]


def _step_to_action(step: str) -> tuple[dict, bool]:
    """A crawl step as a model action, and whether it only works for this screen size (coordinates)."""
    if step.startswith("tap-text "):
        return {"tap": {"text": step[len("tap-text "):]}}, False
    if step.startswith("type "):
        return {"type": {"text": step[len("type "):]}}, False
    # Coordinates and drags mean something only on the device the crawl ran on.
    return {"device": step}, step.split(None, 1)[0] in ("tap", "drag", "long-tap", "swipe")


def _screen_ids(crawl: dict) -> dict[str, dict]:
    return {s["id"]: s for s in crawl.get("screens", [])}


def import_crawl(crawl: dict) -> dict:
    screens = list(crawl.get("screens", []))
    activities = {s.get("activity", "") for s in screens}
    prefix_activity = len(activities) > 1

    node_ids: dict[str, str] = {}
    used: set[str] = set()
    for s in screens:
        base = _slug(s.get("title", ""))
        if not base:
            base = _slug(s["id"].rsplit("-", 1)[-1]) or "screen"
        if prefix_activity:
            base = f"{_short_activity(s.get('activity', '')) or 'activity'}_{base}"
        nid, n = base, 1
        while nid in used or nid == EXIT:
            n += 1
            nid = f"{base}_{n}"
        used.add(nid)
        node_ids[s["id"]] = nid

    # A --start URL's first screen is a root too, but the app's own launch screen is the one a walk begins on.
    roots = [s for s in screens if not (s.get("path") or {}).get("steps")]
    roots.sort(key=lambda s: bool((s.get("path") or {}).get("start")))  # stable: launcher root first
    nodes = {node_ids[s["id"]]: {"title": s.get("title") or node_ids[s["id"]],
                                 "match": {"fingerprint": _fingerprints(s)}} for s in screens}

    edges: list[dict] = []
    fragile: list[str] = []
    crashes: list[dict] = []
    skipped: list[dict] = []
    failed: list[dict] = []
    edge_ids: set[str] = set()
    for e in crawl.get("edges", []):
        src, to = e.get("from"), e.get("to")
        info = {"from": node_ids.get(src, src), "label": e.get("action", ""), "cmd": e.get("cmd", ""),
                **({"note": e["note"]} if e.get("note") else {})}
        if src not in node_ids:
            skipped.append({**info, "note": "source screen not in the crawl"})
            continue
        if to == "CRASH":
            crashes.append(info)
            continue
        if to == "FAILED":
            failed.append(info)
            continue
        if to == "SKIPPED" or e.get("kind") == "skipped":
            skipped.append(info)
            continue
        if to is None or (to != "EXIT" and to not in node_ids):
            # Not followed (a budget cut it short): nothing to draw.
            skipped.append({**info, "note": info.get("note", "destination not explored")})
            continue
        steps = list(e.get("steps") or []) or [e["cmd"]]
        do, brittle = [], False
        for st in steps:
            act, b = _step_to_action(st)
            do.append(act)
            brittle = brittle or b
        base = f"{node_ids[src]}.{_slug(e.get('action', '')) or 'action'}"
        eid, n = base, 1
        while eid in edge_ids:
            n += 1
            eid = f"{base}_{n}"
        edge_ids.add(eid)
        if brittle:
            fragile.append(eid)
        edges.append({"id": eid, "from": node_ids[src], "to": EXIT if to == "EXIT" else node_ids[to], "do": do})

    first = screens[0]["activity"] if screens else ""
    package = first.rsplit(".", 1)[0] if "." in first else ""
    doc: dict = {
        "app": {k: v for k, v in (("name", package.rsplit(".", 1)[-1]), ("package", package),
                                  ("apk", crawl.get("apk", ""))) if v},
        "start": node_ids[roots[0]["id"]] if roots else (next(iter(nodes), "")),
        "oracles": {"unknown_screen": "warn"},
        "resilience": False,
        "nodes": nodes,
        "edges": edges,
        "x_crawl": {
            "crashes": crashes, "skipped": skipped, "failed": failed, "fragile": fragile,
            "other_roots": [node_ids[r["id"]] for r in roots[1:]],
            "start_urls": {node_ids[s["id"]]: s["path"]["start"] for s in screens
                           if (s.get("path") or {}).get("start") and not s["path"].get("steps")},
            "incomplete": list(crawl.get("incomplete") or []),
        },
    }
    return doc


# ------------------------------------------------------------------------------------------------ writing

class _Flow(dict):
    """A mapping written on one line."""


class _FlowList(list):
    pass


class _Dumper(yaml.SafeDumper):
    pass


_Dumper.add_representer(_Flow, lambda d, v: d.represent_mapping("tag:yaml.org,2002:map", v, flow_style=True))
_Dumper.add_representer(_FlowList, lambda d, v: d.represent_sequence("tag:yaml.org,2002:seq", v, flow_style=True))
_Dumper.add_representer(dict, lambda d, v: d.represent_mapping("tag:yaml.org,2002:map", v.items()))

_ORDER = ("app", "start", "contexts", "vars", "scene", "oracles", "resilience", "nodes", "edges")


def _flow(v):
    if isinstance(v, dict):
        return _Flow({k: _flow(x) for k, x in v.items()})
    if isinstance(v, (list, tuple)):
        return _FlowList(_flow(x) for x in v)
    return v


def write_model(doc: dict, path: str) -> None:
    ordered: dict = {k: doc[k] for k in _ORDER if k in doc and k not in ("nodes", "edges")}
    nodes = {}
    for nid, n in doc.get("nodes", {}).items():
        nodes[nid] = {k: (_flow(v) if k == "match" else v) for k, v in n.items()}
    ordered["nodes"] = nodes
    ordered["edges"] = [_flow(e) for e in doc.get("edges", [])]
    for k in sorted(k for k in doc if k.startswith("x_")):
        ordered[k] = doc[k]
    extra = [k for k in doc if k not in _ORDER and not k.startswith("x_")]
    for k in extra:  # unknown keys are kept: the file is the person's after the import
        ordered[k] = doc[k]
    x = doc.get("x_crawl") or {}
    header = [
        "# DRAFT model imported from a crawl. Nothing here has been checked by a person yet.",
        f"# {len(doc.get('nodes', {}))} screens, {len(doc.get('edges', []))} edges.",
    ]
    if x.get("other_roots"):
        header.append(f"# More than one root screen was crawled; start is the first. Others: {', '.join(x['other_roots'])}.")
    if x.get("fragile"):
        header.append(f"# {len(x['fragile'])} edge(s) tap by coordinates (listed under x_crawl.fragile): they only work on the crawl's screen size.")
    if x.get("crashes"):
        header.append(f"# {len(x['crashes'])} transition(s) crashed the app (x_crawl.crashes).")
    header += [
        "# Next: replace each node's fingerprint with selectors that survive a layout change, give the nodes names,",
        "# then add params and checks. Edges to a screen the crawl found by tapping a coordinate want a text selector.",
        "",
    ]
    body = yaml.dump(ordered, Dumper=_Dumper, sort_keys=False, default_flow_style=False, width=4096,
                     allow_unicode=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(header) + body)


# ------------------------------------------------------------------------------------------------ reconcile

@dataclass
class Reconciliation:
    mapped: dict[str, str] = field(default_factory=dict)
    unmapped: list[dict] = field(default_factory=list)
    ambiguous: list[dict] = field(default_factory=list)
    unseen_nodes: list[str] = field(default_factory=list)
    missing_edges: list[dict] = field(default_factory=list)
    unverified: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.unmapped and not self.ambiguous

    def to_json(self) -> dict:
        return {"ok": self.ok, "mapped": dict(sorted(self.mapped.items())), "unmapped": self.unmapped,
                "ambiguous": self.ambiguous, "unseen_nodes": sorted(self.unseen_nodes),
                "missing_edges": self.missing_edges, "unverified": self.unverified}

    def to_markdown(self) -> str:
        out = [f"# Model and crawl: {'in step' if self.ok else 'they differ'}", "",
               f"- {len(self.mapped)} crawled screen(s) mapped to nodes", f"- {len(self.unmapped)} unmapped",
               f"- {len(self.ambiguous)} ambiguous", f"- {len(self.unverified)} unverified (need a live replay)",
               f"- {len(self.unseen_nodes)} node(s) the crawl never reached",
               f"- {len(self.missing_edges)} crawled transition(s) the model has no edge for", ""]
        if self.unmapped:
            out += ["## Screens no node claims", ""]
            for s in self.unmapped:
                texts = ", ".join(s.get("texts", [])[:6])
                out.append(f"- `{s['id']}` {s.get('title', '')!r}: {texts} (path: {' > '.join(s.get('path', [])) or 'start'})")
            out.append("")
        if self.ambiguous:
            out += ["## Screens more than one node claims", ""]
            out += [f"- `{a['id']}`: {', '.join(a['nodes'])}" for a in self.ambiguous] + [""]
        if self.unverified:
            out += ["## Screens that need a live replay to decide", ""] + [f"- `{u}`" for u in self.unverified] + [""]
        if self.unseen_nodes:
            out += ["## Nodes the crawl never saw", ""] + [f"- {n}" for n in sorted(self.unseen_nodes)] + [""]
        if self.missing_edges:
            out += ["## Crawled transitions without an edge", ""]
            out += [f"- {m['src']} -> {m['dst']} by {m['label']!r} (`{m['cmd']}`)" for m in self.missing_edges] + [""]
        return "\n".join(out)


def reconcile(model: Model, crawl: dict, identify: Callable[[dict], str | None] | None = None) -> Reconciliation:
    rec = Reconciliation()
    by_print: dict[str, list[str]] = {}
    selector_nodes = []  # recognised by selectors alone: only a screen read on a device can say
    for nid, node in model.nodes.items():
        for fp in node.match.fingerprint:
            by_print.setdefault(fp, []).append(nid)
        if not node.match.fingerprint and not node.match.empty:  # a pending node has no rule to run
            selector_nodes.append(node)

    for s in crawl.get("screens", []):
        claimed = sorted({n for fp in _fingerprints(s) for n in by_print.get(fp, [])})
        if len(claimed) == 1:
            rec.mapped[s["id"]] = claimed[0]
            continue
        if len(claimed) > 1:
            rec.ambiguous.append({"id": s["id"], "title": s.get("title", ""), "nodes": claimed})
            continue
        # No fingerprint names it. A selector-only node whose activity rules it out cannot be the one.
        candidates = [n for n in selector_nodes
                      if not n.match.activity or (s.get("activity") or "").endswith(n.match.activity)]
        if identify is not None and (candidates or selector_nodes):
            got = identify(s)
            if got and got in model.nodes:
                rec.mapped[s["id"]] = got
                continue
        elif candidates:
            rec.unverified.append(s["id"])
            continue
        rec.unmapped.append({"id": s["id"], "title": s.get("title", ""), "texts": list(s.get("texts") or []),
                             "path": list((s.get("path") or {}).get("steps") or [])})

    mapped_nodes = set(rec.mapped.values())
    rec.unseen_nodes = sorted(n for n in model.nodes if n not in mapped_nodes)

    have = {(e.src, e.dst) for e in model.edges}
    seen: set[tuple] = set()
    for e in crawl.get("edges", []):
        to = e.get("to")
        src = rec.mapped.get(e.get("from"))
        dst = EXIT if to == "EXIT" else rec.mapped.get(to) if to and to not in PSEUDO else None
        if src is None or dst is None or (src, dst) in have:
            continue
        key = (src, dst, e.get("action"))
        if key in seen:
            continue
        seen.add(key)
        rec.missing_edges.append({"src": src, "dst": dst, "label": e.get("action", ""), "cmd": e.get("cmd", "")})
    return rec


# ------------------------------------------------------------------------------------------------ crawler

def find_crawler() -> str:
    launcher = shutil.which("apksim")
    if not launcher:
        raise FileNotFoundError("apksim is not on PATH, so its crawler (scripts/crawl.py) cannot be found; "
                                "install it (brew install aglose/apksim/apksim) or put its directory on PATH")
    base = os.path.dirname(os.path.realpath(launcher))
    path = os.path.join(base, "scripts", "crawl.py")
    if not os.path.isfile(path):
        raise FileNotFoundError(f"apksim is at {os.path.realpath(launcher)} but {path} does not exist; "
                                "this apksim is too old or too new to carry the crawler")
    return path


def run_crawl(apk: str, out: str, args: list[str]) -> int:
    cmd = [sys.executable, find_crawler(), apk, "--out", out, *args]
    return subprocess.call(cmd)
