"""Coverage reports from a trace: one dict (JSON-serialisable) that the Markdown, HTML and JSON writers and the
ratchet all read, plus JUnit for CI test tabs."""
from __future__ import annotations

import fnmatch
import html
import json
import xml.etree.ElementTree as ET
from collections import Counter

from .model import Model
from .obligations import LEVEL_NAMES, LEVELS, covered, enumerate_obligations
from .plan import Plan
from .trace import Event, walks

REPORT_VERSION = 1
NO_GROUP = "(none)"


def _pct(c: int, t: int) -> float:
    return 100.0 if t == 0 else round(100.0 * c / t, 1)


def _walk_failures(start: Event, evs: list[Event]) -> list[str]:
    end = evs[-1] if evs and evs[-1].kind == "walk_end" else None
    if end and end.failures:
        return [str(f) for f in end.failures]
    # A runner that only flags the step still leaves the reason on the event.
    return [str(f) for e in evs if e.ok is False for f in (e.failures or [])]


def _walk_summary(events: list[Event]) -> dict:
    counts: Counter = Counter()
    bad = []
    for start, evs in walks(events):
        end = evs[-1] if evs and evs[-1].kind == "walk_end" else None
        status = (end.status if end and end.status else "incomplete") if end else "incomplete"
        counts[status] += 1
        if status in ("failed", "crashed", "blocked"):
            bad.append({"scene": start.scene, "walk": start.walk, "status": status,
                        "failures": _walk_failures(start, evs)})
    return {"by_status": dict(sorted(counts.items())), "total": sum(counts.values()), "bad": bad}


def _findings(events: list[Event]) -> list[dict]:
    seen, out = set(), []
    for e in events:
        if e.kind != "finding":
            continue
        key = (e.rule, e.node, e.fingerprint, e.detail)
        if key in seen:
            continue
        seen.add(key)
        out.append({"rule": e.rule, "detail": e.detail, "node": e.node, "fingerprint": e.fingerprint,
                    "bundle": e.bundle})
    return out


def _jacoco(path: str, ui_globs: list[str] | None) -> dict:
    root = ET.parse(path).getroot()

    def line(el):
        for c in el.findall("counter"):
            if c.get("type") == "LINE":
                return int(c.get("covered", 0)), int(c.get("missed", 0))
        return None

    # The report-level counter is the tool's own total; fall back to summing classes when a merged file lacks it.
    classes = {}
    for pkg in root.iter("package"):
        for cls in pkg.findall("class"):
            lc = line(cls)
            if lc is not None:
                classes[cls.get("name", "")] = lc
    total = line(root)
    if total is None:
        total = (sum(c for c, _ in classes.values()), sum(m for _, m in classes.values()))
    out = {"covered": total[0], "missed": total[1], "percent": _pct(total[0], total[0] + total[1])}
    if ui_globs:
        out["unreached"] = sorted(n for n, (c, m) in classes.items()
                                  if c == 0 and any(fnmatch.fnmatchcase(n, g) for g in ui_globs))
    return out


DEFAULT_TARGET = 99.9


def scenario_label(levels, pairs: str = "declared") -> str:
    """`J1-J3, J6 + declared pairs`: what the headline number counts, from the model's `scenarios`."""
    ids = [int(l[1:]) for l in LEVELS if l in set(levels)]
    runs, i = [], 0
    while i < len(ids):
        j = i
        while j + 1 < len(ids) and ids[j + 1] == ids[j] + 1:
            j += 1
        runs.append(f"J{ids[i]}" if j == i else f"J{ids[i]}-J{ids[j]}" if j > i + 1 else f"J{ids[i]}, J{ids[j]}")
        i = j + 1
    text = ", ".join(runs) or "no level"
    if "J4" not in levels and pairs == "declared":
        text += " + declared pairs"
    elif "J4" not in levels and pairs == "all":
        text += " + all J4 pairs"
    return text


