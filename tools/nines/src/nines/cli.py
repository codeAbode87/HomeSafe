"""The `nines` command: check a model, plan walks, run them, report coverage, and keep the model honest.

    nines check MODEL                      load the model and count its obligations
    nines plan MODEL -o plan.json          the cheapest walks that cover the chosen levels
    nines run MODEL plan.json --apk APK    run them on a device; writes the trace and the report
    nines test MODEL --apk APK             plan, run and report in one go
    nines look MODEL --at NODE             walk to a node and print what is on screen there
    nines report MODEL TRACE...            coverage from any traces; --baseline makes it a ratchet
    nines crawl APK --out DIR              apksim's crawler: the app's screens with no model at all
    nines import-crawl crawl.json -o M     a draft model from a crawl
    nines reconcile MODEL crawl.json       what the crawl found that the model does not know
    nines calibrate MODEL plan.json        seeded faults: how many the walks catch
    nines audit MODEL --inventory FILE     what the app has that no node covers (the denominator's blind spots)
    nines gate MODEL --inventory FILE      the pull-request check: new or changed screens come with verified coverage
    nines nightly MODEL --apk APK          the unattended run: core plan, a depth sample, crawl, audit, one summary
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass, field
from typing import Iterable

from .model import Model, ModelError, load_model
from .obligations import LEVEL_NAMES, LEVELS, enumerate_obligations
from .plan import Plan


def _levels(text: str) -> tuple[str, ...]:
    """`J1,J2,J3`, or `J3` for everything up to it (`J3+` is not needed: a level implies the ones below), or `core`:
    the scenario count's own obligations (what the model's `scenarios` says), alone or beside levels (`core,J7`)."""
    parts = [p.strip().upper() for p in text.split(",") if p.strip()]
    for p in parts:
        if p not in LEVELS and p != "CORE":
            raise argparse.ArgumentTypeError(f"{p} is not a level ({', '.join(LEVELS)}, or core)")
    if parts == ["CORE"]:
        return ("core",)
    if len(parts) == 1:
        return LEVELS[:LEVELS.index(parts[0]) + 1]
    return (("core",) if "CORE" in parts else ()) + tuple(l for l in LEVELS if l in parts)


def _load(path: str) -> Model:
    try:
        return load_model(path)
    except ModelError as e:
        print(f"nines: {path} has {len(e.problems)} problem(s):", file=sys.stderr)
        for p in e.problems:
            print(f"  {p}", file=sys.stderr)
        sys.exit(2)


def _apk(model: Model, args) -> str:
    apk = getattr(args, "apk", None) or (os.path.join(model.root, model.app.apk) if model.app.apk else "")
    if not apk:
        sys.exit("nines: no APK: pass --apk, or set app.apk in the model")
    if args.device == "apksim" and not os.path.exists(apk):
        sys.exit(f"nines: no APK at {apk}")
    return apk


def _device_factory(model: Model, args):
    if args.device == "apksim":
        from .devices.apksim import ApksimDevice
        return lambda i: ApksimDevice(headless=not getattr(args, "headed", False))
    from .devices.adb import AdbDevice
    if not model.app.package:
        sys.exit("nines: the adb executor needs app.package in the model")
    return lambda i: AdbDevice(serial=getattr(args, "serial", None), package=model.app.package)


def _add_device(p):
    p.add_argument("--device", choices=("apksim", "adb"), default="apksim", help="the executor (default apksim)")
    p.add_argument("--serial", help="adb: the device's serial")
    p.add_argument("--headed", action="store_true", help="apksim: show the window")


def _add_plan_options(p):
    p.add_argument("--levels", type=_levels, default=("core",),
                   help="what to plan for: `core` (the scenario count: every targetable obligation the model counts), "
                        "one level (it and those below: J3 is J1,J2,J3), or a list (`core,J7`) (default core)")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--max-walk-steps", type=int, default=25)
    p.add_argument("--budget-steps", type=int, help="stop planning at this many steps, most valuable first")
    p.add_argument("--only-nodes", help="comma-separated node ids: plan only what concerns them")
    p.add_argument("--changed", nargs="*", metavar="PATH",
                   help="changed source files: plan only the nodes whose `sources` match them")


def _make_plan(model: Model, args, skip=(), avoid_edges=(), scene_prefix: str = "s") -> Plan:
    from .planner import make_plan
    only = None
    if args.only_nodes:
        only = {n.strip() for n in args.only_nodes.split(",") if n.strip()}
        unknown = only - set(model.nodes)
        if unknown:
            sys.exit(f"nines: --only-nodes: unknown node(s) {', '.join(sorted(unknown))}")
    levels = tuple(args.levels)
    if args.changed is not None:
        import fnmatch
        hit = model.nodes_for_sources(args.changed)
        owned = [g for n in model.nodes.values() for g in n.sources]
        loose = [c for c in args.changed if any(fnmatch.fnmatch(c, g) for g in model.gate_code_globs)
                 and not any(fnmatch.fnmatch(c, g) for g in owned)]
        if loose:
            # App code no screen owns (a view model, the data layer): nothing says what it reaches, so every screen
            # and transition is walked once. The deeper levels stay with the nightly.
            only = None if not args.only_nodes else only
            levels = tuple(l for l in ("J1", "J2", "J3") )
            if scene_prefix == "s":
                print(f"nines: {len(loose)} changed file(s) of app code belong to no screen: running every screen "
                      f"and transition (J1-J3)")
        else:
            only = hit if only is None else only | hit
            if scene_prefix == "s":
                print(f"nines: {len(args.changed)} changed file(s) reach {len(hit)} node(s)")
    return make_plan(model, levels=levels, seed=args.seed, max_walk_steps=args.max_walk_steps,
                     budget_steps=args.budget_steps, only_nodes=only,
                     perturbations=frozenset(_device_factory(model, args)(0).perturbations),
                     skip=skip, avoid_edges=avoid_edges, scene_prefix=scene_prefix)


def _print_plan(plan: Plan):
    st = plan.stats
    print(f"plan: {len(plan.scenes)} scene(s), {st.get('walks', sum(len(s.walks) for s in plan.scenes))} walk(s), "
          f"{st.get('steps', plan.step_count())} step(s)"
          + (f" (the postman optimum for the transitions alone: {st['postman_steps']})" if st.get("postman_steps") else ""))
    for level, o in (st.get("obligations") or {}).items():
        print(f"  {level} {LEVEL_NAMES.get(level, ''):<19} planned {o.get('planned', 0)} of {o.get('feasible', 0)}"
              + (f", {o['untargetable']} only by luck" if o.get("untargetable") else ""))
    if st.get("infeasible"):
        print(f"  {len(st['infeasible'])} obligation(s) can never be met (see the plan's stats.infeasible)")
    if st.get("unplanned"):
        print(f"  {len(st['unplanned'])} target(s) left unplanned (unreachable, or past the budget)")


def _scenario_line(rep: dict) -> str:
    sc = rep["scenarios"]
    return (f"  scenarios ({_scenario_text(sc)})   {sc['covered']:>5} / {sc['total']:<5} {sc['percent']:>6.2f} %, "
            f"{sc['pending']} pending, target {sc['target']:g} %")


def _scenario_text(sc: dict) -> str:
    from .report import _scenario_label
    return _scenario_label(sc)


def _write_reports(model: Model, events, out: str, plan: Plan | None, args) -> dict:
    from . import report as R
    target = getattr(args, "target", None)
    rep = R.build_report(model, events, plan=plan, jacoco=getattr(args, "jacoco", None),
                         ui_globs=getattr(args, "ui_glob", None) or None,
                         target=R.DEFAULT_TARGET if target is None else target)
    os.makedirs(out, exist_ok=True)
    R.write_json(rep, os.path.join(out, "coverage.json"))
    R.write_markdown(rep, os.path.join(out, "coverage.md"))
    R.write_html(rep, os.path.join(out, "coverage.html"))
    R.write_junit(events, os.path.join(out, "junit.xml"))
    for level in LEVELS:
        l = rep["levels"][level]
        print(f"  {level} {LEVEL_NAMES[level]:<19} {l['covered']:>5} / {l['total']:<5} {l['percent']:>5.1f} %")
    print(_scenario_line(rep))
    print(f"  level reached: J{rep['level_reached']}   report: {os.path.join(out, 'coverage.html')}")
    return rep


def _gate(rep: dict, args) -> int:
    """The ratchet and the floors: 1 when coverage fell against the baseline or a level is under its floor."""
    from . import report as R
    bad = []
    if getattr(args, "baseline", None):
        with open(args.baseline) as f:
            bad += R.ratchet(rep, json.load(f), tolerance=args.tolerance)
    for floor in getattr(args, "fail_under", None) or []:
        level, _, pct = floor.partition("=")
        level = level.strip().upper()
        if level == "SCENARIOS" and pct:
            if rep["scenarios"]["percent"] < float(pct):
                bad.append(f"scenarios ({_scenario_text(rep['scenarios'])}) are at {rep['scenarios']['percent']:.2f} %, under the floor of "
                           f"{float(pct):.1f} %")
            continue
        if level not in LEVELS or not pct:
            sys.exit(f"nines: --fail-under takes LEVEL=PERCENT (or scenarios=PERCENT), not {floor!r}")
        if rep["levels"][level]["percent"] < float(pct):
            bad.append(f"{level} is at {rep['levels'][level]['percent']:.1f} %, under the floor of {float(pct):.1f} %")
    for b in bad:
        print(f"nines: {b}", file=sys.stderr)
    return 1 if bad else 0


def _add_gate(p):
    p.add_argument("--baseline", help="an earlier coverage.json: fail when coverage fell against it")
    p.add_argument("--tolerance", type=float, default=0.0, help="percentage points a level may drop (default 0)")
    p.add_argument("--fail-under", action="append", metavar="LEVEL=PERCENT",
                   help="a floor for a level, or for `scenarios` (the core obligations together) (repeatable)")
    p.add_argument("--target", type=float, metavar="PCT",
                   help="the scenario coverage the report is measured against (default 99.9)")
    p.add_argument("--jacoco", help="a JaCoCo XML report of the same run (apksim: instrument.py --coverage)")
    p.add_argument("--ui-glob", action="append", metavar="GLOB",
                   help="class names (with /) that are UI: those no walk ran are listed (repeatable)")


# ------------------------------------------------------------------------------------------------- commands

def cmd_check(args) -> int:
    model = _load(args.model)
    obs = enumerate_obligations(model)
    tally = obs.tally(())
    for w in model.warnings:
        print(f"warning: {w}")
    print(f"{args.model}: {len(model.nodes)} node(s), {len(model.edges)} edge(s), "
          f"{len(obs.combos)} context combination(s), model {model.digest()}")
    for level in LEVELS:
        t = tally[level]
        extra = "".join([f", {t['infeasible']} infeasible" if t["infeasible"] else "",
                         f", {t['untargetable'] - t['pending']} only by luck" if t["untargetable"] - t["pending"] else ""])
        print(f"  {level} {LEVEL_NAMES[level]:<19} {t['total']:>6}, {t['pending']} pending{extra}")
    from .report import scenario_label
    core = obs.core()
    print(f"scenarios ({scenario_label(model.scenario_levels, model.scenario_pairs)}): {len(core)}, "
          f"{sum(1 for o in core if o.pending)} pending")
    inf = obs.infeasible()
    if inf and args.verbose:
        print("infeasible (no context combination can meet them):")
        for o in sorted(inf, key=lambda o: o.id):
            print(f"  {o.id}")
    pend = [o for o in obs.feasible() if o.pending]
    if pend and args.verbose:
        print("pending (counted, but no walk can meet them yet):")
        for o in sorted(pend, key=lambda o: o.id):
            print(f"  {o.id}   {o.pending_reason}")
    return 0


def cmd_obligations(args) -> int:
    model = _load(args.model)
    obs = enumerate_obligations(model, args.levels)
    rows = sorted(obs.items.values(), key=lambda o: (o.level, o.id))
    if "core" in args.levels:
        rows = [o for o in rows if o.core or o.level in args.levels]
    if args.json:
        json.dump([{"id": o.id, "level": o.level, "node": o.node, "group": o.group, "weight": o.weight,
                    "feasible": o.feasible, "core": o.core, "targetable": o.targetable, "pending": o.pending,
                    "pending_reason": o.pending_reason} for o in rows], sys.stdout, indent=1)
        print()
    else:
        for o in rows:
            print(o.id + ("" if o.feasible else "   (infeasible)")
                  + (f"   (pending: {o.pending_reason})" if o.pending else "" if o.targetable else "   (only by luck)"))
    return 0


def cmd_plan(args) -> int:
    model = _load(args.model)
    plan = _make_plan(model, args)
    plan.save(args.output)
    _print_plan(plan)
    print(f"wrote {args.output}")
    return 0


def execute_plan(model: Model, plan: Plan, apk: str, device_factory, out: str, jobs: int = 1,
                 only_walks: set | None = None, keep_going: bool = True):
    """Runs one plan into `out`; returns the run's result and its events."""
    from .runner import RunOptions, run_plan
    from .trace import read_traces
    if plan.model_digest != model.digest():
        print(f"nines: the plan was made from model {plan.model_digest}, this is {model.digest()}: plan again if "
              f"steps fail for no reason", file=sys.stderr)
    os.makedirs(out, exist_ok=True)
    result = run_plan(model, plan, RunOptions(out_dir=out, apk=apk, device_factory=device_factory, jobs=jobs,
                                              only_walks=only_walks, keep_going=keep_going))
    by = {}
    for w in result.walks:
        by[w.status] = by.get(w.status, 0) + 1
    print("walks: " + (", ".join(f"{n} {s}" for s, n in sorted(by.items())) or "none"))
    for w in result.walks:
        if w.status in ("failed", "crashed"):
            print(f"  {w.scene}/{w.walk} {w.status} at step {w.steps_run} of {w.steps_total}: "
                  + "; ".join(w.failures)[:400])
    return result, read_traces([result.trace_path])


