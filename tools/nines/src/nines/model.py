"""The journey model: an app's screens, what can differ on entering each, and the actions between them.

A model is YAML or JSON (docs/model.md has the format), split over files with `include`. Nothing in it is specific to
one app or one UI toolkit: nodes are recognised by selectors over the accessibility tree, edges are lists of actions
any executor can perform, and everything that needs a backend is a shell command in the scene.
"""
from __future__ import annotations

import hashlib
import itertools
import json
import os
import re
from dataclasses import dataclass, field
from typing import Any, Iterable

import yaml

from .expr import Expr, ExprError, parse as parse_expr
from .tree import MatchRule, Screen, Selector, SelectorError

EXIT = "EXIT"  # where an edge leads when it ends the app
PERTURBATIONS = ("rotate", "recreate", "process-death", "background", "dark", "fontscale", "rtl", "offline")
ACTION_KINDS = ("tap", "long_tap", "type", "key", "back", "swipe", "scroll_to", "open", "wait", "wait_ms", "device",
                "shell")
_SWIPE_DIRS = ("up", "down", "left", "right")


class ModelError(ValueError):
    """Everything wrong with a model, one message per line."""

    def __init__(self, problems: list[str]):
        super().__init__("\n".join(problems))
        self.problems = problems


@dataclass
class Axis:
    """A scene parameter: fixed for a whole walk (a role, a data set, a feature flag). Each value may carry
    properties for templating (`{role.username}`)."""
    name: str
    values: dict[str, dict]


@dataclass
class Var:
    """A state variable an edge can change (`signed_in`, `cart`). `values` bounds it for the planner's search."""
    name: str
    initial: Any
    values: list | None = None


@dataclass
class ParamValue:
    name: str
    when: Expr | None = None  # when this class is what the screen shows, over contexts and variables
    observe: MatchRule | None = None  # how to see it on screen


@dataclass
class Param:
    """Something that can differ on entering a screen, collapsed to a few classes (loading, empty, error, content)."""
    name: str
    values: dict[str, ParamValue]


@dataclass
class Check:
    """A content oracle of a node: a selector that must be present or absent whenever the node is on screen."""
    kind: str  # "present" | "absent"
    selector: Selector
    when: Expr | None = None

    def describe(self) -> str:
        return f"{self.kind} {self.selector}"


@dataclass
class Action:
    """One thing an executor does. kind is one of ACTION_KINDS; args per kind:
    tap/long_tap/scroll_to {selector}; type {text, into: Selector|None, clear: bool, submit: bool}; key {name};
    back {}; swipe {dir, on: Selector|None, amount: float}; open {url}; wait {present|absent: Selector, timeout_ms};
    wait_ms {ms}; device {command} (passed to the executor as is); shell {command} (run on the host)."""
    kind: str
    args: dict = field(default_factory=dict)

    def to_json(self) -> dict:
        def j(v):
            return v.to_json() if isinstance(v, Selector) else v
        return {"kind": self.kind, **{k: j(v) for k, v in self.args.items()}}

    def describe(self) -> str:
        if self.kind in ("tap", "long_tap", "scroll_to"):
            return f"{self.kind} {self.args['selector']}"
        if self.kind == "type":
            return f"type {self.args['text']!r}" + (f" into {self.args['into']}" if self.args.get("into") else "")
        return " ".join([self.kind] + [str(v) for v in self.args.values() if v is not None])


@dataclass
class Node:
    id: str
    title: str = ""
    group: str = ""
    kind: str = "screen"  # "screen" | "modal": a modal wins when it and the screen under it both match
    match: MatchRule = field(default_factory=MatchRule)
    params: dict[str, Param] = field(default_factory=dict)
    requires: Expr | None = None  # the contexts in which this node exists at all
    checks: list[Check] = field(default_factory=list)
    weight: float = 1.0
    priority: int = 0
    resilience_skip: frozenset = frozenset()
    # perturbation -> node id where it should lead from this node, or "same" (the default, overriding the model's)
    resilience_expect: dict[str, str] = field(default_factory=dict)
    # perturbations this node is only held to survive loosely while they are applied (see Model.perturb_rule)
    resilience_lenient: frozenset = frozenset()
    sources: list[str] = field(default_factory=list)  # globs of the source files that draw it (for --changed)
    # Why no walk can reach or recognise it yet ("needs the finance relay routes"); empty: a real node. A pending
    # node counts in the denominator but needs no `match`, and no edge touching it is ever taken.
    pending: str = ""
    covers: list[str] = field(default_factory=list)  # inventory item ids this node accounts for (`nines audit`)
    # Pairs of dimensions (its params or context axes) the screen branches on together: the J4 obligations of such a
    # pair are core scenarios, the rest of J4 is depth. Each pair is sorted.
    interactions: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class Edge:
    id: str
    src: str
    dst: str  # a node id, or EXIT
    do: list[Action]
    when: Expr | None = None
    set: dict[str, Any] = field(default_factory=dict)  # variable -> Expr or literal
    weight: float = 1.0
    obligation: str = ""  # the J3 obligation this edge discharges: its own id, or the declared id of a `count: once` wildcard
    group: str = ""
    # Why the edge cannot be taken yet; empty: a real edge. Set on an edge by its author, or inherited from a pending
    # node at either end. A pending edge needs no `do`, and the planner and `nines look` never take it.
    pending: str = ""


@dataclass
class Service:
    cmd: str
    ready_tcp: int | None = None
    ready_log: str | None = None
    cwd: str | None = None
    timeout_s: float = 120.0