def build_report(model: Model, events: list[Event], plan: Plan | None = None, jacoco: str | None = None,
                 ui_globs: list[str] | None = None, calibration: dict | None = None,
                 target: float = DEFAULT_TARGET) -> dict:
    events = list(events)
    obs = enumerate_obligations(model)
    got = covered(model, events)
    got_strict = covered(model, events, count_assumed=False)
    tally = obs.tally(got)

    levels = {}
    for lv in LEVELS:
        t = tally[lv]
        row = {"name": LEVEL_NAMES[lv], "total": t["total"], "covered": t["covered"],
               "percent": _pct(t["covered"], t["total"]), "infeasible": t["infeasible"],
               "untargetable": t["untargetable"], "untargetable_covered": t["untargetable_covered"],
               "pending": t["pending"]}
        if t["total"] == 0:
            row["empty"] = True
        if lv in ("J2", "J4"):
            feas = {o.id for o in obs.of_level(lv) if o.feasible}
            row["assumed"] = len((got - got_strict) & feas)
        levels[lv] = row

    reached = 0
    for lv in LEVELS:
        if levels[lv]["percent"] < 100.0:
            break
        reached += 1

    groups: dict[str, dict] = {}
    for o in obs.feasible():
        g = groups.setdefault(o.group or NO_GROUP, {lv: {"total": 0, "covered": 0} for lv in LEVELS})
        g[o.level]["total"] += 1
        g[o.level]["covered"] += o.id in got

    failed_at = {e.node for e in events if e.kind == "arrive" and e.ok is False and e.node}
    nodes = {}
    for n in model.nodes.values():
        def cnt(lv):
            feas = [o for o in obs.of_level(lv) if o.feasible and o.node == n.id]
            return {"covered": sum(o.id in got for o in feas), "total": len(feas)}
        j1 = obs.items.get(f"J1:{n.id}")
        nodes[n.id] = {"title": n.title or n.id, "group": n.group or NO_GROUP,
                       "j1": bool(j1 and j1.feasible and j1.id in got), "j2": cnt("J2"), "j6": cnt("J6"),
                       "failed": n.id in failed_at}

    uncovered = {lv: sorted(o.id for o in obs.of_level(lv) if o.feasible and o.id not in got) for lv in LEVELS}
    infeasible = {lv: sorted(o.id for o in obs.infeasible() if o.level == lv) for lv in LEVELS}
    untargetable = {lv: sorted(o.id for o in obs.of_level(lv) if o.feasible and not o.targetable) for lv in LEVELS}

    core = obs.core()
    s_total = len(core)
    s_covered = sum(1 for o in core if o.id in got)
    scenarios = {"levels": list(model.scenario_levels), "pairs": model.scenario_pairs,
                 "label": scenario_label(model.scenario_levels, model.scenario_pairs),
                 "total": s_total, "covered": s_covered,
                 "percent": 100.0 if s_total == 0 else round(100.0 * s_covered / s_total, 2),
                 "pending": sum(1 for o in core if o.pending), "target": target}
    # Depth: the levels not counted whole, with (for J4) the part of them that is core.
    for lv in LEVELS:
        row = levels[lv]
        row["scenario"] = lv in model.scenario_levels
        feas = [o for o in obs.of_level(lv) if o.feasible and o.core]
        row["core"] = {"total": len(feas), "covered": sum(1 for o in feas if o.id in got)}
    by_reason: dict[str, list] = {}
    for o in core:
        if o.pending:
            by_reason.setdefault(o.pending_reason, []).append(o)
    pending_reasons = sorted(({"reason": r, "nodes": len({o.node for o in os_}), "obligations": len(os_)}
                              for r, os_ in by_reason.items()), key=lambda x: (-x["obligations"], x["reason"]))

    report: dict = {"version": REPORT_VERSION, "model_digest": model.digest(), "app": model.app.name,
                    "levels": levels, "level_reached": reached, "groups": dict(sorted(groups.items())),
                    "nodes": dict(sorted(nodes.items())), "uncovered": uncovered, "infeasible": infeasible,
                    "untargetable": untargetable, "scenarios": scenarios, "pending_reasons": pending_reasons,
                    "walks": _walk_summary(events), "findings": _findings(events)}
    if plan is not None:
        st = plan.stats or {}
        report["plan"] = {"levels": list(plan.levels), "seed": plan.seed, "steps": st.get("steps"),
                          "walks": st.get("walks"), "postman_steps": st.get("postman_steps"),
                          "unplanned": len(st.get("unplanned", []))}
    if jacoco:
        report["code"] = _jacoco(jacoco, ui_globs)
    if calibration is not None:
        report["calibration"] = calibration
    return report


