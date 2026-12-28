"""The planner: model -> plan. Picks the context combinations (scenes) worth running, then routes walks inside each
scene so that every obligation worth targeting is discharged by some step, at a low total step count.

Everything is deterministic: iteration is over sorted ids or model order, and the only randomness is the J7 sample,
drawn from a seeded generator over sorted ids.
"""
from __future__ import annotations

import heapq
import random
from collections import deque
from typing import Any, Iterable

from .model import EXIT, Edge, Model
from .obligations import LEVELS, Obligation, core_levels, enumerate_obligations
from .plan import Plan, ScenePlan, Step, Walk

# Bounds one breadth-first search, so a variable that grows without limit cannot hang the planner.
MAX_STATES = 20_000
_INF = float("inf")


# ----------------------------------------------------------------------------------------------- public API

def make_plan(model: Model, levels=("J1", "J2", "J3"), seed: int = 0, max_walk_steps: int = 25,
              budget_steps: int | None = None, only_nodes: set[str] | None = None,
              restart_cost: int | None = None, j7_sample: int = 200,
              perturbations: frozenset | None = None, skip: Iterable[str] | None = None,
              avoid_edges: Iterable[str] | None = None, scene_prefix: str = "s",
              only_obligations: Iterable[str] | None = None) -> Plan:
    """`skip`: obligation ids not to plan for (already covered, or known to fail: a later round of the same run).
    `avoid_edges`: edges no walk may take (they failed earlier, and a walk through one would fail there again).
    `scene_prefix`: what the plan's scene ids begin with, so the rounds of one run do not share ids.
    `only_obligations`: plan for exactly these ids (a sample drawn by the caller; no J7 sampling then).
    `levels` may name `core`: every core obligation (the scenario count), targetable ones planned; it combines with
    explicit levels (`core`, `J7`)."""
    skip = set(skip or ())
    avoid = frozenset(avoid_edges or ())
    named = set(levels)
    want_core = "core" in named
    explicit = {l for l in named if l != "core"}
    levels = [l for l in LEVELS if l in explicit or (want_core and l in core_levels(model))]
    if restart_cost is None:
        restart_cost = len(model.scene.start) + 2
    obs = enumerate_obligations(model, levels)
    everything = [o for _, o in sorted(obs.items.items())
                  if (only_nodes is None or o.node in only_nodes) and (o.level in explicit or (want_core and o.core))]

    targets = [o for o in everything if o.feasible and o.targetable and o.id not in skip]
    if perturbations is not None:
        targets = [o for o in targets if o.level != "J6" or o.spec[1] in perturbations]
    if only_obligations is not None:
        wanted = set(only_obligations)
        targets = [o for o in targets if o.id in wanted]
    j7 = [o for o in targets if o.level == "J7"]
    if only_obligations is None and len(j7) > j7_sample:
        keep = set(random.Random(seed).sample([o.id for o in j7], j7_sample))
        targets = [o for o in targets if o.level != "J7" or o.id in keep]

    assigned = _cover(targets, len(obs.combos))

    scenes: list[tuple[dict, list[Walk]]] = []
    unplanned: list[str] = []
    done: set[str] = set()
    steps_used = 0
    postman = 0
    for ci, ts in assigned:
        contexts = obs.combos[ci]
        router = _SceneRouter(model, contexts, ts, restart_cost, max_walk_steps, avoid)
        walks, left, got = router.run(budget_steps, steps_used)
        steps_used += sum(len(w.steps) for w in walks)
        unplanned.extend(left)
        done |= got
        if "J3" in levels:
            postman += postman_steps(model, contexts, _one_edge_per_obligation(model, contexts, ts), restart_cost)
        if walks:
            scenes.append((contexts, walks))

    plan = Plan(model_digest=model.digest(), seed=seed, levels=(["core"] if want_core else []) + sorted(explicit & set(LEVELS)))
    for i, (contexts, walks) in enumerate(scenes, 1):
        for j, w in enumerate(walks, 1):
            w.id = f"w{j}"
        plan.scenes.append(ScenePlan(id=f"{scene_prefix}{i}", contexts=contexts, walks=walks))

    stats_obs = {}
    for level in levels:
        of = [o for o in everything if o.level == level]
        stats_obs[level] = {"total": len(of), "feasible": sum(1 for o in of if o.feasible),
                            "planned": sum(1 for o in of if o.id in done),
                            "untargetable": sum(1 for o in of if o.feasible and not o.targetable),
                            "pending": sum(1 for o in of if o.feasible and o.pending)}
    plan.stats = {"obligations": stats_obs, "steps": plan.step_count(),
                  "walks": sum(len(s.walks) for s in plan.scenes), "postman_steps": postman,
                  "infeasible": [o.id for o in everything if not o.feasible], "unplanned": sorted(unplanned)}
    return plan