def _execute(model: Model, plan: Plan, args, out: str):
    return execute_plan(model, plan, _apk(model, args), _device_factory(model, args), out, jobs=args.jobs,
                        only_walks=set(args.walk) if args.walk else None, keep_going=not args.fail_fast)


def cmd_run(args) -> int:
    model = _load(args.model)
    plan = Plan.load(args.plan)
    result, events = _execute(model, plan, args, args.out)
    rep = _write_reports(model, events, args.out, plan, args)
    return 0 if result.ok and not _gate(rep, args) else 1


def _known_bad(model: Model, events) -> tuple[set[str], set[str]]:
    """What a run showed to be broken: (obligations not worth planning for again, edges a later walk must not
    take). A perturbation a node did not survive, an edge that led elsewhere, and every way into a node whose
    checks failed: a walk through any of them would only fail there again."""
    from .obligations import j1, j3, j6
    skip, avoid = set(), set()
    for e in events:
        if e.kind == "perturb" and e.ok is False and e.node and e.perturb:
            skip.add(j6(e.node, e.perturb))
        elif e.kind == "edge" and e.ok is False and e.edge:
            avoid.add(e.edge)
            try:
                skip.add(j3(model.edge(e.edge).obligation))
            except KeyError:
                pass
        elif e.kind == "arrive" and e.ok is False and e.node in model.nodes and (e.via or "").split(":")[0] != "perturb":
            skip.add(j1(e.node))
            avoid |= {x.id for x in model.edges if x.dst == e.node}
    return skip, avoid