# --------------------------------------------------------------------------------------------------------- writers

def write_json(report: dict, path: str):
    with open(path, "w") as f:
        json.dump(report, f, indent=1, sort_keys=True)
        f.write("\n")


def _fmt_nines(v) -> str:
    return "n/a" if v is None else f"{v:.2f}"


def _calibration_line(c: dict) -> str:
    rate = c.get("rate")
    return (f"{c.get('detected')} of {c.get('total')} seeded faults detected"
            + (f" ({rate * 100:.1f} %)" if rate is not None else "")
            + f", Wilson lower bound {_fmt_nines(c.get('wilson_lower'))}, nines {_fmt_nines(c.get('nines'))}")


def _code_line(c: dict) -> str:
    s = f"line coverage {c['percent']} % ({c['covered']} covered, {c['missed']} missed)"
    if "unreached" in c:
        s += f"; {len(c['unreached'])} UI classes never run"
    return s


def _scenario_label(sc: dict) -> str:
    return sc.get("label") or scenario_label(sc.get("levels") or LEVELS[:6], sc.get("pairs", "all"))


def _headline(sc: dict) -> str:
    return f"Scenario coverage: {sc['percent']:.2f} % of {sc['total']} ({_scenario_label(sc)}), target {sc['target']:g} %"


def _level_label(lv: str, name: str, report: dict | None = None) -> str:
    row = (report or {}).get("levels", {}).get(lv, {})
    if row.get("scenario", True):
        return name
    if lv == "J4" and (report or {}).get("scenarios", {}).get("pairs") == "all":
        return f"{name} (all pairs counted)"
    return f"{name} (depth, not in the scenario count)"


def _declared_row(report: dict, lv: str) -> dict | None:
    """The sub-line of a depth level that still has a counted part (J4's declared pairs)."""
    row = report["levels"][lv]
    sc = report.get("scenarios") or {}
    if row.get("scenario", True) or lv != "J4" or sc.get("pairs") != "declared":
        return None
    c = row.get("core") or {}
    return c if c.get("total") else None


def write_markdown(report: dict, path: str, max_ids: int = 20):
    md: list[str] = []
    a = md.append
    a(f"# Journey coverage: {report.get('app') or 'app'}")
    a("")
    sc = report.get("scenarios")
    if sc:
        a(f"**{_headline(sc)}**" + (f" ({sc['covered']} covered, {sc['pending']} pending)"))
        a("")
    a(f"**Level reached: J{report['level_reached']}**" if report["level_reached"] else "**Level reached: none**")
    a(f"(model `{report['model_digest']}`)")
    a("")
    a("| Level | Name | Covered | Total | Pending | % | Untargetable | Assumed |")
    a("|---|---|---:|---:|---:|---:|---:|---:|")
    for lv in LEVELS:
        r = report["levels"][lv]
        a(f"| {lv} | {_level_label(lv, r['name'], report)} | {r['covered']} | {r['total']} | {r.get('pending', 0)} "
          f"| {r['percent']}{' (empty)' if r.get('empty') else ''} "
          f"| {r['untargetable_covered']}/{r['untargetable']} | {r.get('assumed', '')} |")
        d = _declared_row(report, lv)
        if d:
            a(f"| | declared pairs (in the scenario count) | {d['covered']} | {d['total']} | | {_pct(d['covered'], d['total'])} | | |")
    if report.get("pending_reasons"):
        a("")
        a("## Pending")
        a("")
        a("| Reason | Nodes | Obligations |")
        a("|---|---:|---:|")
        for pr in report["pending_reasons"]:
            a(f"| {pr['reason'].replace('|', '/')} | {pr['nodes']} | {pr['obligations']} |")
    w = report["walks"]
    a("")
    a("## Walks")
    a("")
    a(f"{w['total']} walks: " + (", ".join(f"{n} {s}" for s, n in w["by_status"].items()) or "none"))
    if w["bad"]:
        a("")
        for b in w["bad"]:
            a(f"- `{b['scene']}/{b['walk']}` {b['status']}" + "".join(f"\n  - {f}" for f in b["failures"]))
    for title, key in (("Uncovered", "uncovered"), ("Infeasible", "infeasible")):
        parts = []
        for lv in LEVELS:
            ids = report[key][lv]
            if not ids:
                continue
            parts.append(f"### {lv} {title.lower()} ({len(ids)})")
            parts.append("")
            parts.extend(f"- `{i}`" for i in ids[:max_ids])
            if len(ids) > max_ids:
                parts.append(f"- ... and {len(ids) - max_ids} more")
            parts.append("")
        if parts:
            a("")
            a(f"## {title}")
            a("")
            md.extend(parts)
    if report["findings"]:
        a("")
        a("## Findings")
        a("")
        for f in report["findings"]:
            a(f"- **{f['rule']}** on `{f['node']}`: {f['detail']}")
    if "plan" in report:
        p = report["plan"]
        a("")
        a(f"Plan: levels {', '.join(p['levels'])}, seed {p['seed']}, {p['walks']} walks, {p['steps']} steps "
          f"(route-inspection bound {p['postman_steps']}), {p['unplanned']} unplanned.")
    if "code" in report:
        a("")
        a("Code: " + _code_line(report["code"]))
    if "calibration" in report:
        a("")
        a("Calibration: " + _calibration_line(report["calibration"]))
    with open(path, "w") as f:
        f.write("\n".join(md) + "\n")