def postman_steps(model: Model, contexts: dict, edges: list[Edge], restart_cost: int) -> int:
    """The cheapest tour that takes every given edge once, starting at the start node, where each node also has an
    arc back to the start costing `restart_cost` and the final return is free. Solved as the directed postman
    problem: the required edges leave some nodes with more arcs out than in; a min-cost flow over shortest-path
    distances adds the cheapest arcs to balance them, and the walk may end anywhere (a free arc to a sink). The
    result is exact when the required edges are connected through the start, and a lower bound otherwise: the
    balance condition does not check connectivity."""
    start = model.start
    if not edges or not model.node_exists(start, contexts):
        return 0
    adj = _node_graph(model, contexts)
    for n in adj:
        if n != start:
            adj[n].append((start, restart_cost))
    reach = _dijkstra(adj, start)
    # An edge that ends the app costs its step, then a fresh launch to get back to the start.
    req = [(e.src, start if e.dst == EXIT else e.dst, 1 + (restart_cost if e.dst == EXIT else 0))
           for e in edges if e.src in reach]
    if not req:
        return 0
    base = sum(c for _, _, c in req)
    balance: dict[str, int] = {start: 1}
    for u, v, _ in req:
        balance[u] = balance.get(u, 0) - 1
        balance[v] = balance.get(v, 0) + 1
    supply = {n: b for n, b in sorted(balance.items()) if b > 0}
    demand = {n: -b for n, b in sorted(balance.items()) if b < 0}
    demand["\0sink"] = 1  # the walk ends wherever is cheapest
    dist = {n: _dijkstra(adj, n) for n in supply}
    net = _MinCostFlow()
    for n, s in supply.items():
        net.add("\0src", ("s", n), s, 0)
    for n, d in demand.items():
        net.add(("d", n), "\0dst", d, 0)
    for sn in supply:
        for dn in demand:
            c = 0 if dn == "\0sink" else dist[sn].get(dn, _INF)
            if c < _INF:
                net.add(("s", sn), ("d", dn), 10 ** 9, c)
    return int(base + net.run("\0src", "\0dst"))


# ----------------------------------------------------------------------------------------------- scene cover

def _cover(targets: list[Obligation], n_combos: int) -> list[tuple[int, list[Obligation]]]:
    """Greedy weighted set cover: each round takes the combination that can meet the most weight not yet assigned
    (lowest index on a tie) and gives it every target it can meet."""
    left = list(targets)
    out = []
    while left:
        best, best_w = None, -1.0
        for ci in range(n_combos):
            hit = [t for t in left if ci in t.real]
            if not hit:
                continue
            w = sum(t.weight for t in hit)
            if w > best_w:
                best, best_w = ci, w
        if best is None:
            break
        out.append((best, [t for t in left if best in t.real]))
        left = [t for t in left if best not in t.real]
    return out


# ----------------------------------------------------------------------------------------------- routing

def _vkey(vars: dict) -> tuple:
    # repr, not the value: variables may hold lists, and 1 must not collide with True.
    return tuple((k, repr(v)) for k, v in sorted(vars.items()))


class _Found:
    """One breadth-first search: for each target it reached, its cost and where, plus the tree to rebuild paths."""

    def __init__(self):
        self.found: dict[str, tuple[int, tuple, tuple | None]] = {}
        self.parent: dict[tuple, tuple[tuple, Edge]] = {}

    def path(self, tid: str) -> list[tuple]:
        _, key, final = self.found[tid]
        edges = []
        while key in self.parent:
            key, e = self.parent[key]
            edges.append(("edge", e))
        edges.reverse()
        return edges + ([final] if final else [])


class _Walking:
    def __init__(self, model: Model):
        self.node = model.start
        self.vars = model.initial_vars()
        self.chain: list[str] = []  # obligations of the edges taken, in order
        self.steps: list[Step] = []
        self.targets: list[str] = []
        self.ended = False