@dataclass
class Rounds:
    events: list
    ok: bool
    first_plan: Plan | None
    plans: list = field(default_factory=list)
    walks: list = field(default_factory=list)  # every WalkResult of every round


def run_rounds(model: Model, make_plan, execute, out: str, rounds: int = 6, scene_prefix: str = "s",
               skip: Iterable[str] = (), say=print) -> Rounds:
    """Plan, run, and plan again for what a failed walk left behind, until a round has nothing left to try or adds
    nothing: one failure costs its own obligation, not everything planned after it.

    `make_plan(skip, avoid_edges, scene_prefix) -> Plan` and `execute(plan, out) -> (RunResult, events)` are the two
    things that differ between callers (`nines test`, `nines nightly`); `skip` seeds what is not worth planning for
    (already covered). Round n > 1 writes into `out/round-n`, with scenes called `r<n>s<i>`."""
    from .obligations import covered
    os.makedirs(out, exist_ok=True)
    # An earlier run's later rounds must not be read as this run's: a folder holds one run.
    import glob
    import shutil
    for old in glob.glob(os.path.join(out, "round-*")):
        shutil.rmtree(old, ignore_errors=True)
    res = Rounds(events=[], ok=True, first_plan=None)
    skip = set(skip)
    avoid: set[str] = set()
    for rnd in range(1, max(1, rounds) + 1):
        plan = make_plan(skip, avoid, scene_prefix if rnd == 1 else f"r{rnd}{scene_prefix}")
        if rnd > 1:
            if not plan.step_count():
                break
            say(f"round {rnd}: {len(plan.scenes)} scene(s), {sum(len(s.walks) for s in plan.scenes)} walk(s), "
                f"{plan.step_count()} step(s) for what the failures left")
        else:
            res.first_plan = plan
            _print_plan(plan)
        rout = out if rnd == 1 else os.path.join(out, f"round-{rnd}")
        os.makedirs(rout, exist_ok=True)
        plan.save(os.path.join(rout, "plan.json"))
        res.plans.append(plan)
        known = len(skip) + len(avoid)
        result, new = execute(plan, rout)
        res.events += new
        res.walks += list(result.walks)
        res.ok = res.ok and result.ok
        bad_skip, bad_avoid = _known_bad(model, res.events)
        skip, avoid = set(skip) | covered(model, res.events) | bad_skip, bad_avoid
        # Another round is worth it only if this one taught something: more covered, or more known to be broken.
        if result.ok or len(skip) + len(avoid) == known:
            break
    return res