_CSS = """
:root{--bg:#fafafa;--fg:#1c1c1e;--muted:#6b6b70;--card:#fff;--line:#d8d8dc;--bar:#2f7d4f;--bar-bg:#e3e3e7;--bad:#b3261e;--warn:#9a6700;}
@media (prefers-color-scheme: dark){:root{--bg:#121214;--fg:#ececf0;--muted:#9a9aa2;--card:#1c1c20;--line:#34343a;--bar:#58c283;--bar-bg:#2c2c32;--bad:#ff8a80;--warn:#e3b341;}}
*{box-sizing:border-box}
body{margin:0;padding:16px;background:var(--bg);color:var(--fg);font:15px/1.45 system-ui,sans-serif;max-width:60rem;margin-inline:auto}
h1{font-size:1.4rem;margin:.2em 0}h2{font-size:1.1rem;margin:1.6em 0 .5em}
.sub{color:var(--muted)}.big{font-size:2rem;font-weight:700}
.scroll{overflow-x:auto}
table{border-collapse:collapse;width:100%;background:var(--card)}
th,td{padding:6px 10px;border-bottom:1px solid var(--line);text-align:left;vertical-align:middle}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}
.bar{height:10px;min-width:80px;background:var(--bar-bg);border-radius:5px;overflow:hidden}
.bar i{display:block;height:100%;background:var(--bar)}
.bad{color:var(--bad)}.warn{color:var(--warn)}
details{background:var(--card);border:1px solid var(--line);border-radius:6px;padding:6px 10px;margin:6px 0}
summary{cursor:pointer}
code{font:13px ui-monospace,monospace;word-break:break-all}
ul{padding-left:1.2em;margin:.4em 0}
"""


def _e(x) -> str:
    return html.escape("" if x is None else str(x))


def _table(head: list[str], rows: list[list[str]], numeric: set[int] = frozenset()) -> str:
    def cls(i):
        return ' class="n"' if i in numeric else ""
    th = "".join(f"<th{cls(i)}>{_e(h)}</th>" for i, h in enumerate(head))
    body = "".join("<tr>" + "".join(f"<td{cls(i)}>{c}</td>" for i, c in enumerate(r)) + "</tr>" for r in rows)
    return f'<div class="scroll"><table><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table></div>'


def _id_list(title: str, ids: list[str]) -> str:
    if not ids:
        return ""
    return (f"<details><summary>{_e(title)} ({len(ids)})</summary><ul>"
            + "".join(f"<li><code>{_e(i)}</code></li>" for i in ids) + "</ul></details>")


