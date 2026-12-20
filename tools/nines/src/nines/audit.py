"""Inventory audit: does the model account for everything the app has?

The denominator is only as big as the model, so a screen nobody wrote down is a blind spot no coverage number shows.
An app-specific extractor (a script that reads the app's source, its navigation graph, its layouts) writes an
inventory: every page, route, dialog or sheet the app declares. A node claims items with `covers: [ids]`; what no
node covers and the model's `inventory.ignore` does not explain is `unclaimed`. Ids a node covers that the inventory
no longer has are `stale`: the app lost something the model still counts.

    {"items": [{"id": "page:FinanceDetail.QuotePage", "kind": "page", "label": "Quote", "source": "path:line"}, ...]}

`kind`, `label` and `source` are free text for people; only `id` (unique) is used to match.
"""
from __future__ import annotations

import fnmatch
import json
from dataclasses import dataclass, field

from .model import Model


class InventoryError(ValueError):
    """An inventory file that is not the documented shape."""


def load_inventory(path: str) -> dict:
    try:
        with open(path) as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        raise InventoryError(f"{path}: cannot read: {e}") from e
    return check_inventory(data, path)


def check_inventory(data, where: str = "inventory") -> dict:
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise InventoryError(f"{where}: expected {{\"items\": [...]}}")
    seen: set[str] = set()
    for i, it in enumerate(items):
        if not isinstance(it, dict) or not isinstance(it.get("id"), str) or not it["id"]:
            raise InventoryError(f"{where}: item {i} needs an `id` string")
        if it["id"] in seen:
            raise InventoryError(f"{where}: id {it['id']!r} appears twice")
        seen.add(it["id"])
    return data


_WILD = set("*?[")


@dataclass
class AuditResult:
    unclaimed: list[dict] = field(default_factory=list)  # items no node covers and no ignore explains
    stale: list[str] = field(default_factory=list)  # covered or ignored ids the inventory no longer has
    claimed: int = 0
    ignored: dict[str, str] = field(default_factory=dict)  # item id -> the reason of the rule that ignored it
    by_kind: dict[str, int] = field(default_factory=dict)  # every item, by kind
    total: int = 0

    @property
    def ok(self) -> bool:
        return not self.unclaimed and not self.stale

    def to_json(self) -> dict:
        return {"ok": self.ok, "total": self.total, "claimed": self.claimed, "ignored": dict(sorted(self.ignored.items())),
                "unclaimed": self.unclaimed, "stale": self.stale, "by_kind": dict(sorted(self.by_kind.items()))}

    def to_markdown(self) -> str:
        out = ["# Inventory audit", "",
               f"{self.total} item(s): {self.claimed} claimed by a node, {len(self.ignored)} ignored, "
               f"{len(self.unclaimed)} unclaimed; {len(self.stale)} stale id(s).",
               "By kind: " + (", ".join(f"{k} {n}" for k, n in sorted(self.by_kind.items())) or "none"), ""]
        if self.unclaimed:
            out += ["## Unclaimed (the denominator cannot see these)", ""]
            kinds: dict[str, list[dict]] = {}
            for it in self.unclaimed:
                kinds.setdefault(str(it.get("kind") or "(no kind)"), []).append(it)
            for kind, its in sorted(kinds.items()):
                out += [f"### {kind} ({len(its)})", ""]
                for it in its:
                    label = f" {it['label']}" if it.get("label") else ""
                    src = f" ({it['source']})" if it.get("source") else ""
                    out.append(f"- `{it['id']}`{label}{src}")
                out.append("")
        if self.stale:
            out += ["## Stale (a node covers or an ignore names an id the inventory no longer has)", ""]
            out += [f"- `{i}`" for i in self.stale] + [""]
        if self.ok:
            out += ["Everything the inventory lists is claimed or ignored.", ""]
        return "\n".join(out)


def audit(model: Model, inventory: dict) -> AuditResult:
    items = check_inventory(inventory)["items"]
    ids = {it["id"] for it in items}
    covered = {c for n in model.nodes.values() for c in n.covers}
    res = AuditResult(total=len(items))
    for it in items:
        res.by_kind[str(it.get("kind") or "(no kind)")] = res.by_kind.get(str(it.get("kind") or "(no kind)"), 0) + 1
        if it["id"] in covered:
            res.claimed += 1
            continue
        # Exact ids first, then patterns in the order written: the first rule that matches gives the reason.
        rule = next((k for k in model.inventory_ignore if k == it["id"]), None) or \
            next((k for k in model.inventory_ignore if fnmatch.fnmatchcase(it["id"], k)), None)
        if rule is not None:
            res.ignored[it["id"]] = model.inventory_ignore[rule]
        else:
            res.unclaimed.append(it)
    exact_ignores = {k for k in model.inventory_ignore if not _WILD & set(k)}
    res.stale = sorted((covered | exact_ignores) - ids)
    return res