@dataclass
class Scene:
    """How a context combination is made real: backends to start, one-shot setup, how the app is launched and the
    steps from launch to the start node (a sign-in). Strings are templated with the contexts."""
    services: list[Service] = field(default_factory=list)
    setup: list[str] = field(default_factory=list)
    teardown: list[str] = field(default_factory=list)
    verify: list[str] = field(default_factory=list)  # run after each walk: a non-zero exit fails it
    launch_options: list[str] = field(default_factory=list)  # executor options (apksim's command line)
    fresh: bool = True  # start every walk with no app data
    start: list[Action] = field(default_factory=list)
    per_walk: bool = False  # run services/setup/teardown around every walk rather than once per scene


@dataclass
class Oracles:
    log_fail: list[str] = field(default_factory=list)  # regexes: a matching line of the app's log fails the step
    unknown_screen: str = "warn"  # "fail" | "warn" | "ignore": arriving somewhere no node recognises
    settle_ms: int = 1500
    step_timeout_ms: int = 10000


@dataclass
class App:
    name: str = ""
    package: str = ""
    apk: str = ""


@dataclass
class Model:
    app: App
    contexts: dict[str, Axis]
    constraints: list[Expr]
    vars: dict[str, Var]
    nodes: dict[str, Node]
    edges: list[Edge]
    scene: Scene
    oracles: Oracles
    perturbations: list[str]
    start: str
    root: str = "."
    files: list[str] = field(default_factory=list)
    inventory_ignore: dict[str, str] = field(default_factory=dict)  # item id or fnmatch pattern -> why it is no node
    warnings: list[str] = field(default_factory=list)  # things `nines check` prints that are not errors
    # What counts as a scenario (the headline denominator): these levels whole, and of J4 `pairs`: "declared" (the
    # node's `interactions`), "all" or "none".
    scenario_levels: tuple = ("J1", "J2", "J3", "J6")
    scenario_pairs: str = "declared"
    gate_ui_globs: list[str] = field(default_factory=list)  # source globs that draw UI, for `nines gate`
    # Loaded for `nines probe`: pending nodes and edges made real for one run. id -> (file, the reason it had). Edge
    # keys are the declared ids (an edge from several nodes is one entry).
    promoted_nodes: dict[str, tuple[str, str]] = field(default_factory=dict)
    promoted_edges: dict[str, tuple[str, str]] = field(default_factory=dict)
    # Source globs of app code whose reach no node's `sources` can say (view models, data, network): a change
    # there runs every screen and transition once rather than nothing.
    gate_code_globs: list[str] = field(default_factory=list)
    # perturbation -> node id where it leads from any node (a killed process returns to sign-in); nodes override
    resilience_expect: dict[str, str] = field(default_factory=dict)
    # perturbations the app is only held to survive loosely while they are applied; nodes add to these
    resilience_lenient: frozenset = frozenset()

    def perturb_rule(self, node_id: str, perturbation: str) -> tuple[str, bool]:
        """(the node the app must show after `perturbation` is applied on `node_id`, whether the applied phase is
        lenient). The node itself unless an `expect` says otherwise (a node's entry beats the model's; `same` restores
        the default); lenient when the model or the node lists the perturbation."""
        n = self.nodes[node_id]
        dest = n.resilience_expect.get(perturbation) or self.resilience_expect.get(perturbation) or "same"
        lenient = perturbation in n.resilience_lenient or perturbation in self.resilience_lenient
        return (node_id if dest == "same" else dest), lenient

    def perturb_destination(self, node_id: str, perturbation: str) -> str:
        """The node a perturbation should leave the app on: the node itself unless the model says otherwise."""
        return self.perturb_rule(node_id, perturbation)[0]

    # ---------------------------------------------------------------------------------------------- contexts
    def context_combos(self) -> list[dict[str, str]]:
        """Every assignment of the axes the constraints allow, in a stable order. A model with no axes has one: {}."""
        names = sorted(self.contexts)
        out = []
        for combo in itertools.product(*[list(self.contexts[n].values) for n in names]):
            ctx = dict(zip(names, combo))
            if all(c.holds(ctx, unknown=True) for c in self.constraints):
                out.append(ctx)
        return out

    def combo_pending(self, contexts: dict) -> str:
        """Why no walk can run in this combination yet: the `pending` text of one of its context values (a window
        size, a locale nobody has tried), or "" when every value is real."""
        for axis in sorted(contexts):
            why = (self.contexts[axis].values.get(contexts[axis]) or {}).get("pending") if axis in self.contexts else None
            if why:
                return str(why)
        return ""

    def initial_vars(self) -> dict[str, Any]:
        return {name: v.initial for name, v in sorted(self.vars.items())}

    def env(self, contexts: dict, vars: dict | None = None, params: dict | None = None) -> dict:
        e = dict(contexts)
        e.update(vars if vars is not None else self.initial_vars())
        if params:
            e.update({k: v for k, v in params.items() if v is not None})
        return e

    def node_exists(self, node_id: str, contexts: dict) -> bool:
        if node_id == EXIT:
            return True
        n = self.nodes[node_id]
        return n.requires is None or n.requires.holds(contexts, unknown=True)

    def expected_params(self, node_id: str, contexts: dict, vars: dict | None = None) -> dict[str, str | None]:
        """For each parameter of the node, the class its `when` conditions say the screen shows in this state, or
        None where no condition decides it (an opportunistic parameter: counted when seen, never planned for)."""
        env = self.env(contexts, vars)
        out: dict[str, str | None] = {}
        for p in self.nodes[node_id].params.values():
            hold = [v.name for v in p.values.values() if v.when is not None and v.when.holds(env, unknown=False)]
            out[p.name] = hold[0] if len(hold) == 1 else None
        return out

    def edge_enabled(self, edge: Edge, contexts: dict, vars: dict | None = None, params: dict | None = None) -> bool:
        """Whether the edge can be taken in this state. Names the guard needs that are not known yet (an
        opportunistic parameter) count as satisfied; the runner checks again with what it sees."""
        if edge.pending:
            return False
        if not self.node_exists(edge.src, contexts) or not self.node_exists(edge.dst, contexts):
            return False
        if edge.when is None:
            return True
        known = self.expected_params(edge.src, contexts, vars)
        if params:
            known.update(params)
        return edge.when.holds(self.env(contexts, vars, known), unknown=True)

    def apply(self, edge: Edge, contexts: dict, vars: dict) -> dict:
        """The variables after taking the edge."""
        if not edge.set:
            return vars
        env = self.env(contexts, vars)
        out = dict(vars)
        for name, value in edge.set.items():
            out[name] = value.eval(env) if isinstance(value, Expr) else value
        return out

    def out_edges(self, node_id: str) -> list[Edge]:
        return self._out.get(node_id, [])

    def edge(self, edge_id: str) -> Edge:
        return self._edges[edge_id]

    def __post_init__(self):
        self._out: dict[str, list[Edge]] = {}
        self._edges: dict[str, Edge] = {}
        for e in self.edges:
            self._out.setdefault(e.src, []).append(e)
            self._edges[e.id] = e

    # ---------------------------------------------------------------------------------------------- identity
    def identify(self, screen: Screen, contexts: dict | None = None) -> tuple[str | None, list[str]]:
        """Which node the screen is: (id, every node whose rule matched). The id is None when nothing matched, or
        when several of the same priority did (then the second value says which; the model is ambiguous there)."""
        if screen.gone:
            return EXIT, [EXIT]
        fp = screen.fingerprint()
        # A pending node with no rule has nothing to be recognised by.
        hits = [n for n in self.nodes.values()
                if not (n.pending and n.match.empty)
                and (contexts is None or self.node_exists(n.id, contexts)) and n.match.matches(screen, fp)]
        if not hits:
            return None, []
        # A pending node's rule is a guess from the source: it must never make a verified screen ambiguous, so it
        # is only heard when no verified node claims the screen.
        if any(not n.pending for n in hits):
            hits = [n for n in hits if not n.pending]
        top = max(n.priority for n in hits)
        best = [n.id for n in hits if n.priority == top]
        return (best[0] if len(best) == 1 else None), sorted(n.id for n in hits)

    def observe_params(self, node_id: str, screen: Screen, contexts: dict, vars: dict | None = None
                       ) -> tuple[dict[str, str | None], list[str]]:
        """The class of each parameter as the screen shows it, and the names of those that were not seen but taken
        from their `when` conditions (no `observe` rule matched or none was written)."""
        expected = self.expected_params(node_id, contexts, vars)
        seen: dict[str, str | None] = {}
        assumed = []
        for p in self.nodes[node_id].params.values():
            hit = [v.name for v in p.values.values() if v.observe is not None and v.observe.matches(screen)]
            if len(hit) == 1:
                seen[p.name] = hit[0]
            elif not hit and expected[p.name] is not None and not any(v.observe for v in p.values.values()):
                seen[p.name] = expected[p.name]
                assumed.append(p.name)
            else:
                seen[p.name] = None
        return seen, assumed

    def failed_checks(self, node_id: str, screen: Screen, contexts: dict, vars: dict | None = None,
                      params: dict | None = None) -> list[str]:
        env = self.env(contexts, vars, params)
        out = []
        for c in self.nodes[node_id].checks:
            if c.when is not None and not c.when.holds(env, unknown=False):
                continue
            found = bool(c.selector.find(screen))
            if found != (c.kind == "present"):
                out.append(f"{node_id}: expected {c.describe()}")
        return out

    # ---------------------------------------------------------------------------------------------- misc
    def fmt(self, template: str, contexts: dict, extra: dict | None = None) -> str:
        """Fills `{axis}`, `{axis.property}` and the extra names (`{worker}`, `{out}`) into a string; anything else
        in braces is left alone."""
        extra = extra or {}

        def sub(m):
            key = m.group(1)
            if key in extra:
                return str(extra[key])
            axis, _, prop = key.partition(".")
            if axis in contexts and axis in self.contexts:
                if not prop:
                    return str(contexts[axis])
                props = self.contexts[axis].values.get(contexts[axis]) or {}
                if prop in props:
                    return str(props[prop])
            return m.group(0)

        return re.sub(r"\{([A-Za-z_][\w.]*)\}", sub, template)

    def digest(self) -> str:
        """Changes when the model's files change: plans and coverage say which model they were made from."""
        h = hashlib.sha1()
        for f in sorted(self.files):
            with open(f, "rb") as fh:
                h.update(os.path.basename(f).encode() + b"\0" + fh.read())
        return h.hexdigest()[:12]

    def nodes_for_sources(self, changed: Iterable[str]) -> set[str]:
        """The nodes whose `sources` globs match any of the changed paths (what a diff can reach)."""
        import fnmatch
        changed = list(changed)
        return {n.id for n in self.nodes.values()
                if any(fnmatch.fnmatch(c, g) for g in n.sources for c in changed)}