def cmd_test(args) -> int:
    model = _load(args.model)
    res = run_rounds(model, lambda skip, avoid, prefix: _make_plan(model, args, skip=skip, avoid_edges=avoid,
                                                                  scene_prefix=prefix),
                     lambda plan, out: _execute(model, plan, args, out), args.out, args.rounds)
    rep = _write_reports(model, res.events, args.out, res.first_plan, args)
    return 0 if res.ok and not _gate(rep, args) else 1


def _declared_edge(model: Model, eid: str) -> str:
    """The id an edge was declared with: `id@src` and `id#n` are its expansions."""
    return eid.split("#", 1)[0].split("@", 1)[0]


def probe_verdicts(model: Model, events) -> dict:
    """What a probe run showed of each promoted node and edge: verified (reached and recognised, every try), failed
    (every try failed), mixed, or unreached. {"nodes": {id: {verdict, failures}}, "edges": {...}}."""
    seen: dict[tuple[str, str], dict] = {}
    for k, ids in (("nodes", model.promoted_nodes), ("edges", model.promoted_edges)):
        for i in ids:
            seen[(k, i)] = {"ok": 0, "bad": 0, "failures": []}
    for e in events:
        if e.kind == "arrive" and e.node and ("nodes", e.node) in seen and e.ok:
            seen[("nodes", e.node)]["ok"] += 1
        elif e.kind == "edge" and e.edge:
            key = ("edges", _declared_edge(model, e.edge))
            hit = [key] if key in seen else []
            if e.dst and ("nodes", e.dst) in seen and not e.ok:
                hit.append(("nodes", e.dst))  # the screen it should have led to was not recognised there
            for h in hit:
                seen[h]["ok" if e.ok else "bad"] += 1 if (h[0] == "edges" or not e.ok) else 0
                if not e.ok:
                    seen[h]["failures"] += [f for f in (e.failures or []) if f not in seen[h]["failures"]][:3]
    out: dict = {"nodes": {}, "edges": {}}
    for (k, i), v in sorted(seen.items()):
        verdict = ("mixed" if v["ok"] and v["bad"] else "verified" if v["ok"] else "failed" if v["bad"] else "unreached")
        if k == "nodes" and verdict == "mixed":
            verdict = "verified"  # recognised when reached; the edges that missed it carry their own verdicts
        src = (model.promoted_nodes if k == "nodes" else model.promoted_edges)[i]
        out[k][i] = {"verdict": verdict, "file": src[0], "reason": src[1], "failures": v["failures"][:3]}
    return out


