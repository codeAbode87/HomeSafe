"""The unattended run: everything a night can afford, one summary, one exit code.

    1. the core plan (the scenario count's own obligations), with re-planning rounds for what failed walks left;
    2. a depth run: a seeded sample of the obligations the scenario count leaves out (J4 pairs nobody declared
       interact, J5 transition pairs, J7 triples) that nothing has covered yet;
    3. a crawl of the app, reconciled with the model (optional): screens no node claims;
    4. the inventory audit (optional): what the app has that no node covers;
    5. the report over every event, `nightly.md` and `nightly.json`.

The seed defaults to the day number, so each night draws a different sample and any night can be reproduced with
`--seed`. Nothing here talks to a device except through the injected `device_factory`, and to the crawler except
through `crawl_fn`, so the whole thing runs against an in-memory fake in the tests.
"""
from __future__ import annotations

import json
import os
import random
import time
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Callable

from .audit import InventoryError, audit, load_inventory
from .model import Model
from .obligations import covered, enumerate_obligations
from .plan import Plan

DEPTH_LEVELS = ("J4", "J5", "J7")
DEFAULT_DEPTH_SAMPLE = 150


def default_seed(now: float | None = None) -> int:
    """Days since the epoch: a night's sample is reproducible, and the next night draws another."""
    return int((time.time() if now is None else now) // 86400)


def depth_candidates(model: Model, done: set[str], skip: set[str] = frozenset()) -> list[str]:
    """The ids a depth run may sample: feasible, targetable, outside the scenario count, not covered yet."""
    obs = enumerate_obligations(model, DEPTH_LEVELS)
    return sorted(o.id for o in obs.items.values()
                  if o.feasible and o.targetable and not o.core and o.id not in done and o.id not in skip)


def draw_depth_sample(candidates: list[str], n: int, seed: int) -> list[str]:
    """`n` of the (sorted) candidates, drawn with `seed`: the same inputs give the same sample."""
    if n <= 0 or not candidates:
        return []
    return sorted(random.Random(seed).sample(candidates, min(n, len(candidates))))


@dataclass
class NightlyResult:
    ok: bool
    reasons: list[str]  # why it failed (empty when ok)
    summary: dict  # what nightly.json holds
    markdown: str
    report: dict
    out: str
    seed: int
    failed_walks: list[dict] = field(default_factory=list)


def _failed(walk_dirs: list[tuple], walks) -> list[dict]:
    out = []
    for w in walks:
        if w.status in ("failed", "crashed", "blocked"):
            run_dir = next((d for sc, wk, d in walk_dirs if (sc, wk) == (w.scene, w.walk)), "")
            bundle = os.path.join(run_dir, "bundles", f"{w.scene}-{w.walk}") if run_dir else ""
            out.append({"scene": w.scene, "walk": w.walk, "status": w.status, "failures": list(w.failures),
                        "bundle": bundle if bundle and os.path.isdir(bundle) else None})
    return out


def run_nightly(model: Model, apk: str, out: str, device_factory, *, inventory: str | None = None,
                crawl_seconds: int = 0, depth_sample: int = DEFAULT_DEPTH_SAMPLE, seed: int | None = None,
                jobs: int = 1, baseline: str | None = None, rounds: int = 6, max_walk_steps: int = 25,
                crawl_fn: Callable[[str, str, list], int] | None = None, say=print) -> NightlyResult:
    from . import report as R
    from .cli import _write_reports, execute_plan, run_rounds
    from .planner import make_plan

    seed = default_seed() if seed is None else seed
    os.makedirs(out, exist_ok=True)
    perturbations = frozenset(device_factory(0).perturbations)
    walk_dirs: list[tuple] = []  # (scene, walk, the folder its run wrote into)
    reasons: list[str] = []

    def execute_into(base: str):
        def execute(plan: Plan, rout: str):
            result, events = execute_plan(model, plan, apk, device_factory, rout, jobs=jobs)
            walk_dirs.extend((w.scene, w.walk, rout) for w in result.walks)
            return result, events
        return execute

    # 1. the core plan
    say("== core plan")
    core = run_rounds(
        model, lambda skip, avoid, prefix: make_plan(model, levels=("core",), seed=seed, max_walk_steps=max_walk_steps,
                                                     perturbations=perturbations, skip=skip, avoid_edges=avoid,
                                                     scene_prefix=prefix),
        execute_into(os.path.join(out, "core")), os.path.join(out, "core"), rounds)
    events = list(core.events)
    walks = list(core.walks)
    got = covered(model, events)

    # 2. the depth run
    depth = {"requested": depth_sample, "candidates": 0, "sampled": 0, "ok": True}
    if depth_sample > 0:
        from .cli import _known_bad
        skip_bad, _ = _known_bad(model, events)
        cands = depth_candidates(model, got, skip_bad)
        sample = draw_depth_sample(cands, depth_sample, seed)
        depth.update(candidates=len(cands), sampled=len(sample), ids=sample)
        say(f"== depth run: {len(sample)} of {len(cands)} candidate obligation(s), seed {seed}")
        if sample:
            dres = run_rounds(
                model, lambda skip, avoid, prefix: make_plan(
                    model, levels=DEPTH_LEVELS, seed=seed, max_walk_steps=max_walk_steps, perturbations=perturbations,
                    skip=skip, avoid_edges=avoid, scene_prefix=prefix, only_obligations=sample),
                execute_into(os.path.join(out, "depth")), os.path.join(out, "depth"), rounds, scene_prefix="d",
                skip=got)
            events += dres.events
            walks += dres.walks
            depth["ok"] = dres.ok
            depth["planned_steps"] = dres.first_plan.step_count() if dres.first_plan else 0
            depth["covered"] = len(set(sample) & covered(model, dres.events))

    # 3. the crawl, reconciled
    crawl: dict = {"requested": crawl_seconds > 0}
    if crawl_seconds > 0:
        crawl.update(_crawl(model, apk, out, crawl_seconds, crawl_fn, say))

    # 4. the audit
    audit_part: dict | None = None
    if inventory:
        try:
            ar = audit(model, load_inventory(inventory))
            audit_part = ar.to_json()
        except InventoryError as e:
            audit_part = {"ok": False, "error": str(e)}

    # 5. the report over everything
    rep = _write_reports(model, events, out, core.first_plan, SimpleNamespace(target=None, jacoco=None, ui_glob=None))

    failed = _failed(walk_dirs, walks)
    bad = [f for f in failed if f["status"] in ("failed", "crashed")]
    base = None
    if baseline:
        try:
            with open(baseline) as f:
                base = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            reasons.append(f"cannot read the baseline {baseline}: {e}")
    sc = rep["scenarios"]
    change = None
    regressed = []
    if base and base.get("scenarios"):
        change = {"baseline_percent": base["scenarios"]["percent"], "percent": sc["percent"],
                  "delta": round(sc["percent"] - base["scenarios"]["percent"], 2),
                  "baseline_total": base["scenarios"]["total"], "total": sc["total"]}
        regressed = [m for m in R.ratchet(rep, base) if m.startswith("scenario coverage")]
    if bad:
        reasons.append(f"{len(bad)} walk(s) failed or crashed")
    if regressed:
        reasons += regressed
    if audit_part is not None and not audit_part.get("ok"):
        reasons.append("the inventory audit is not ok" + (f": {audit_part['error']}" if audit_part.get("error") else ""))
    if crawl.get("unmapped"):
        reasons.append(f"the crawl found {len(crawl['unmapped'])} screen(s) no node claims")

    summary = {"ok": not reasons, "reasons": reasons, "seed": seed, "app": rep.get("app"),
               "model_digest": rep["model_digest"], "scenarios": sc, "change": change,
               "walks": rep["walks"]["by_status"], "failed_walks": failed, "findings": rep["findings"],
               "depth": {k: v for k, v in depth.items() if k != "ids"}, "depth_sample": depth.get("ids", []),
               "crawl": crawl, "audit": audit_part}
    md = _markdown(summary, rep)
    with open(os.path.join(out, "nightly.json"), "w") as f:
        json.dump(summary, f, indent=1, sort_keys=True)
        f.write("\n")
    with open(os.path.join(out, "nightly.md"), "w") as f:
        f.write(md)
    say(f"nightly: {'ok' if not reasons else 'FAILED: ' + '; '.join(reasons)} (seed {seed}); summary {os.path.join(out, 'nightly.md')}")
    return NightlyResult(ok=not reasons, reasons=reasons, summary=summary, markdown=md, report=rep, out=out, seed=seed,
                         failed_walks=failed)


def _crawl(model: Model, apk: str, out: str, seconds: int, crawl_fn, say) -> dict:
    from .discover import reconcile, run_crawl
    crawl_dir = os.path.join(out, "crawl")
    fn = crawl_fn or run_crawl
    say(f"== crawl ({seconds} s)")
    try:
        rc = fn(apk, crawl_dir, ["--no-captures", "--max-seconds", str(seconds)])
    except Exception as e:  # a crawler that cannot start is a finding of the night, not a crash of it
        return {"ok": False, "error": f"the crawl did not run: {type(e).__name__}: {e}"}
    path = os.path.join(crawl_dir, "crawl.json")
    if rc != 0 or not os.path.exists(path):
        return {"ok": False, "error": f"the crawl failed (exit {rc})" if rc != 0 else f"the crawl wrote no {path}"}
    try:
        with open(path) as f:
            rec = reconcile(model, json.load(f))
    except (OSError, ValueError, KeyError) as e:
        return {"ok": False, "error": f"the crawl could not be reconciled: {type(e).__name__}: {e}"}
    j = rec.to_json()
    return {"ok": rec.ok, "unmapped": j["unmapped"], "ambiguous": j["ambiguous"], "unseen_nodes": j["unseen_nodes"],
            "missing_edges": j["missing_edges"], "mapped": len(j["mapped"]), "unverified": len(j["unverified"])}


def _markdown(s: dict, rep: dict) -> str:
    from .report import _headline
    sc = s["scenarios"]
    out = [f"# Nightly: {s.get('app') or 'app'}", "", f"**{'OK' if s['ok'] else 'FAILED'}**" +
           ("" if s["ok"] else ": " + "; ".join(s["reasons"])), "",
           f"Seed {s['seed']} (rerun with `--seed {s['seed']}`), model `{s['model_digest']}`.", "",
           "## Scenario coverage", "", _headline(sc) + f" ({sc['covered']} covered, {sc['pending']} pending)"]
    ch = s["change"]
    if ch:
        sign = "+" if ch["delta"] >= 0 else ""
        out.append(f"Against the baseline: {ch['baseline_percent']:.2f} % -> {ch['percent']:.2f} % ({sign}{ch['delta']:.2f} "
                   f"points; total {ch['baseline_total']} -> {ch['total']}).")
    out += ["", "## Walks", "", ", ".join(f"{n} {st}" for st, n in s["walks"].items()) or "none"]
    if s["failed_walks"]:
        out.append("")
        for f in s["failed_walks"]:
            out.append(f"- `{f['scene']}/{f['walk']}` {f['status']}" + (f", bundle `{f['bundle']}`" if f["bundle"] else "")
                       + "".join(f"\n  - {x}" for x in f["failures"]))
    d = s["depth"]
    out += ["", "## Depth sample", ""]
    if d["requested"] <= 0:
        out.append("Not run (`--depth-sample 0`).")
    else:
        out.append(f"{d['sampled']} of {d['candidates']} uncovered J4/J5/J7 obligation(s) outside the scenario count "
                   f"sampled with seed {s['seed']}" + (f"; {d['covered']} covered." if "covered" in d else "."))
    out += ["", "## Findings", ""]
    out += [f"- **{f['rule']}** on `{f['node']}`: {f['detail']}" for f in s["findings"]] or ["None."]
    c = s["crawl"]
    out += ["", "## Crawl and reconcile", ""]
    if not c["requested"]:
        out.append("Not run (`--crawl-seconds 0`).")
    elif c.get("error"):
        out.append(f"Not reconciled: {c['error']}.")
    else:
        out.append(f"{c['mapped']} crawled screen(s) mapped; {len(c['unmapped'])} unmapped; "
                   f"{len(c['ambiguous'])} ambiguous; {c.get('unverified', 0)} need a live replay to decide; "
                   f"{len(c['unseen_nodes'])} node(s) never seen.")
        for u in c["unmapped"]:
            out.append(f"- unmapped `{u['id']}` {u.get('title', '')!r} (path: {' > '.join(u.get('path', [])) or 'start'})")
    a = s["audit"]
    out += ["", "## Inventory audit", ""]
    if a is None:
        out.append("Not run (no `--inventory`).")
    elif a.get("error"):
        out.append(f"Failed: {a['error']}")
    else:
        out.append(f"{'ok' if a['ok'] else 'not ok'}: {a['total']} item(s), {a['claimed']} claimed, "
                   f"{len(a['ignored'])} ignored, {len(a['unclaimed'])} unclaimed, {len(a['stale'])} stale.")
        out += [f"- unclaimed `{i['id']}`" for i in a["unclaimed"]] + [f"- stale `{i}`" for i in a["stale"]]
    out.append("")
    return "\n".join(out)