def write_html(report: dict, path: str):
    reached = report["level_reached"]
    out = [f"<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">",
           "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">",
           f"<title>Journey coverage: {_e(report.get('app') or 'app')}</title><style>{_CSS}</style></head><body>",
           f"<h1>Journey coverage: {_e(report.get('app'))}</h1>",
           (f"<div class=\"big\">{_e(_headline(report['scenarios']))}</div>"
            f"<div class=\"sub\">{report['scenarios']['covered']} covered, {report['scenarios']['pending']} pending</div>"
            if report.get("scenarios") else ""),
           f"<div class=\"{'sub' if report.get('scenarios') else 'big'}\">"
           f"{'Level J%d reached' % reached if reached else 'No level reached'}</div>",
           f"<div class=\"sub\">model {_e(report['model_digest'])}</div>", "<h2>Levels</h2>"]
    rows = []
    for lv in LEVELS:
        r = report["levels"][lv]
        extra = []
        if r.get("empty"):
            extra.append("empty")
        if r["untargetable"]:
            extra.append(f"{r['untargetable_covered']}/{r['untargetable']} untargetable seen")
        if r.get("assumed"):
            extra.append(f"{r['assumed']} assumed")
        if r["infeasible"]:
            extra.append(f"{r['infeasible']} infeasible")
        rows.append([_e(lv), _e(_level_label(lv, r["name"], report)), f"{r['covered']}", f"{r['total']}",
                     f"{r.get('pending', 0)}", f"{r['percent']}",
                     f"<div class=\"bar\"><i style=\"width:{r['percent']}%\"></i></div>", _e(", ".join(extra))])
        d = _declared_row(report, lv)
        if d:
            pc = _pct(d["covered"], d["total"])
            rows.append(["", "declared pairs (in the scenario count)", f"{d['covered']}", f"{d['total']}", "", f"{pc}",
                         f"<div class=\"bar\"><i style=\"width:{pc}%\"></i></div>", ""])
    out.append(_table(["Level", "Name", "Covered", "Total", "Pending", "%", "", "Notes"], rows, {2, 3, 4, 5}))
    if report.get("pending_reasons"):
        out.append("<h2>Pending</h2>")
        out.append(_table(["Reason", "Nodes", "Obligations"],
                          [[_e(p["reason"]), str(p["nodes"]), str(p["obligations"])] for p in report["pending_reasons"]],
                          {1, 2}))

    out.append("<h2>Groups</h2>")
    rows = [[_e(g)] + [f"{v[lv]['covered']}/{v[lv]['total']}" for lv in LEVELS] for g, v in report["groups"].items()]
    out.append(_table(["Group"] + list(LEVELS), rows, set(range(1, 8))))

    out.append("<h2>Nodes</h2>")
    rows = [[_e(n["title"]), _e(n["group"]), "yes" if n["j1"] else '<span class="bad">no</span>',
             f"{n['j2']['covered']}/{n['j2']['total']}", f"{n['j6']['covered']}/{n['j6']['total']}",
             '<span class="bad">failed</span>' if n["failed"] else ""]
            for n in report["nodes"].values()]
    out.append(_table(["Node", "Group", "J1", "J2", "J6", "Arrival"], rows, {3, 4}))

    out.append("<h2>Obligations</h2>")
    for key, label in (("uncovered", "Uncovered"), ("infeasible", "Infeasible"), ("untargetable", "Untargetable")):
        for lv in LEVELS:
            out.append(_id_list(f"{label} {lv}", report[key][lv]))

    w = report["walks"]
    out.append("<h2>Walks</h2>")
    out.append(f"<p>{w['total']} walks: " + _e(", ".join(f"{n} {s}" for s, n in w["by_status"].items()) or "none")
               + "</p>")
    if w["bad"]:
        out.append("<ul>" + "".join(
            f"<li><code>{_e(b['scene'])}/{_e(b['walk'])}</code> <span class=\"bad\">{_e(b['status'])}</span>"
            + ("<ul>" + "".join(f"<li>{_e(f)}</li>" for f in b["failures"]) + "</ul>" if b["failures"] else "")
            + "</li>" for b in w["bad"]) + "</ul>")
    if report["findings"]:
        out.append("<h2>Findings</h2><ul>" + "".join(
            f"<li><b>{_e(f['rule'])}</b> on <code>{_e(f['node'])}</code>: {_e(f['detail'])}</li>"
            for f in report["findings"]) + "</ul>")
    if "plan" in report:
        p = report["plan"]
        out.append(f"<h2>Plan</h2><p>levels {_e(', '.join(p['levels']))}, seed {_e(p['seed'])}, {_e(p['walks'])} walks, "
                   f"{_e(p['steps'])} steps, {_e(p['unplanned'])} unplanned</p>")
    if "code" in report:
        c = report["code"]
        out.append(f"<h2>Code</h2><p>{_e(_code_line(c))}</p>")
        out.append(_id_list("UI classes never run", c.get("unreached", [])))
    if "calibration" in report:
        out.append(f"<h2>Calibration</h2><p>{_e(_calibration_line(report['calibration']))}</p>")
    out.append("</body></html>")
    with open(path, "w") as f:
        f.write("".join(out))