class _SceneRouter:
    def __init__(self, model: Model, contexts: dict, targets: list[Obligation], restart_cost: int, max_walk: int,
                 avoid: frozenset = frozenset()):
        self.model, self.ctx = model, contexts
        self.avoid = avoid
        self.restart_cost, self.max_walk = restart_cost, max_walk
        self.targets = {t.id: t for t in targets}
        levels = {t.level for t in targets}
        self.depth = 2 if "J7" in levels else 1 if "J5" in levels else 0
        self.at_node: dict[str, list[str]] = {}
        self.perturb_at: dict[str, list[tuple[str, str]]] = {}
        # J6 targets whose perturbation leads elsewhere than the node: the step ends its walk, so they go last
        self.ending: set[str] = set()
        self.by_edge: dict[tuple, list[str]] = {}  # an obligation or a run of them -> targets it discharges
        for t in targets:
            if t.level in ("J1", "J2", "J4"):
                self.at_node.setdefault(t.spec[0], []).append(t.id)
            elif t.level == "J6":
                self.perturb_at.setdefault(t.spec[0], []).append((t.id, t.spec[1]))
                if model.perturb_destination(t.spec[0], t.spec[1]) != t.spec[0]:
                    self.ending.add(t.id)
            else:
                self.by_edge.setdefault(tuple(t.spec), []).append(t.id)
        self._params: dict[tuple, dict] = {}
        self._steps: dict[tuple, Any] = {}
        self.remaining: dict[str, Obligation] = {}
        self.got: set[str] = set()

    # ---- the model, cached by variable state
    def params(self, node: str, vars: dict, vk: tuple) -> dict:
        k = (node, vk)
        if k not in self._params:
            self._params[k] = self.model.expected_params(node, self.ctx, vars)
        return self._params[k]

    def take(self, e: Edge, vars: dict, vk: tuple):
        """(variables, key) after the edge, or None when it is not enabled in this state."""
        k = (e.id, vk)
        if k not in self._steps:
            if e.id not in self.avoid and self.model.edge_enabled(e, self.ctx, vars):
                nv = self.model.apply(e, self.ctx, vars)
                self._steps[k] = (nv, vk if nv is vars else _vkey(nv))
            else:
                self._steps[k] = None
        return self._steps[k]

    def holds_at(self, tid: str, node: str, vars: dict, vk: tuple) -> bool:
        t = self.targets[tid]
        if t.level == "J1":
            return True
        p = self.params(node, vars, vk)
        if t.level == "J2":
            return p.get(t.spec[1]) == t.spec[2]
        return all((self.ctx[d] == v) if d in self.ctx else p.get(d) == v for d, v in t.spec[1])

    # ---- search
    def search(self, node: str, vars: dict, chain: tuple) -> _Found:
        res = _Found()
        vk = _vkey(vars)
        root = (node, vk, chain)
        states = {root: (node, vars, vk, chain)}
        dist = {root: 0}
        queue = deque([root])

        def hit(tid, cost, key, final):
            if tid in self.remaining and tid not in res.found:
                res.found[tid] = (cost, key, final)

        while queue and len(res.found) < len(self.remaining):
            key = queue.popleft()
            node, vars, vk, chain = states[key]
            d = dist[key]
            for tid in self.at_node.get(node, ()):
                if tid in self.remaining and tid not in res.found and self.holds_at(tid, node, vars, vk):
                    res.found[tid] = (d, key, None)
            for tid, pert in self.perturb_at.get(node, ()):
                hit(tid, d + 1, key, ("perturb", node, pert))
            for e in self.model.out_edges(node):
                nxt = self.take(e, vars, vk)
                if nxt is None:
                    continue
                for tid in self._edge_hits(chain, e.obligation):
                    hit(tid, d + 1, key, ("edge", e))
                if e.dst == EXIT:
                    continue
                nv, nvk = nxt
                nchain = (chain + (e.obligation,))[-self.depth:] if self.depth else ()
                nkey = (e.dst, nvk, nchain)
                if nkey not in dist and len(dist) < MAX_STATES:
                    dist[nkey] = d + 1
                    res.parent[nkey] = (key, e)
                    states[nkey] = (e.dst, nv, nvk, nchain)
                    queue.append(nkey)
        return res

    def _edge_hits(self, chain, ob: str) -> list[str]:
        out = list(self.by_edge.get((ob,), ()))
        if len(chain) >= 1:
            out += self.by_edge.get((chain[-1], ob), ())
        if len(chain) >= 2:
            out += self.by_edge.get((chain[-2], chain[-1], ob), ())
        return out

    # ---- walking
    def _strike(self, tid: str):
        if tid in self.remaining:
            del self.remaining[tid]
            self.got.add(tid)

    def _arrive(self, w: _Walking, record: list | None = None):
        vk = _vkey(w.vars)
        for tid in self.at_node.get(w.node, ()):
            if tid in self.remaining and self.holds_at(tid, w.node, w.vars, vk):
                self._strike(tid)
                if record is not None:
                    record.append(tid)

    def _advance(self, w: _Walking, action: tuple):
        if action[0] == "perturb":
            _, node, pert = action
            dest = self.model.perturb_destination(node, pert)
            w.steps.append(Step(kind="perturb", src=node, node=dest, perturb=pert))
            for tid, p in self.perturb_at.get(node, ()):
                if p == pert:
                    self._strike(tid)
            if dest != node:  # the app is no longer where the walk's state says: nothing may follow
                w.node, w.ended = dest, True
                for tid in self.at_node.get(dest, ()):  # arriving there is a J1 arrival like any other
                    if self.targets[tid].level == "J1" and tid in self.remaining:
                        self._strike(tid)
                        w.targets.append(tid)
            return
        e: Edge = action[1]
        w.steps.append(Step(kind="edge", src=w.node, node=e.dst, edge=e.id))
        for tid in self._edge_hits(tuple(w.chain[-2:]), e.obligation):
            self._strike(tid)
        w.chain.append(e.obligation)
        if e.dst == EXIT:
            w.node, w.ended = EXIT, True
            return
        w.vars = self.model.apply(e, self.ctx, w.vars)
        w.node = e.dst
        self._arrive(w)

    def run(self, budget: int | None, used: int):
        """(walks, ids left unplanned, ids discharged) for this scene; `used` is the steps earlier scenes took."""
        self.remaining = dict(sorted(self.targets.items()))
        init = self.model.initial_vars()
        start = self.search(self.model.start, init, ())
        unplanned = sorted(t for t in self.remaining if t not in start.found)
        for t in unplanned:
            del self.remaining[t]
        walks: list[Walk] = []
        cur: _Walking | None = None
        steps = 0

        def close():
            nonlocal cur, steps
            if cur is not None and (cur.steps or cur.targets):
                walks.append(Walk(id="", steps=cur.steps, targets=cur.targets))
                steps += len(cur.steps)
            cur = None

        def open_():
            nonlocal cur
            cur = _Walking(self.model)
            self._arrive(cur, cur.targets)

        while self.remaining:
            if budget is not None and used + steps + (len(cur.steps) if cur else 0) >= budget:
                break
            if cur is None or cur.ended:
                close()
                open_()
                if not self.remaining:
                    break
            fresh = not cur.steps
            found = start if fresh else self.search(
                cur.node, cur.vars, tuple(cur.chain[-self.depth:]) if self.depth else ())
            # A perturbation that leads elsewhere ends its walk, so it is taken only when the walk is about to close
            # anyway (nothing else it can still reach), or when every other target is done.
            others = [t for t in self.remaining if t in found.found and t not in self.ending]
            ends = [t for t in self.remaining if t in found.found and t in self.ending]

            def end_here() -> bool:
                room = [t for t in ends if fresh or len(cur.steps) + found.found[t][0] <= self.max_walk]
                if not room:
                    return False
                tid = min(room, key=lambda t: (found.found[t][0], t))
                cur.targets.append(tid)
                for action in found.path(tid):
                    self._advance(cur, action)
                if tid in self.remaining:
                    del self.remaining[tid]
                    unplanned.append(tid)
                return True

            if not others:
                if end_here():
                    continue
                if fresh:
                    break
                close()
                continue
            cands = others
            best = min(cands, key=lambda t: (-self.remaining[t].weight / (found.found[t][0] + 1),
                                             found.found[t][0], t))
            if not fresh:
                cost = found.found[best][0]
                if cost > start.found[best][0] + self.restart_cost or len(cur.steps) + cost > self.max_walk:
                    if end_here():
                        continue
                    close()
                    open_()
                    found = start
                    if best not in self.remaining:
                        continue
            cur.targets.append(best)
            for action in found.path(best):
                self._advance(cur, action)
            if best in self.remaining:  # the path did not discharge it: drop it rather than loop for ever
                del self.remaining[best]
                unplanned.append(best)
        close()
        unplanned.extend(self.remaining)
        return walks, sorted(unplanned), set(self.got)