# ------------------------------------------------------------------------------------------------------- loading

def _read(path: str) -> dict:
    with open(path) as f:
        data = json.load(f) if path.endswith(".json") else yaml.safe_load(f)
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ModelError([f"{path}: a model file is a mapping at the top level"])
    return data


def _as_list(v) -> list:
    return [] if v is None else v if isinstance(v, list) else [v]


class _Loader:
    def __init__(self, promote=None):
        self.promote = promote  # reason -> bool: a pending item with a rule to act on is loaded as real (`nines probe`)
        self.promoted_nodes: dict[str, tuple[str, str]] = {}
        self.promoted_edges: dict[str, tuple[str, str]] = {}
        self.problems: list[str] = []
        self.files: list[str] = []
        self.raw_nodes: dict[str, tuple[dict, str, str]] = {}  # id -> (raw, file, default group)
        self.raw_edges: list[tuple[dict, str, str]] = []
        self.top: dict = {}

    def err(self, where: str, msg: str):
        self.problems.append(f"{where}: {msg}")

    def read(self, path: str, group: str = "", root: bool = True):
        path = os.path.abspath(path)
        if path in self.files:
            return
        if not os.path.exists(path):
            self.err(path, "no such file")
            return
        self.files.append(path)
        try:
            data = _read(path)
        except (yaml.YAMLError, json.JSONDecodeError) as e:
            self.err(path, f"cannot parse: {e}")
            return
        group = data.get("group", group)
        for key in ("app", "contexts", "constraints", "vars", "scene", "oracles", "resilience", "start", "inventory",
                    "scenarios", "gate"):
            if key in data:
                if key == "inventory" and key in self.top and isinstance(data[key], dict):
                    # Each file may ignore its own part of the inventory: merge the ignore maps.
                    mine = self.top[key].setdefault("ignore", {}) if isinstance(self.top[key], dict) else {}
                    for k, v in (data[key].get("ignore") or {}).items():
                        if k in mine:
                            self.err(path, f"inventory.ignore.{k} is defined twice")
                        mine[k] = v
                elif key in ("contexts", "vars") and key in self.top:
                    for k, v in (data[key] or {}).items():
                        if k in self.top[key]:
                            self.err(path, f"{key}.{k} is defined twice")
                        self.top[key][k] = v
                elif key == "constraints" and key in self.top:
                    self.top[key] = _as_list(self.top[key]) + _as_list(data[key])
                elif key in self.top and not root:
                    self.err(path, f"`{key}` is already set by an earlier file")
                else:
                    self.top[key] = data[key]
        for nid, raw in (data.get("nodes") or {}).items():
            if nid in self.raw_nodes:
                self.err(path, f"node {nid} is defined twice (also in {self.raw_nodes[nid][1]})")
            self.raw_nodes[str(nid)] = (raw or {}, path, group)
        for raw in data.get("edges") or []:
            self.raw_edges.append((raw, path, group))
        for inc in _as_list(data.get("include")):
            if isinstance(inc, dict):
                if not inc.get("file"):
                    self.err(path, f"an include is a path, or {{file, group}}, not {inc!r}")
                    continue
                self.read(os.path.join(os.path.dirname(path), str(inc["file"])), inc.get("group", group), root=False)
            else:
                self.read(os.path.join(os.path.dirname(path), str(inc)), group, root=False)

    # ---- pieces
    def num(self, where: str, what: str, value, default, kind=float):
        """A number of the model, or the default with a reported problem when it is not one."""
        if value is None:
            return default
        try:
            if isinstance(value, bool):
                raise ValueError
            return kind(value)
        except (TypeError, ValueError):
            self.err(where, f"{what} takes a number, not {value!r}")
            return default

    def expr(self, where: str, src):
        try:
            return parse_expr(src)
        except ExprError as e:
            self.err(where, str(e))
            return None

    def selector(self, where: str, raw):
        try:
            return Selector.parse(raw)
        except (SelectorError, TypeError) as e:
            self.err(where, str(e))
            return Selector(text="\0invalid")

    def match(self, where: str, raw):
        try:
            return MatchRule.parse(raw)
        except (SelectorError, TypeError) as e:
            self.err(where, str(e))
            return MatchRule()

    def action(self, where: str, raw) -> Action | None:
        if isinstance(raw, str):
            raw = {raw: None}
        if not isinstance(raw, dict) or len(raw) != 1:
            self.err(where, f"an action is one of {', '.join(ACTION_KINDS)} with its argument, not {raw!r}")
            return None
        kind, arg = next(iter(raw.items()))
        if kind not in ACTION_KINDS:
            self.err(where, f"unknown action `{kind}` (one of {', '.join(ACTION_KINDS)})")
            return None
        if kind in ("tap", "long_tap", "scroll_to"):
            return Action(kind, {"selector": self.selector(where, arg)})
        if kind == "type":
            if isinstance(arg, str):
                arg = {"text": arg}
            if not isinstance(arg, dict) or "text" not in arg:
                self.err(where, "type takes a text, or {text, into, clear, submit}")
                return None
            into = self.selector(where, arg["into"]) if arg.get("into") is not None else None
            return Action(kind, {"text": str(arg["text"]), "into": into, "clear": bool(arg.get("clear", False)),
                                 "submit": bool(arg.get("submit", False))})
        if kind == "key":
            return Action(kind, {"name": str(arg)})
        if kind == "back":
            return Action(kind, {})
        if kind == "swipe":
            if isinstance(arg, str):
                arg = {"dir": arg}
            if not isinstance(arg, dict) or arg.get("dir") not in _SWIPE_DIRS:
                self.err(where, f"swipe takes a direction ({', '.join(_SWIPE_DIRS)}) or {{dir, on, amount}}")
                return None
            on = self.selector(where, arg["on"]) if arg.get("on") is not None else None
            return Action(kind, {"dir": arg["dir"], "on": on, "amount": self.num(where, "swipe amount", arg.get("amount"), 0.5)})
        if kind == "open":
            return Action(kind, {"url": str(arg)})
        if kind == "wait":
            if not isinstance(arg, dict) or not (("present" in arg) ^ ("absent" in arg)):
                self.err(where, "wait takes {present: selector} or {absent: selector}, and an optional timeout_ms")
                return None
            key = "present" if "present" in arg else "absent"
            return Action(kind, {key: self.selector(where, arg[key]),
                                 "timeout_ms": self.num(where, "timeout_ms", arg.get("timeout_ms"), 10000, int)})
        if kind == "wait_ms":
            return Action(kind, {"ms": self.num(where, "wait_ms", arg, 0, int)})
        return Action(kind, {"command": str(arg)})  # device, shell

    def actions(self, where: str, raw) -> list[Action]:
        out = []
        for i, a in enumerate(_as_list(raw)):
            act = self.action(f"{where}[{i}]", a)
            if act:
                out.append(act)
        return out

    def node(self, nid: str, raw: dict, path: str, group: str) -> Node:
        where = f"{os.path.basename(path)}: node {nid}"
        known = {"title", "group", "kind", "match", "params", "requires", "checks", "weight", "priority",
                 "resilience", "sources", "pending", "covers", "interactions"}
        if set(raw) - known:
            self.err(where, f"unknown field(s) {sorted(set(raw) - known)}")
        kind = raw.get("kind", "screen")
        if kind not in ("screen", "modal"):
            self.err(where, "kind is screen or modal")
        params = {}
        for pname, praw in (raw.get("params") or {}).items():
            vals_raw = praw.get("values") if isinstance(praw, dict) and "values" in praw else praw
            values = {}
            if isinstance(vals_raw, list):
                values = {str(v): ParamValue(str(v)) for v in vals_raw}
            elif isinstance(vals_raw, dict):
                for vname, vraw in vals_raw.items():
                    vraw = vraw or {}
                    if not isinstance(vraw, dict):
                        vraw = {"when": vraw}
                    values[str(vname)] = ParamValue(
                        str(vname), self.expr(f"{where}.{pname}.{vname}", vraw.get("when")),
                        self.match(f"{where}.{pname}.{vname}", vraw["observe"]) if vraw.get("observe") else None)
            if len(values) < 1:
                self.err(where, f"param {pname} needs a list or mapping of values")
            params[str(pname)] = Param(str(pname), values)
        checks = []
        for i, c in enumerate(_as_list(raw.get("checks"))):
            if not isinstance(c, dict) or not (("present" in c) ^ ("absent" in c)):
                self.err(where, f"check {i} takes present: or absent: with a selector, and an optional when:")
                continue
            kind_c = "present" if "present" in c else "absent"
            checks.append(Check(kind_c, self.selector(where, c[kind_c]), self.expr(where, c.get("when"))))
        res_raw = raw.get("resilience")
        skip = _as_list(res_raw.get("skip")) if isinstance(res_raw, dict) else []
        if res_raw is False:
            skip = list(PERTURBATIONS)
        expect = self.expect_map(where, res_raw.get("expect")) if isinstance(res_raw, dict) else {}
        for s in skip:
            if s not in PERTURBATIONS:
                self.err(where, f"unknown perturbation {s!r} (one of {', '.join(PERTURBATIONS)})")
        lenient = self.lenient_set(where, res_raw.get("lenient") if isinstance(res_raw, dict) else None)
        pending = self.pending_reason(where, raw.get("pending"))
        match = self.match(where, raw.get("match"))
        if pending and self.promote and not match.empty and self.promote(pending):
            self.promoted_nodes[nid] = (path, pending)
            pending = ""
        if match.empty and not pending:
            self.err(where, "needs a `match` rule saying how the screen is recognised (or a `pending` reason)")
        covers = self.id_list(where, "covers", raw.get("covers"))
        interactions: list[tuple[str, str]] = []
        for pair in _as_list(raw.get("interactions")):
            if not (isinstance(pair, (list, tuple)) and len(pair) == 2 and all(isinstance(x, str) for x in pair)
                    and pair[0] != pair[1]):
                self.err(where, f"interactions takes pairs of two different dimensions ([a, b]), not {pair!r}")
                continue
            t = tuple(sorted(pair))
            if t not in interactions:
                interactions.append(t)
        return Node(id=nid, title=str(raw.get("title") or nid), group=str(raw.get("group", group) or ""), kind=kind,
                    match=match, params=params, requires=self.expr(where, raw.get("requires")), checks=checks,
                    weight=self.num(where, "weight", raw.get("weight"), 1.0),
                    priority=self.num(where, "priority", raw.get("priority"), 10 if kind == "modal" else 0, int),
                    resilience_skip=frozenset(skip), resilience_expect=expect, resilience_lenient=lenient,
                    sources=[str(s) for s in _as_list(raw.get("sources"))],
                    pending=pending, covers=covers, interactions=interactions)

    def lenient_set(self, where: str, raw) -> frozenset:
        """`lenient: [perturbation, ...]`."""
        if raw is None:
            return frozenset()
        out = set()
        for p in _as_list(raw):
            if p not in PERTURBATIONS:
                self.err(where, f"lenient: unknown perturbation {p!r} (one of {', '.join(PERTURBATIONS)})")
            else:
                out.add(p)
        return frozenset(out)

    def expect_map(self, where: str, raw) -> dict[str, str]:
        """`expect: {perturbation: node id}`; the node ids are checked once every node is known."""
        if raw is None:
            return {}
        if not isinstance(raw, dict):
            self.err(where, "resilience expect is a mapping of a perturbation to the node it leads to")
            return {}
        out = {}
        for k, v in raw.items():
            if str(k) not in PERTURBATIONS:
                self.err(where, f"expect: unknown perturbation {k!r} (one of {', '.join(PERTURBATIONS)})")
            elif not isinstance(v, str) or not v:
                self.err(where, f"expect {k}: needs a node id (or `same`)")
            else:
                out[str(k)] = v
        return out

    def pending_reason(self, where: str, raw) -> str:
        if raw is None or raw is False:
            return ""
        if not isinstance(raw, str) or not raw.strip():
            self.err(where, f"pending takes the reason as text (why no walk can get there yet), not {raw!r}")
            return ""
        return raw.strip()

    def id_list(self, where: str, what: str, raw) -> list[str]:
        items = _as_list(raw)
        if not all(isinstance(i, (str, int)) and not isinstance(i, bool) for i in items):
            self.err(where, f"{what} is a list of ids")
            return []
        return [str(i) for i in items]

    def build(self, root_path: str) -> Model:
        top = self.top
        app_raw = top.get("app") or {}
        app = App(str(app_raw.get("name", "")), str(app_raw.get("package", "")), str(app_raw.get("apk", "")))
        contexts = {}
        for name, raw in (top.get("contexts") or {}).items():
            vals = raw.get("values") if isinstance(raw, dict) and "values" in raw else raw
            if isinstance(vals, list):
                contexts[str(name)] = Axis(str(name), {str(v): {} for v in vals})
            elif isinstance(vals, dict) and vals:
                contexts[str(name)] = Axis(str(name), {str(k): dict(v or {}) for k, v in vals.items()})
            else:
                self.err("contexts", f"{name} needs a list or mapping of values")
        vars_ = {}
        for name, raw in (top.get("vars") or {}).items():
            if isinstance(raw, dict) and "initial" in raw:
                vars_[str(name)] = Var(str(name), raw["initial"], raw.get("values"))
            else:
                vars_[str(name)] = Var(str(name), raw, [True, False] if isinstance(raw, bool) else None)
        constraints = [e for e in (self.expr("constraints", c) for c in _as_list(top.get("constraints"))) if e]
        nodes = {nid: self.node(nid, raw, path, group) for nid, (raw, path, group) in self.raw_nodes.items()}
        names_ok = set(contexts) | set(vars_)

        def set_value(where, v):
            if isinstance(v, str):
                try:
                    e = Expr(v)
                except ExprError:
                    return v
                return e if e.names and e.names <= names_ok else (e.eval({}) if not e.names else v)
            return v

        edges: list[Edge] = []
        seen_ids: set[str] = set()
        counts: dict[str, int] = {}
        for raw, path, group in self.raw_edges:
            if not isinstance(raw, dict):
                self.err(f"{os.path.basename(path)}: edge {raw!r}", "an edge is a mapping with from:, to: and do:")
                continue
            where = f"{os.path.basename(path)}: edge {raw.get('id') or raw.get('from')}->{raw.get('to')}"
            if raw.get("from") in (None, "", []) or raw.get("to") in (None, ""):
                self.err(where, "an edge needs from: and to:")
                continue
            known = {"id", "from", "to", "do", "when", "set", "weight", "group", "count", "except", "pending"}
            if set(raw) - known:
                self.err(where, f"unknown field(s) {sorted(set(raw) - known)}")
            frm = raw["from"]
            wild = False
            if frm == "*":
                srcs, wild = list(nodes), True
            elif isinstance(frm, str) and frm.startswith("@"):
                srcs, wild = [n.id for n in nodes.values() if n.group == frm[1:]], True
                if not srcs:
                    self.err(where, f"no node is in group {frm[1:]!r}")
            else:
                srcs = [str(s) for s in _as_list(frm)]
            srcs = [s for s in srcs if s not in {str(x) for x in _as_list(raw.get("except"))}]
            count = raw.get("count", "once" if wild else "each")
            if count not in ("once", "each"):
                self.err(where, "count is once or each")
            own_pending = self.pending_reason(where, raw.get("pending"))
            do = self.actions(where, raw.get("do"))
            if own_pending and self.promote and do and self.promote(own_pending):
                self.promoted_edges[str(raw.get("id") or f"{frm}->{raw['to']}")] = (path, own_pending)
                own_pending = ""
            no_do_reported = False
            when = self.expr(where, raw.get("when"))
            sets = {str(k): set_value(where, v) for k, v in (raw.get("set") or {}).items()}
            for k in sets:
                if k not in vars_:
                    self.err(where, f"sets {k}, which is not a declared variable")
            for src in srcs:
                dst = src if raw["to"] == "=" else str(raw["to"])
                if src not in nodes:
                    self.err(where, f"from: unknown node {src}")
                    continue
                if dst != EXIT and dst not in nodes:
                    self.err(where, f"to: unknown node {dst}")
                    continue
                base = str(raw["id"]) if raw.get("id") else f"{src}->{dst}"
                eid = base if (raw.get("id") and len(srcs) == 1) else (f"{base}@{src}" if raw.get("id") else base)
                if eid in seen_ids:
                    counts[eid] = counts.get(eid, 1) + 1
                    eid = f"{eid}#{counts[eid]}"
                seen_ids.add(eid)
                # A pending node at either end makes the edge pending: nothing can be driven through it.
                pending = own_pending or (f"to pending node {dst}" if dst in nodes and nodes[dst].pending else
                                          f"from pending node {src}" if nodes[src].pending else "")
                if not do and not pending and not no_do_reported:
                    self.err(where, "needs a `do` list of actions (or a `pending` reason)")
                    no_do_reported = True
                edges.append(Edge(id=eid, src=src, dst=dst, do=do, when=when, set=sets, pending=pending,
                                  weight=self.num(where, "weight", raw.get("weight"), 1.0),
                                  obligation=(str(raw["id"]) if raw.get("id") else f"{frm}->{raw['to']}")
                                  if count == "once" and len(srcs) > 1 else eid,
                                  group=str(raw.get("group", group) or nodes[src].group)))
        scene_raw = top.get("scene") or {}
        services = []
        for i, s in enumerate(_as_list(scene_raw.get("services"))):
            if isinstance(s, str):
                s = {"cmd": s}
            ready = s.get("ready") or {}
            services.append(Service(cmd=str(s.get("cmd", "")), ready_tcp=ready.get("tcp"), ready_log=ready.get("log"),
                                    cwd=s.get("cwd"), timeout_s=self.num("scene", "timeout_s", s.get("timeout_s"), 120.0)))
            if not s.get("cmd"):
                self.err("scene", f"service {i} needs a cmd")
        launch = scene_raw.get("launch") or {}
        scene = Scene(services=services, setup=[str(c) for c in _as_list(scene_raw.get("setup"))],
                      teardown=[str(c) for c in _as_list(scene_raw.get("teardown"))],
                      verify=[str(c) for c in _as_list(scene_raw.get("verify"))],
                      launch_options=[str(o) for o in _as_list(launch.get("options"))],
                      fresh=bool(launch.get("fresh", True)), start=self.actions("scene.start", scene_raw.get("start")),
                      per_walk=bool(scene_raw.get("per_walk", False)))
        o = top.get("oracles") or {}
        oracles = Oracles(log_fail=[str(r) for r in _as_list(o.get("log_fail"))],
                          unknown_screen=str(o.get("unknown_screen", "warn")),
                          settle_ms=self.num("oracles", "settle_ms", o.get("settle_ms"), 1500, int),
                          step_timeout_ms=self.num("oracles", "step_timeout_ms", o.get("step_timeout_ms"), 10000, int))
        if oracles.unknown_screen not in ("fail", "warn", "ignore"):
            self.err("oracles", "unknown_screen is fail, warn or ignore")
        for r in oracles.log_fail:
            try:
                re.compile(r)
            except re.error as e:
                self.err("oracles", f"log_fail {r!r}: {e}")
        res = top.get("resilience")
        perturbations = list(PERTURBATIONS) if res is None else [] if res is False else \
            [str(p) for p in _as_list(res.get("perturbations", list(PERTURBATIONS)) if isinstance(res, dict) else res)]
        res_expect = self.expect_map("resilience", res.get("expect")) if isinstance(res, dict) else {}
        res_lenient = self.lenient_set("resilience", res.get("lenient")) if isinstance(res, dict) else frozenset()
        for p in perturbations:
            if p not in PERTURBATIONS:
                self.err("resilience", f"unknown perturbation {p!r} (one of {', '.join(PERTURBATIONS)})")
        for where, ex in [("resilience", res_expect)] + [(f"node {n.id}", n.resilience_expect) for n in nodes.values()]:
            for p, dest in ex.items():
                if dest == "same":
                    continue
                if dest not in nodes:
                    self.err(where, f"expect {p}: unknown node {dest}")
                elif nodes[dest].pending and nodes[dest].match.empty:
                    self.err(where, f"expect {p}: {dest} is pending and has no match rule, so nobody can check it")
        start = str(top.get("start", ""))
        if not start:
            self.err(os.path.basename(root_path), "needs `start:`, the node a walk begins on")
        elif start not in nodes:
            self.err(os.path.basename(root_path), f"start: unknown node {start}")
        # Names used in guards must be something the planner or the runner can know.
        for n in nodes.values():
            for src, e in [("requires", n.requires)] + [(f"{p.name}.{v.name}", v.when) for p in n.params.values()
                                                         for v in p.values.values()]:
                if e and e.names - names_ok:
                    self.err(f"node {n.id}", f"{src} reads {sorted(e.names - names_ok)}: not a context or variable")
        for e in edges:
            if e.when and e.src in nodes:
                extra = e.when.names - names_ok - set(nodes[e.src].params)
                if extra:
                    self.err(f"edge {e.id}", f"when reads {sorted(extra)}: not a context, variable or parameter of "
                                             f"{e.src}")
        for c in constraints:
            if c.names - set(contexts):
                self.err("constraints", f"{c.source!r} reads {sorted(c.names - set(contexts))}: not a context")
        inv = top.get("inventory") or {}
        ignore: dict[str, str] = {}
        if not isinstance(inv, dict) or set(inv) - {"ignore"}:
            self.err("inventory", "takes only `ignore: {id or pattern: reason}`")
        elif inv.get("ignore") is not None:
            if not isinstance(inv["ignore"], dict):
                self.err("inventory", "ignore is a mapping of an item id or pattern to the reason")
            else:
                ignore = {str(k): str(v or "") for k, v in inv["ignore"].items()}
                for k, v in ignore.items():
                    if not v.strip():
                        self.err("inventory", f"ignore {k!r} needs a reason")
        for n in nodes.values():
            known = set(contexts) | set(n.params)
            for pair in n.interactions:
                for d in pair:
                    if d not in known:
                        self.err(f"node {n.id}", f"interactions names {d!r}, which is neither one of its params nor a "
                                                 f"context axis")
        scen_levels, scen_pairs = self.scenarios(top.get("scenarios"))
        ui_globs = self.gate_globs(top.get("gate"))
        warnings = self.warnings(top, nodes)
        if self.problems:
            raise ModelError(self.problems)
        return Model(app=app, contexts=contexts, constraints=constraints, vars=vars_, nodes=nodes, edges=edges,
                     scene=scene, oracles=oracles, perturbations=perturbations, start=start, resilience_expect=res_expect,
                     resilience_lenient=res_lenient,
                     root=os.path.dirname(os.path.abspath(root_path)), files=list(self.files),
                     inventory_ignore=ignore, warnings=warnings, scenario_levels=scen_levels,
                     scenario_pairs=scen_pairs, gate_ui_globs=ui_globs,
                     gate_code_globs=getattr(self, "code_globs", []),
                     promoted_nodes=dict(self.promoted_nodes), promoted_edges=dict(self.promoted_edges))

    def scenarios(self, raw) -> tuple[tuple, str]:
        default = (("J1", "J2", "J3", "J6"), "declared")
        if raw is None:
            return default
        if not isinstance(raw, dict) or set(raw) - {"levels", "pairs"}:
            self.err("scenarios", "takes `levels: [J1, ...]` and `pairs: declared | all | none`")
            return default
        levels = default[0]
        if "levels" in raw:
            got = _as_list(raw["levels"])
            bad = [l for l in got if l not in ("J1", "J2", "J3", "J4", "J5", "J6", "J7")]
            if bad or not got:
                self.err("scenarios", f"levels is a list of J1..J7, not {raw['levels']!r}")
            else:
                levels = tuple(l for l in ("J1", "J2", "J3", "J4", "J5", "J6", "J7") if l in got)
        pairs = raw.get("pairs", "declared")
        if pairs not in ("declared", "all", "none"):
            self.err("scenarios", f"pairs is declared, all or none, not {pairs!r}")
            pairs = "declared"
        return levels, pairs

    def gate_globs(self, raw) -> list[str]:
        if raw is None:
            return []
        if not isinstance(raw, dict) or set(raw) - {"ui_globs", "code_globs"}:
            self.err("gate", "takes `ui_globs: [glob, ...]` and `code_globs: [glob, ...]`")
            return []
        code = _as_list(raw.get("code_globs"))
        if not all(isinstance(g, str) for g in code):
            self.err("gate", "code_globs is a list of globs")
            code = []
        self.code_globs = list(code)
        globs = _as_list(raw.get("ui_globs"))
        if not all(isinstance(g, str) for g in globs):
            self.err("gate", "ui_globs is a list of globs")
            return []
        return list(globs)

    def warnings(self, top: dict, nodes: dict[str, Node]) -> list[str]:
        out = []
        # YAML 1.1 reads on/off/yes/no unquoted as booleans: the axis or value then silently becomes True/False.
        for name, raw in (top.get("contexts") or {}).items():
            vals = raw.get("values") if isinstance(raw, dict) and "values" in raw else raw
            if isinstance(name, bool):
                out.append(f"contexts: the axis {name!r} was read as a YAML boolean: quote it (on, off, yes and no "
                           f"are booleans in YAML)")
            keys = list(vals.keys()) if isinstance(vals, dict) else list(vals) if isinstance(vals, list) else []
            for v in keys:
                if isinstance(v, bool):
                    out.append(f"contexts.{name}: the value {v!r} was read as a YAML boolean (an unquoted on/off/yes/no): "
                               f"quote it")
        # A class that is chosen by a condition but never looked for on screen is only ever assumed.
        for n in nodes.values():
            if n.pending:
                continue
            for p in n.params.values():
                if any(v.when is not None for v in p.values.values()) and not any(v.observe for v in p.values.values()):
                    out.append(f"node {n.id}: param {p.name} has `when` but no `observe`: it can only ever be assumed")
        return out


def load_model(path: str, promote=None) -> Model:
    """Reads a model and everything it includes; raises ModelError listing every problem found. `promote(reason)`
    (for `nines probe`) loads the pending nodes and edges whose reason it accepts as real, when they have a `match`
    or `do` to act on, and lists them in the model's `promoted_nodes` / `promoted_edges`."""
    loader = _Loader(promote)
    loader.read(path)
    if loader.problems and not loader.files:
        raise ModelError(loader.problems)
    try:
        return loader.build(path)
    except ModelError:
        raise
    except (AttributeError, KeyError, TypeError, ValueError) as e:
        # A shape the loader did not expect (a list where a mapping goes): still the model's problem to report.
        raise ModelError(loader.problems + [f"{os.path.basename(path)}: malformed model ({type(e).__name__}: {e})"]) from e