def unpend(path: str, kind: str, item: str) -> bool:
    """Removes `pending:` from one node (a block under `nodes:`) or one edge (a flow mapping with `id:`) of a model
    file, leaving every other line as it was. False when the item's pending could not be found."""
    import re
    with open(path) as f:
        lines = f.readlines()
    if kind == "nodes":
        head = re.compile(rf"^(\s*){re.escape(item)}:\s*(#.*)?$")
        for i, line in enumerate(lines):
            m = head.match(line)
            if not m:
                continue
            ind = len(m.group(1))
            for j in range(i + 1, len(lines)):
                l = lines[j]
                if l.strip() and len(l) - len(l.lstrip()) <= ind:
                    break
                if re.match(r"^\s*pending:\s", l) and len(l) - len(l.lstrip()) > ind:
                    del lines[j]
                    with open(path, "w") as f:
                        f.writelines(lines)
                    return True
            return False
        return False
    pat = re.compile(r",\s*pending:\s*(\"[^\"]*\"|'[^']*'|[^,}]*)")
    for i, line in enumerate(lines):
        if re.search(rf"[{{,]\s*id:\s*['\"]?{re.escape(item)}['\"]?\s*[,}}]", line) and pat.search(line):
            lines[i] = pat.sub("", line, count=1)
            with open(path, "w") as f:
                f.writelines(lines)
            return True
    return False


def cmd_probe(args) -> int:
    """Loads the pending items whose reason contains --reason as real, walks every one of them, and says which held:
    how a guessed selector from the source becomes a verified one without a person reading each screen."""
    try:
        model = load_model(args.model, promote=lambda r: args.reason in r)
    except ModelError as e:
        sys.exit(f"nines: {e}")
    if not model.promoted_nodes and not model.promoted_edges:
        print(f"nines: nothing pending with a reason containing {args.reason!r} has a match or do to try")
        return 0
    only = set(model.promoted_nodes)
    for e in model.edges:
        if _declared_edge(model, e.id) in model.promoted_edges:
            only |= {e.src} | ({e.dst} if e.dst in model.nodes else set())
    args.only_nodes = ",".join(sorted(only))
    args.levels = ["J1", "J3"]
    args.changed = None
    print(f"probe: {len(model.promoted_nodes)} node(s) and {len(model.promoted_edges)} edge(s) loaded as real")
    res = run_rounds(model, lambda skip, avoid, prefix: _make_plan(model, args, skip=skip, avoid_edges=avoid,
                                                                  scene_prefix=prefix),
                     lambda plan, out: _execute(model, plan, args, out), args.out, args.rounds)
    verdicts = probe_verdicts(model, res.events)
    with open(os.path.join(args.out, "probe.json"), "w") as f:
        json.dump(verdicts, f, indent=1)
    tally: dict[str, int] = {}
    for k in ("nodes", "edges"):
        for i, v in verdicts[k].items():
            tally[v["verdict"]] = tally.get(v["verdict"], 0) + 1
            if v["verdict"] != "verified":
                print(f"  {v['verdict']:<9} {k[:-1]} {i}" + (f": {v['failures'][0]}" if v["failures"] else ""))
    print("probe: " + ", ".join(f"{n} {k}" for k, n in sorted(tally.items())) + f"   ({args.out}/probe.json)")
    if args.write:
        done = [(k, i, v["file"]) for k in ("nodes", "edges") for i, v in verdicts[k].items() if v["verdict"] == "verified"]
        missed = [f"{k[:-1]} {i}" for k, i, path in done if not unpend(path, k, i)]
        print(f"probe: unpended {len(done) - len(missed)} item(s)" + (f"; could not find {', '.join(missed)}" if missed else ""))
    return 0


def cmd_report(args) -> int:
    from .trace import read_traces
    model = _load(args.model)
    plan = Plan.load(args.plan) if args.plan else None
    rep = _write_reports(model, read_traces(args.traces), args.out, plan, args)
    return _gate(rep, args)


def _path_to(model: Model, contexts: dict, goal: str) -> list:
    """The shortest run of edges from the start node to `goal` in these contexts, or None."""
    from collections import deque
    from .model import EXIT
    start = (model.start, tuple(sorted(model.initial_vars().items())))
    seen = {start: None}
    todo = deque([start])
    while todo:
        key = todo.popleft()
        node, vk = key
        if node == goal:
            path = []
            while seen[key] is not None:
                key, edge = seen[key]
                path.append(edge)
            return path[::-1]
        vars_ = dict(vk)
        for e in model.out_edges(node):
            if e.dst == EXIT or not model.edge_enabled(e, contexts, vars_):
                continue
            nxt = (e.dst, tuple(sorted(model.apply(e, contexts, vars_).items())))
            if nxt not in seen and len(seen) < 20000:
                seen[nxt] = (key, e)
                todo.append(nxt)
    return None