# ----------------------------------------------------------------------------------------------- postman helpers

def _node_graph(model: Model, contexts: dict) -> dict[str, list[tuple[str, int]]]:
    """The nodes that exist in these contexts and an arc per edge the contexts allow; guards on variables and
    parameters are taken as satisfiable."""
    adj: dict[str, list[tuple[str, int]]] = {n: [] for n in sorted(model.nodes) if model.node_exists(n, contexts)}
    for e in model.edges:
        if not e.pending and e.src in adj and e.dst != EXIT and e.dst in adj and (e.when is None or e.when.holds(contexts, unknown=True)):
            adj[e.src].append((e.dst, 1))
    return adj


def _dijkstra(adj: dict, src: str) -> dict[str, float]:
    dist = {src: 0}
    heap = [(0, src)]
    while heap:
        d, u = heapq.heappop(heap)
        if d > dist.get(u, _INF):
            continue
        for v, c in adj.get(u, ()):
            if d + c < dist.get(v, _INF):
                dist[v] = d + c
                heapq.heappush(heap, (d + c, v))
    return dist


def _one_edge_per_obligation(model: Model, contexts: dict, targets: list[Obligation]) -> list[Edge]:
    """For each J3 target the edge that discharges it nearest the start: the planner may use any edge of a
    wildcard obligation, and the nearest one is the cheapest to reach."""
    adj = _node_graph(model, contexts)
    near = _dijkstra(adj, model.start) if model.start in adj else {}
    by_ob: dict[str, list[Edge]] = {}
    for e in model.edges:
        if not e.pending and e.src in near and model.node_exists(e.dst, contexts) and (
                e.when is None or e.when.holds(contexts, unknown=True)):
            by_ob.setdefault(e.obligation, []).append(e)
    out = []
    for t in sorted(targets, key=lambda t: t.id):
        if t.level == "J3" and by_ob.get(t.spec[0]):
            out.append(min(by_ob[t.spec[0]], key=lambda e: (near[e.src], e.id)))
    return out


