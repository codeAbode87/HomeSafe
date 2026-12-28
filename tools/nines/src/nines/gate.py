"""The pull-request gate: new or changed screens must come with verified coverage.

It needs no device. Everything it reads is a file a cheaper step already made: the model, the app's inventory (what
`nines audit` compares), the inventory of the base branch, and the coverage reports of this change and of the base.
Each rule below names what is wrong and the one-line fix, so a failing check tells its author what to do.

    unclaimed          an inventory item no node covers and no ignore explains
    stale              a `covers` or `inventory.ignore` id the inventory no longer has
    new-pending        an item this change added that only pending nodes claim: new surfaces are verified, not parked
    unowned-source     a changed UI source file no node's `sources` matches
    changed-uncovered  a core obligation of a node whose sources changed that no walk met (needs --coverage)
    regression         coverage fell against the base (needs --coverage and --base-coverage)
    model-invalid      the model does not load
"""
from __future__ import annotations

import fnmatch
from dataclasses import dataclass, field

from .audit import audit
from .model import Model, ModelError, load_model
from .obligations import enumerate_obligations
from .report import ratchet

RULES = ("model-invalid", "unclaimed", "stale", "new-pending", "unowned-source", "changed-uncovered", "regression")

RULE_TITLES = {
    "model-invalid": "The model does not load",
    "unclaimed": "Inventory items no node covers",
    "stale": "Ids the inventory no longer has",
    "new-pending": "New surfaces parked as pending",
    "unowned-source": "Changed UI files no screen owns",
    "changed-uncovered": "Changed screens with uncovered scenarios",
    "regression": "Coverage fell against the base",
}


@dataclass
class Violation:
    rule: str
    subject: str  # what it is about: an item id, a path, an obligation, a level
    message: str
    fix: str

    def to_json(self) -> dict:
        return {"rule": self.rule, "subject": self.subject, "message": self.message, "fix": self.fix}


@dataclass
class GateResult:
    violations: dict[str, list[Violation]] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)  # things worth knowing that do not fail the gate
    checked: list[str] = field(default_factory=list)  # the rules that had what they needed to run

    @property
    def ok(self) -> bool:
        return not any(self.violations.values())

    def count(self) -> int:
        return sum(len(v) for v in self.violations.values())

    def add(self, v: Violation):
        self.violations.setdefault(v.rule, []).append(v)

    def to_json(self) -> dict:
        return {"ok": self.ok, "count": self.count(), "checked": list(self.checked), "notes": list(self.notes),
                "violations": {r: [v.to_json() for v in self.violations[r]] for r in RULES if self.violations.get(r)}}

    def to_markdown(self) -> str:
        out = ["# Coverage gate", ""]
        if self.ok:
            out.append("No violations. Checked: " + (", ".join(self.checked) or "nothing") + ".")
        else:
            out.append(f"{self.count()} violation(s) in {sum(1 for v in self.violations.values() if v)} rule(s).")
        out.append("")
        for rule in RULES:
            vs = self.violations.get(rule)
            if not vs:
                continue
            out += [f"## {rule}: {RULE_TITLES[rule]} ({len(vs)})", ""]
            for v in vs:
                out.append(f"- `{v.subject}`: {v.message} **Fix:** {v.fix}")
            out.append("")
        if self.notes:
            out += ["## Notes", ""] + [f"- {n}" for n in self.notes] + [""]
        return "\n".join(out)


def _norm(path: str) -> str:
    path = path.replace("\\", "/")
    return path[2:] if path.startswith("./") else path


def _matches(path: str, globs) -> bool:
    return any(fnmatch.fnmatch(path, g) for g in globs)