def cmd_look(args) -> int:
    """Walks to a node and prints what is on screen there: what a model's author (a person or an agent) needs to
    write selectors, parameters and edges for it."""
    from .plan import ScenePlan, Step, Walk
    from .runner import RunOptions, run_plan, stable_screen
    if args.pending:
        try:
            model = load_model(args.model, promote=lambda r: True)
        except ModelError as e:
            sys.exit(f"nines: {e}")
    else:
        model = _load(args.model)
    want = dict(kv.split("=", 1) for kv in args.context or [])
    combos = [c for c in model.context_combos() if all(c.get(k) == v for k, v in want.items())]
    if not combos:
        sys.exit(f"nines: no context combination has {want}")
    contexts = combos[0]
    goal = args.at or model.start
    if goal not in model.nodes:
        sys.exit(f"nines: unknown node {goal}")
    edges = _path_to(model, contexts, goal)
    if edges is None:
        sys.exit(f"nines: {goal} cannot be reached from {model.start} in {contexts}")
    for eid in args.then or []:
        try:
            edges.append(model.edge(eid))
        except KeyError:
            sys.exit(f"nines: unknown edge {eid}")
    steps = [Step(kind="edge", src=e.src, node=e.dst, edge=e.id) for e in edges]
    plan = Plan(model_digest=model.digest(), seed=0, levels=[],
                scenes=[ScenePlan(id="look", contexts=contexts, walks=[Walk(id="w1", steps=steps)])])
    out = args.out
    os.makedirs(out, exist_ok=True)

    def after(device, walk, status):
        screen = stable_screen(device, model.oracles.settle_ms)
        node, candidates = model.identify(screen, contexts)
        print(f"node: {node}   candidates: {candidates}   fingerprint: {screen.fingerprint()}   "
              f"activity: {screen.activity}   walk: {status}")
        for n in screen.nodes:
            if n.visible and (n.rid or n.text or n.desc or n.clickable):
                bits = [f"id={n.rid}" if n.rid else "", f"text={n.text!r}" if n.text else "",
                        f"desc={n.desc!r}" if n.desc else "", f"hint={n.hint!r}" if n.hint else ""]
                print(f"  {'  ' * min(n.depth, 12)}[{n.flags}] {n.cls.rsplit('.', 1)[-1]} "
                      + " ".join(b for b in bits if b) + f"  {list(n.box)}")
        with open(os.path.join(out, "tree.json"), "w") as f:
            json.dump(screen.to_json(), f, indent=1)
        if device.screenshot(os.path.join(out, "screen.png")):
            print(f"screenshot: {os.path.join(out, 'screen.png')}")

    print(f"contexts: {contexts}   path: {' > '.join(e.id for e in edges) or '(the start node)'}")
    result = run_plan(model, plan, RunOptions(out_dir=out, apk=_apk(model, args),
                                              device_factory=_device_factory(model, args), after_walk=after))
    for w in result.walks:
        for f in w.failures:
            print(f"nines: {f}", file=sys.stderr)
    return 0 if result.ok else 1


def cmd_crawl(args) -> int:
    from .discover import run_crawl
    return run_crawl(args.apk, args.out, args.rest)


def cmd_import_crawl(args) -> int:
    from .discover import import_crawl, write_model
    with open(args.crawl) as f:
        doc = import_crawl(json.load(f))
    write_model(doc, args.output)
    model = _load(args.output)
    print(f"wrote {args.output}: {len(model.nodes)} node(s), {len(model.edges)} edge(s), start {model.start}")
    return 0


def _live_identify(model: Model, args):
    """Replays a crawled screen's path on a fresh instance and asks the model which node it is."""
    from .runner import stable_screen
    factory = _device_factory(model, args)
    apk = _apk(model, args)
    log_dir = os.path.join(args.out or ".nines", "reconcile-logs")
    os.makedirs(log_dir, exist_ok=True)

    def identify(screen: dict):
        dev = factory(0)
        try:
            dev.launch(apk, [model.fmt(o, {}) for o in model.scene.launch_options], model.scene.fresh,
                       os.path.join(log_dir, f"{screen['id']}.log"))
            path = screen.get("path") or {}
            if path.get("start"):
                dev.open_url(path["start"])
            for step in path.get("steps") or []:
                dev.settle(model.oracles.settle_ms)
                dev.command(step)
            return model.identify(stable_screen(dev, model.oracles.settle_ms))[0]
        except Exception as e:  # a path that no longer replays is "not identified", not a crash of reconcile
            print(f"nines: could not replay {screen.get('id')}: {e}", file=sys.stderr)
            return None
        finally:
            dev.close()

    return identify


def cmd_reconcile(args) -> int:
    from .discover import reconcile
    model = _load(args.model)
    with open(args.crawl) as f:
        crawl = json.load(f)
    rec = reconcile(model, crawl, identify=_live_identify(model, args) if args.live else None)
    print(rec.to_markdown())
    if args.out:
        os.makedirs(args.out, exist_ok=True)
        with open(os.path.join(args.out, "reconcile.json"), "w") as f:
            json.dump(rec.to_json(), f, indent=1)
    return 0 if rec.ok or not args.strict else 1