def write_junit(events: list[Event], path: str):
    """A suite per scene, a case per walk. An unfinished walk is a failure: nothing says the app was fine."""
    by_scene: dict[str, list] = {}
    for start, evs in walks(events):
        by_scene.setdefault(start.scene, []).append((start, evs))
    root = ET.Element("testsuites")
    for scene, items in sorted(by_scene.items()):
        suite = ET.SubElement(root, "testsuite", name=scene or "(no scene)")
        nfail = nskip = 0
        total_t = 0.0
        for start, evs in items:
            end = evs[-1] if evs and evs[-1].kind == "walk_end" else None
            t = max(0.0, round(end.t - start.t, 3)) if end and end.t and start.t else 0.0
            total_t += t
            case = ET.SubElement(suite, "testcase", name=start.walk, classname=scene or "walk", time=f"{t:.3f}")
            status = end.status if end else "incomplete"
            fails = _walk_failures(start, evs)
            if status in ("failed", "crashed", "incomplete"):
                nfail += 1
                msg = fails[0] if fails else ("walk did not finish" if status == "incomplete" else status)
                f = ET.SubElement(case, "failure", message=msg, type=status)
                f.text = "\n".join(fails) or msg
            elif status == "blocked":
                nskip += 1
                ET.SubElement(case, "skipped", message="; ".join(fails) or "blocked")
        suite.set("tests", str(len(items)))
        suite.set("failures", str(nfail))
        suite.set("skipped", str(nskip))
        suite.set("time", f"{total_t:.3f}")
    ET.indent(root)
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


def ratchet(current: dict, baseline: dict, tolerance: float = 0.0) -> list[str]:
    out = []
    for lv in LEVELS:
        c, b = current["levels"].get(lv), baseline["levels"].get(lv)
        if not c or not b:
            continue
        grew = c["total"] > b["total"]
        if c["percent"] < b["percent"] - tolerance:
            msg = f"{lv} {c['name']}: {b['percent']} % -> {c['percent']} %"
            if grew:
                msg += f" (the total grew from {b['total']} to {c['total']}: new obligations need coverage)"
            out.append(msg)
        if c["covered"] < b["covered"] and c["total"] >= b["total"]:
            out.append(f"{lv} {c['name']}: covered fell from {b['covered']} to {c['covered']}"
                       + (f" (the total grew from {b['total']} to {c['total']})" if grew else ""))
    cs, bs = current.get("scenarios"), baseline.get("scenarios")
    if cs and bs and cs["percent"] < bs["percent"] - tolerance:
        msg = f"scenario coverage ({_scenario_label(cs)}): {bs['percent']:.2f} % -> {cs['percent']:.2f} %"
        if cs["total"] > bs["total"]:
            msg += f" (the total grew from {bs['total']} to {cs['total']}: new obligations need coverage)"
        out.append(msg)
    if current["level_reached"] < baseline["level_reached"]:
        out.append(f"level reached fell from J{baseline['level_reached']} to J{current['level_reached']}")
    return out