def gate(model: Model, inventory: dict | None = None, base_inventory: dict | None = None,
         coverage: dict | None = None, base_coverage: dict | None = None, changed: list[str] | None = None,
         ui_globs: list[str] | None = None) -> GateResult:
    res = GateResult()

    if inventory is not None:
        res.checked.append("unclaimed")
        res.checked.append("stale")
        a = audit(model, inventory)
        for it in a.unclaimed:
            label = f" ({it['label']})" if it.get("label") else ""
            src = f" at {it['source']}" if it.get("source") else ""
            res.add(Violation("unclaimed", it["id"], f"the inventory lists it{label}{src} but no node covers it.",
                              f"add `{it['id']}` to a node's `covers:`, or to `inventory.ignore` with a reason."))
        for sid in a.stale:
            res.add(Violation("stale", sid, "a node covers it (or an ignore names it) but the inventory has no such item.",
                              f"remove `{sid}` from `covers:` / `inventory.ignore`, or fix the id if the item was renamed."))
        if base_inventory is not None:
            res.checked.append("new-pending")
            base_ids = {it["id"] for it in base_inventory.get("items", [])}
            claimers: dict[str, list] = {}
            for n in model.nodes.values():
                for c in n.covers:
                    claimers.setdefault(c, []).append(n)
            for it in inventory["items"]:
                if it["id"] in base_ids:
                    continue
                ns = claimers.get(it["id"], [])
                if ns and all(n.pending for n in ns):
                    names = ", ".join(sorted(n.id for n in ns))
                    res.add(Violation("new-pending", it["id"],
                                      f"added by this change but claimed only by pending node(s) {names}.",
                                      f"give `{names}` a `match` and edges and remove `pending:` (or cover the item "
                                      f"with a verified node): a new surface must be reachable by a walk."))

    changed = [_norm(c) for c in (changed or [])]
    globs = list(ui_globs or []) + [g for g in model.gate_ui_globs if g not in (ui_globs or [])]
    if changed and globs:
        res.checked.append("unowned-source")
        owned = [g for n in model.nodes.values() for g in n.sources]
        for path in changed:
            if _matches(path, globs) and not _matches(path, owned):
                res.add(Violation("unowned-source", path, "a changed UI file that no node's `sources` matches.",
                                  f"add a glob matching `{path}` to the `sources:` of the node it draws, or add "
                                  f"a node for it."))

    if coverage is not None:
        if changed:
            res.checked.append("changed-uncovered")
            if coverage.get("model_digest") and coverage["model_digest"] != model.digest():
                res.notes.append(f"the coverage report was made from model {coverage['model_digest']}, this is "
                                 f"{model.digest()}: run the plan again against this model.")
            uncovered = {i for ids in (coverage.get("uncovered") or {}).values() for i in ids}
            hit = sorted(model.nodes_for_sources(changed))
            obs = enumerate_obligations(model)
            for nid in hit:
                if model.nodes[nid].pending:
                    continue
                for o in sorted((o for o in obs.core() if o.node == nid and not o.pending), key=lambda o: o.id):
                    if o.id in uncovered:
                        res.add(Violation("changed-uncovered", o.id,
                                          f"`{nid}` draws from a changed file and this scenario was not met.",
                                          f"make a walk reach it (fix the model's edges or `when`s for `{nid}`), or "
                                          f"mark the node `pending: reason` if nothing can reach it yet."))
        if base_coverage is not None:
            res.checked.append("regression")
            for msg in ratchet(coverage, base_coverage):
                res.add(Violation("regression", msg.split(":")[0], msg,
                                  "restore the coverage the base branch had: cover the new obligations or fix the "
                                  "walks that stopped passing."))
    return res


def gate_files(model_path: str, inventory: dict | None = None, **kwargs) -> GateResult:
    """Like `gate`, loading the model first: a model that does not load is the one violation (`model-invalid`)."""
    try:
        model = load_model(model_path)
    except ModelError as e:
        res = GateResult(checked=["model-invalid"])
        for p in e.problems:
            res.add(Violation("model-invalid", model_path, p, "fix the problem in the model (`nines check` lists them all)."))
        return res
    res = gate(model, inventory, **kwargs)
    res.checked.insert(0, "model-invalid")
    return res