def cmd_audit(args) -> int:
    from .audit import InventoryError, audit, load_inventory
    model = _load(args.model)
    try:
        res = audit(model, load_inventory(args.inventory))
    except InventoryError as e:
        sys.exit(f"nines: {e}")
    if args.json:
        json.dump(res.to_json(), sys.stdout, indent=1)
        print()
    else:
        print(res.to_markdown())
    return 1 if args.strict and not res.ok else 0


def _read_json(path: str, what: str) -> dict:
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        sys.exit(f"nines: cannot read {what} {path}: {e}")


def cmd_gate(args) -> int:
    from .audit import InventoryError, load_inventory
    from .gate import gate_files
    try:
        inventory = load_inventory(args.inventory)
        base_inventory = load_inventory(args.base_inventory) if args.base_inventory else None
    except InventoryError as e:
        sys.exit(f"nines: {e}")
    res = gate_files(args.model, inventory, base_inventory=base_inventory,
                     coverage=_read_json(args.coverage, "coverage report") if args.coverage else None,
                     base_coverage=_read_json(args.base_coverage, "coverage report") if args.base_coverage else None,
                     changed=args.changed, ui_globs=args.ui_glob)
    if args.json:
        json.dump(res.to_json(), sys.stdout, indent=1)
        print()
    else:
        print(res.to_markdown())
    return 0 if res.ok else 1


def cmd_nightly(args) -> int:
    from .nightly import run_nightly
    model = _load(args.model)
    res = run_nightly(model, _apk(model, args), args.out, _device_factory(model, args), inventory=args.inventory,
                      crawl_seconds=args.crawl_seconds, depth_sample=args.depth_sample, seed=args.seed, jobs=args.jobs,
                      baseline=args.baseline, rounds=args.rounds)
    return 0 if res.ok else 1


