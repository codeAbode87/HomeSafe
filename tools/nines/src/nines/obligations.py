"""The denominator: everything a model says should be exercised, counted from the model and never by hand.

  J1 screens           every node reached, recognised and its checks passed
  J2 states            every class of every entry parameter of every node
  J3 transitions       every edge (a wildcard edge declared `count: once` counts once)
  J4 parameter pairs   every pair of values of two dimensions on a node (its parameters and the scene's contexts)
  J5 transition pairs  every edge followed by an edge that can follow it: arrive by A, then do B
  J6 resilience        every node put through every perturbation
  J7 transition triples  three edges in a row

An obligation can be met only in the context combinations where its node can be reached and its guards can hold;
one that can be met in none is infeasible and leaves the denominator (it is listed, since it usually means a
mistake in the model). One whose parameter class has no `when` is untargetable: no walk can be routed to it, it is
covered when a run happens to see it, and it stays in the denominator until then.

Pending parts (a node or edge declared with `pending: reason`) are the app's screens and transitions that no walk can
reach or recognise yet. Feasibility is judged on the declared graph, pending edges and nodes included, so they and
everything behind them stay in the denominator; whether a walk could ever be routed is judged on the real graph
(pending left out). An obligation feasible only in the declared graph is `pending` and untargetable until the
pending part is made real.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, replace
from itertools import combinations
from typing import Iterable

from .model import EXIT, Model
from .trace import Event, walks

LEVELS = ("J1", "J2", "J3", "J4", "J5", "J6", "J7")
LEVEL_NAMES = {"J1": "Screens", "J2": "States", "J3": "Transitions", "J4": "Parameter pairs",
               "J5": "Transition pairs", "J6": "Resilience", "J7": "Transition triples"}


@dataclass(frozen=True)
class Obligation:
    id: str
    level: str
    weight: float
    node: str  # the node it is about (for an edge obligation: where its first edge starts)
    group: str
    combos: tuple[int, ...]  # indexes into Obligations.combos: where it can be met
    targetable: bool = True
    pending: bool = False  # feasible, but only through a pending node or edge: no walk can meet it yet
    pending_reason: str = ""  # why (the pending node's or edge's own text); empty unless pending
    real: tuple[int, ...] = ()  # the combinations where a walk can actually meet it (a subset of combos)
    # J1 (node,) | J2 (node, param, value) | J3 (edge obligation,) | J4 (node, ((dim, value), (dim, value)))
    # J5 (ob1, ob2) | J6 (node, perturbation) | J7 (ob1, ob2, ob3)
    spec: tuple = ()
    # Part of the scenario count (the headline denominator): every obligation of a level the model counts whole, and
    # of J4 the pairs a node declares as interacting (or all of them, with `pairs: all`).
    core: bool = False

    @property
    def feasible(self) -> bool:
        return bool(self.combos)


def j1(node: str) -> str:
    return f"J1:{node}"


def j2(node: str, param: str, value: str) -> str:
    return f"J2:{node}.{param}={value}"


def j3(obligation: str) -> str:
    return f"J3:{obligation}"


def j4(node: str, a: tuple[str, str], b: tuple[str, str]) -> str:
    (d1, v1), (d2, v2) = sorted([a, b])
    return f"J4:{node}|{d1}={v1}&{d2}={v2}"


def j5(ob1: str, ob2: str) -> str:
    return f"J5:{ob1}>{ob2}"


def j6(node: str, perturbation: str) -> str:
    return f"J6:{node}~{perturbation}"


def j7(ob1: str, ob2: str, ob3: str) -> str:
    return f"J7:{ob1}>{ob2}>{ob3}"


class Obligations:
    def __init__(self, model: Model, combos: list[dict], items: dict[str, Obligation], levels: tuple[str, ...]):
        self.model = model
        self.combos = combos
        self.items = items
        self.levels = levels

    def __len__(self):
        return len(self.items)

    def __contains__(self, oid: str):
        return oid in self.items

    def __getitem__(self, oid: str) -> Obligation:
        return self.items[oid]

    def of_level(self, level: str) -> list[Obligation]:
        return [o for o in self.items.values() if o.level == level]

    def feasible(self) -> list[Obligation]:
        return [o for o in self.items.values() if o.feasible]

    def core(self) -> list[Obligation]:
        """The feasible obligations that make up the scenario count."""
        return [o for o in self.items.values() if o.feasible and o.core]

    def infeasible(self) -> list[Obligation]:
        return [o for o in self.items.values() if not o.feasible]

    def tally(self, covered_ids: Iterable[str]) -> dict[str, dict[str, int]]:
        """Per level: total (feasible obligations: the denominator), covered, infeasible (left out), untargetable
        (in the denominator, but no walk can be routed to them; pending ones are counted here too), pending (the
        feasible ones that wait on a pending node or edge) and untargetable_covered."""
        got = set(covered_ids)
        out = {}
        for level in self.levels:
            obs = self.of_level(level)
            feas = [o for o in obs if o.feasible]
            out[level] = {
                "total": len(feas),
                "covered": sum(1 for o in feas if o.id in got),
                "infeasible": len(obs) - len(feas),
                "untargetable": sum(1 for o in feas if not o.targetable),
                "pending": sum(1 for o in feas if o.pending),
                "untargetable_covered": sum(1 for o in feas if not o.targetable and o.id in got),
            }
        return out


def core_levels(model: Model) -> tuple[str, ...]:
    """The levels whose obligations the scenario count draws on: the ones counted whole, and J4 when pairs count."""
    need = set(model.scenario_levels)
    if model.scenario_pairs != "none":
        need.add("J4")
    return tuple(l for l in LEVELS if l in need)


def is_core(model: Model, o: Obligation) -> bool:
    if o.level in model.scenario_levels:
        return True
    if o.level != "J4":
        return False
    if model.scenario_pairs == "all":
        return True
    if model.scenario_pairs == "none":
        return False
    node = model.nodes.get(o.node)
    return bool(node and tuple(sorted(d for d, _ in o.spec[1])) in node.interactions)


def _seeds(model: Model, contexts: dict, declared: bool) -> list[str]:
    """Where reachability starts. A declared pending node is a seed wherever it exists: its reason already says why
    no walk gets there, and demanding a pending edge too would only make authors invent one."""
    seeds = [model.start] if model.node_exists(model.start, contexts) else []
    if declared:
        seeds += [n for n in sorted(model.nodes) if model.nodes[n].pending and n not in seeds
                  and model.node_exists(n, contexts)]
    return seeds


def _spread(model: Model, contexts: dict, declared: bool) -> dict[str, "object"]:
    """Breadth-first from the seeds: node -> the edge it was first reached by (None for a seed)."""
    parent: dict = {s: None for s in _seeds(model, contexts, declared)}
    todo = deque(parent)
    while todo:
        n = todo.popleft()
        for e in model.out_edges(n):
            if e.dst == EXIT or e.dst in parent or (e.pending and not declared):
                continue
            if model.node_exists(e.dst, contexts) and (e.when is None or e.when.holds(contexts, unknown=True)):
                parent[e.dst] = e
                todo.append(e.dst)
    return parent


def reachable_nodes(model: Model, contexts: dict, declared: bool = False) -> set[str]:
    """The nodes a walk could reach from the start in these contexts, taking every guard that depends on something
    other than the contexts (a variable, a parameter) as satisfiable. Pending edges and nodes are left out, unless
    `declared`: then they count, and a pending node is reachable wherever it exists."""
    reach = set(_spread(model, contexts, declared))
    return reach if declared else {n for n in reach if not model.nodes[n].pending}


UNREACHABLE = "unreachable without a pending edge"


def enumerate_obligations(model: Model, levels: Iterable[str] = LEVELS) -> Obligations:
    """`levels` may also name `core`: the levels the scenario count draws on (every obligation carries its `core`
    flag whatever was asked for)."""
    levels = set(levels)
    if "core" in levels:
        levels |= set(core_levels(model))
    levels = tuple(l for l in LEVELS if l in levels)
    combos = model.context_combos()
    spreads = [_spread(model, c, True) for c in combos]
    reach = [set(sp) for sp in spreads]  # declared: what the denominator is built on
    # A combination with a pending context value (a window size nobody has run yet) has no real reachability at all.
    held = [model.combo_pending(c) for c in combos]
    real = [set() if held[i] else reachable_nodes(model, c) for i, c in enumerate(combos)]
    all_combos = range(len(combos))
    items: dict[str, Obligation] = {}
    met: dict[str, set[int]] = {}  # obligation id -> the combinations where real reachability alone meets it
    why: dict[str, str] = {}

    def why_unreal(nid: str, ci: int) -> str:
        """Why `nid` is not really reachable in combination ci: the first pending thing on the declared path to it."""
        sp = spreads[ci]
        if model.nodes[nid].pending:
            return model.nodes[nid].pending
        if held[ci]:
            return held[ci]
        path = []
        while nid in sp and sp[nid] is not None:
            path.append(sp[nid])
            nid = sp[nid].src
        for e in reversed(path):
            if e.pending:
                return e.pending
        return UNREACHABLE

    def add(o: Obligation, real_combos: Iterable[int], reason: str = ""):
        if o.id not in items:
            items[o.id] = o
            met[o.id] = set(real_combos)
            why[o.id] = reason

    def node_combos(nid: str) -> tuple[int, ...]:
        return tuple(i for i in all_combos if nid in reach[i])

    def node_real(nid: str) -> tuple[int, ...]:
        return tuple(i for i in all_combos if nid in real[i])

    def node_why(nid: str, nc: tuple[int, ...]) -> str:
        return why_unreal(nid, nc[0]) if nc else ""

    def edge_combos(e) -> set[int]:
        return {i for i in all_combos if e.src in reach[i] and model.node_exists(e.dst, combos[i])
                and (e.when is None or e.when.holds(combos[i], unknown=True))}

    def edge_real(e) -> set[int]:
        return set() if e.pending else {i for i in all_combos if e.src in real[i] and model.node_exists(e.dst, combos[i])
                                        and (e.when is None or e.when.holds(combos[i], unknown=True))}

    def edge_why(e, ec: set[int]) -> str:
        return e.pending or (why_unreal(e.src, min(ec)) if ec else "")

    # Edges by the obligation they discharge.
    by_ob: dict[str, list] = {}
    for e in model.edges:
        by_ob.setdefault(e.obligation, []).append(e)
    ecombos = {e.id: edge_combos(e) for e in model.edges}
    ereal = {e.id: edge_real(e) for e in model.edges}

    for n in model.nodes.values():
        nc, nr = node_combos(n.id), set(node_real(n.id))
        reason = node_why(n.id, nc)
        if "J1" in levels:
            add(Obligation(j1(n.id), "J1", n.weight, n.id, n.group, nc, True, spec=(n.id,)), nr, reason)
        value_combos: dict[tuple[str, str], tuple[int, ...]] = {}
        for p in n.params.values():
            for v in p.values.values():
                holds = lambda i: v.when is None or v.when.holds(combos[i], unknown=True)  # noqa: E731
                vc = tuple(i for i in nc if holds(i))
                value_combos[(p.name, v.name)] = vc
                if "J2" in levels:
                    add(Obligation(j2(n.id, p.name, v.name), "J2", n.weight, n.id, n.group, vc, v.when is not None,
                                   spec=(n.id, p.name, v.name)), [i for i in vc if i in nr], reason)
        if "J4" in levels:
            dims: list[tuple[str, str, tuple[int, ...], bool]] = []  # dim, value, combos, targetable
            for axis in sorted(model.contexts):
                for val in model.contexts[axis].values:
                    dims.append((axis, val, tuple(i for i in nc if combos[i].get(axis) == val), True))
            for p in n.params.values():
                for v in p.values.values():
                    dims.append((p.name, v.name, value_combos[(p.name, v.name)], v.when is not None))
            for (d1, v1, c1, t1), (d2, v2, c2, t2) in combinations(dims, 2):
                if d1 == d2:
                    continue
                both = tuple(sorted(set(c1) & set(c2)))
                add(Obligation(j4(n.id, (d1, v1), (d2, v2)), "J4", n.weight * 0.5, n.id, n.group, both, t1 and t2,
                               spec=(n.id, tuple(sorted([(d1, v1), (d2, v2)])))), [i for i in both if i in nr], reason)
        if "J6" in levels:
            for pert in model.perturbations:
                if pert not in n.resilience_skip:
                    add(Obligation(j6(n.id, pert), "J6", n.weight * 0.5, n.id, n.group, nc, True, spec=(n.id, pert)),
                        nr, reason)

    def ob_weight(ob: str) -> float:
        return max(e.weight * model.nodes[e.src].weight for e in by_ob[ob])

    if "J3" in levels:
        for ob, es in by_ob.items():
            c = tuple(sorted(set().union(*[ecombos[e.id] for e in es])))
            r = set().union(*[ereal[e.id] for e in es])
            reason = next((edge_why(e, ecombos[e.id]) for e in sorted(es, key=lambda e: e.id) if ecombos[e.id]), "")
            add(Obligation(j3(ob), "J3", ob_weight(ob), es[0].src, es[0].group, c, True, spec=(ob,)), r, reason)

    def chain(oid: str, level: str, weight: float, es: list, spec: tuple):
        """A run of edges: declared where every edge can be taken in sequence, real where every one is real."""
        c = set.intersection(*[ecombos[e.id] for e in es])
        r = set.intersection(*[ereal[e.id] for e in es])
        prev = items.get(oid)
        merged = tuple(sorted(set(prev.combos) | c)) if prev else tuple(sorted(c))
        if prev:
            met[oid] |= r
            if not why[oid] and c:
                why[oid] = next((e.pending for e in es if e.pending), "") or why_unreal(es[0].src, min(c))
        else:
            met[oid] = set(r)
            why[oid] = (next((e.pending for e in es if e.pending), "") or why_unreal(es[0].src, min(c))) if c else ""
        items[oid] = Obligation(oid, level, weight, es[0].src, es[0].group, merged, True, spec=spec)

    if "J5" in levels or "J7" in levels:
        for e1 in model.edges:
            if e1.dst == EXIT:
                continue
            for e2 in model.out_edges(e1.dst):
                if "J5" in levels:
                    chain(j5(e1.obligation, e2.obligation), "J5",
                          (ob_weight(e1.obligation) + ob_weight(e2.obligation)) * 0.25, [e1, e2],
                          (e1.obligation, e2.obligation))
                if "J7" in levels and e2.dst != EXIT:
                    for e3 in model.out_edges(e2.dst):
                        chain(j7(e1.obligation, e2.obligation, e3.obligation), "J7", 0.25, [e1, e2, e3],
                              (e1.obligation, e2.obligation, e3.obligation))

    # Pending: feasible in the declared graph, met in no combination by real edges alone.
    for oid, o in list(items.items()):
        got = tuple(sorted(set(o.combos) & met[oid]))
        if o.combos and not got:
            only_held = next((held[i] for i in o.combos if held[i]), "") if all(held[i] for i in o.combos) else ""
            items[oid] = replace(o, targetable=False, pending=True, core=is_core(model, o),
                                 pending_reason=only_held or why[oid] or UNREACHABLE)
        else:
            items[oid] = replace(o, real=got, core=is_core(model, o))
    return Obligations(model, combos, items, levels)


def covered(model: Model, events: Iterable[Event], count_assumed: bool = True) -> set[str]:
    """The obligation ids a trace discharged. Only what passed counts: an arrival that was recognised and whose
    checks held, an edge that led where the model says, a perturbation the screen survived. With
    count_assumed=False a parameter class the runner took from its `when` rather than saw does not count."""
    out: set[str] = set()
    for start, evs in walks(events):
        ctx = dict(start.contexts or {})
        chain: list[str] = []  # the obligations of the edges taken in a row, all passing
        for e in evs:
            if e.kind == "arrive":
                if not (e.ok and e.node and e.node in model.nodes):
                    chain = []
                    continue
                out.add(j1(e.node))
                dims = set(ctx.items())
                for p, v in (e.params or {}).items():
                    if v is None or (not count_assumed and p in (e.assumed or [])):
                        continue
                    out.add(j2(e.node, p, v))
                    dims.add((p, v))
                for a, b in combinations(sorted(dims), 2):
                    if a[0] != b[0]:
                        out.add(j4(e.node, a, b))
            elif e.kind == "edge":
                if not (e.ok and e.edge):
                    chain = []
                    continue
                try:
                    ob = model.edge(e.edge).obligation
                except KeyError:
                    chain = []
                    continue
                out.add(j3(ob))
                chain.append(ob)
                if len(chain) >= 2:
                    out.add(j5(chain[-2], chain[-1]))
                if len(chain) >= 3:
                    out.add(j7(chain[-3], chain[-2], chain[-1]))
            elif e.kind == "perturb":
                if e.ok and e.node and e.perturb:
                    out.add(j6(e.node, e.perturb))
    return out