class _MinCostFlow:
    """Successive shortest paths on a small network; enough for a postman's balancing problem."""

    def __init__(self):
        self.ids: dict[Any, int] = {}
        self.to: list[int] = []
        self.cap: list[int] = []
        self.cost: list[float] = []
        self.adj: list[list[int]] = []

    def _id(self, n) -> int:
        if n not in self.ids:
            self.ids[n] = len(self.adj)
            self.adj.append([])
        return self.ids[n]

    def add(self, u, v, cap: int, cost: float):
        a, b = self._id(u), self._id(v)
        for x, y, c, w in ((a, b, cap, cost), (b, a, 0, -cost)):
            self.adj[x].append(len(self.to))
            self.to.append(y)
            self.cap.append(c)
            self.cost.append(w)

    def run(self, src, dst) -> float:
        s, t = self._id(src), self._id(dst)
        total = 0.0
        while True:
            dist = [_INF] * len(self.adj)
            via = [-1] * len(self.adj)
            dist[s] = 0
            queue, inq = deque([s]), {s}
            while queue:  # Bellman-Ford with a queue: arcs have negative residual costs
                u = queue.popleft()
                inq.discard(u)
                for i in self.adj[u]:
                    if self.cap[i] > 0 and dist[u] + self.cost[i] < dist[self.to[i]]:
                        dist[self.to[i]] = dist[u] + self.cost[i]
                        via[self.to[i]] = i
                        if self.to[i] not in inq:
                            inq.add(self.to[i])
                            queue.append(self.to[i])
            if dist[t] == _INF:
                return total
            push, v = _INF, t
            while v != s:
                push = min(push, self.cap[via[v]])
                v = self.to[via[v] ^ 1]
            v = t
            while v != s:
                self.cap[via[v]] -= push
                self.cap[via[v] ^ 1] += push
                v = self.to[via[v] ^ 1]
            total += push * dist[t]