def cmd_calibrate(args) -> int:
    from . import calibrate as C
    from .runner import RunOptions, run_plan
    model = _load(args.model)
    plan = Plan.load(args.plan)
    factory = _device_factory(model, args)

    def run_fn(apk: str, out_dir: str) -> bool:
        return run_plan(model, plan, RunOptions(out_dir=out_dir, apk=apk, device_factory=factory, jobs=args.jobs,
                                                keep_going=False)).ok

    result = C.calibrate(C.load_mutants(args.mutants), run_fn, args.out)
    if args.escapes:
        result["escapes"] = C.summarise_escapes(C.load_escapes(args.escapes))
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "calibration.json"), "w") as f:
        json.dump(result, f, indent=1)
    n = result.get("nines")
    print(f"caught {result['detected']} of {result['total']} seeded fault(s): detection {result['rate']:.1%}, "
          f"at least {result['wilson_lower']:.1%} with 95 % confidence"
          + (f", {n:.2f} nines" if n is not None else ""))
    for m in result["mutants"]:
        if not m.get("detected") and not m.get("error"):
            print(f"  survived: {m['id']}  {m.get('description', '')}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="nines", description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog="\n".join(__doc__.split("\n\n")[1:]))
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("check", help="load a model and count its obligations")
    p.add_argument("model")
    p.add_argument("-v", "--verbose", action="store_true", help="list the infeasible obligations")
    p.set_defaults(fn=cmd_check)

    p = sub.add_parser("obligations", help="list a model's obligations")
    p.add_argument("model")
    p.add_argument("--levels", type=_levels, default=LEVELS)
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_obligations)

    p = sub.add_parser("plan", help="plan the walks that cover the chosen levels")
    p.add_argument("model")
    p.add_argument("-o", "--output", default="plan.json")
    _add_plan_options(p)
    _add_device(p)
    p.set_defaults(fn=cmd_plan)

    def add_run(p):
        p.add_argument("--apk", help="the APK (default: app.apk in the model)")
        p.add_argument("--out", default="out", help="where the trace, bundles and report go (default out)")
        p.add_argument("-j", "--jobs", type=int, default=1, help="walks at once, a device each")
        p.add_argument("--walk", action="append", help="run only this walk (repeatable)")
        p.add_argument("--fail-fast", action="store_true", help="stop at the first failed walk")
        _add_device(p)
        _add_gate(p)

    p = sub.add_parser("run", help="run a plan on a device and report coverage")
    p.add_argument("model")
    p.add_argument("plan")
    add_run(p)
    p.set_defaults(fn=cmd_run)

    p = sub.add_parser("test", help="plan, run and report in one go")
    p.add_argument("model")
    add_run(p)
    p.add_argument("--rounds", type=int, default=6,
                   help="plan again for what failed walks left behind, at most this many times (default 6)")
    _add_plan_options(p)
    p.set_defaults(fn=cmd_test)

    p = sub.add_parser("probe", help="try pending nodes and edges that have a rule on a device; say which hold")
    p.add_argument("model")
    add_run(p)
    p.add_argument("--reason", default="not yet verified",
                   help="probe the pending items whose reason contains this text (default: 'not yet verified')")
    p.add_argument("--rounds", type=int, default=6, help="plan again around what failed, at most this many times")
    p.add_argument("--write", action="store_true", help="remove `pending:` from every item the probe verified")
    _add_plan_options(p)
    p.set_defaults(fn=cmd_probe)

    p = sub.add_parser("look", help="walk to a node and print what is on screen there")
    p.add_argument("model")
    p.add_argument("--at", help="the node to walk to (default: the start node)")
    p.add_argument("--then", action="append", metavar="EDGE", help="an edge to take after arriving (repeatable)")
    p.add_argument("--pending", action="store_true",
                   help="treat pending nodes and edges that have a match or do as real, to try them")
    p.add_argument("--context", action="append", metavar="AXIS=VALUE", help="pick the scene (repeatable)")
    p.add_argument("--apk")
    p.add_argument("--out", default="out/look")
    _add_device(p)
    p.set_defaults(fn=cmd_look)

    p = sub.add_parser("report", help="coverage from traces")
    p.add_argument("model")
    p.add_argument("traces", nargs="+", help="trace .jsonl files, or folders of them")
    p.add_argument("--out", default="out")
    p.add_argument("--plan")
    _add_gate(p)
    p.set_defaults(fn=cmd_report)

    p = sub.add_parser("crawl", help="run apksim's crawler on an APK")
    p.add_argument("apk")
    p.add_argument("--out", required=True)
    p.add_argument("rest", nargs=argparse.REMAINDER, help="options for crawl.py (after --)")
    p.set_defaults(fn=cmd_crawl)

    p = sub.add_parser("import-crawl", help="draft a model from a crawl.json")
    p.add_argument("crawl")
    p.add_argument("-o", "--output", required=True)
    p.set_defaults(fn=cmd_import_crawl)

    p = sub.add_parser("reconcile", help="compare a model with a crawl")
    p.add_argument("model")
    p.add_argument("crawl")
    p.add_argument("--strict", action="store_true", help="exit 1 when a crawled screen is not in the model")
    p.add_argument("--live", action="store_true", help="replay each undecided screen's path on a device")
    p.add_argument("--apk")
    p.add_argument("--out")
    _add_device(p)
    p.set_defaults(fn=cmd_reconcile)

    p = sub.add_parser("calibrate", help="run a plan against seeded faults")
    p.add_argument("model")
    p.add_argument("plan")
    p.add_argument("--mutants", required=True)
    p.add_argument("--escapes", help="the escaped-bug ledger to summarise beside it")
    p.add_argument("--out", default="out/calibration")
    p.add_argument("-j", "--jobs", type=int, default=1)
    _add_device(p)
    p.set_defaults(fn=cmd_calibrate)

    p = sub.add_parser("audit", help="compare a model with an inventory of what the app has")
    p.add_argument("model")
    p.add_argument("--inventory", required=True, help="JSON from an app-specific extractor: {\"items\": [{id, kind, ...}]}")
    p.add_argument("--strict", action="store_true", help="exit 1 when an item is unclaimed or an id is stale")
    p.add_argument("--json", action="store_true", help="print JSON instead of Markdown")
    p.set_defaults(fn=cmd_audit)

    p = sub.add_parser("gate", help="the pull-request check: new or changed screens come with verified coverage")
    p.add_argument("model")
    p.add_argument("--inventory", required=True, help="the app's inventory of this change (see `audit`)")
    p.add_argument("--base-inventory", help="the base branch's inventory: what is new in this change is held to more")
    p.add_argument("--coverage", help="this change's coverage.json (enables changed-uncovered)")
    p.add_argument("--base-coverage", help="the base branch's coverage.json (enables regression, with --coverage)")
    p.add_argument("--changed", nargs="*", metavar="PATH", help="the files this change touches")
    p.add_argument("--ui-glob", action="append", metavar="GLOB",
                   help="paths that are UI sources, beside the model's `gate.ui_globs` (repeatable)")
    p.add_argument("--json", action="store_true", help="print JSON instead of Markdown")
    p.set_defaults(fn=cmd_gate)

    p = sub.add_parser("nightly", help="the unattended run: core plan, depth sample, crawl, audit, one summary")
    p.add_argument("model")
    p.add_argument("--apk", help="the APK (default: app.apk in the model)")
    p.add_argument("--out", required=True, help="where everything goes (nightly.md, nightly.json, coverage.*, traces)")
    p.add_argument("--inventory", help="audit the model against this inventory")
    p.add_argument("--crawl-seconds", type=int, default=0, help="crawl the app for this long and reconcile (0: not)")
    p.add_argument("--depth-sample", type=int, default=150,
                   help="how many uncovered J4/J5/J7 obligations outside the scenario count to run (default 150)")
    p.add_argument("--seed", type=int, help="the sample's seed (default: the day number, so each night differs)")
    p.add_argument("-j", "--jobs", type=int, default=1, help="walks at once, a device each")
    p.add_argument("--rounds", type=int, default=6, help="re-planning rounds after failures (default 6)")
    p.add_argument("--baseline", help="an earlier coverage.json: fail when scenario coverage fell against it")
    _add_device(p)
    p.set_defaults(fn=cmd_nightly)

    from .inventory import register as register_inventory
    from .scaffold import register as register_init
    register_inventory(sub)
    register_init(sub)

    args = ap.parse_args(argv)
    if getattr(args, "rest", None) and args.rest[:1] == ["--"]:
        args.rest = args.rest[1:]
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
