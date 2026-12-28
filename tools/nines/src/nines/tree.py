"""What is on screen: the accessibility tree as flat records, selectors over it, and a structural fingerprint.

Every executor (apksim's control channel, adb's `uiautomator dump`, an in-process test) reduces its screen to a
`Screen` of `UiNode`s, so identity rules, checks and actions are written once.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any, Iterable

# Flag letters, as apksim's `nodes tree` writes them: c clickable, l long-clickable, e editable, k checkable,
# K checked, s scrollable, f focusable, p password, d disabled, v visible to the user, t text cut off.
STRUCT_FLAGS = "clekps"


@dataclass(frozen=True)
class UiNode:
    depth: int
    cls: str
    rid: str
    flags: str
    box: tuple[int, int, int, int]  # left, top, right, bottom in device pixels
    text: str = ""
    desc: str = ""
    hint: str = ""

    @property
    def visible(self) -> bool:
        return "v" in self.flags

    @property
    def clickable(self) -> bool:
        return "c" in self.flags

    @property
    def enabled(self) -> bool:
        return "d" not in self.flags

    @property
    def label(self) -> str:
        return self.text or self.desc

    def centre(self) -> tuple[int, int]:
        l, t, r, b = self.box
        return (l + r) // 2, (t + b) // 2

    def to_json(self) -> dict:
        return {"depth": self.depth, "cls": self.cls, "rid": self.rid, "flags": self.flags, "box": list(self.box),
                "text": self.text, "desc": self.desc, "hint": self.hint}


@dataclass
class Screen:
    """One read of the device: the foreground activity (or "" when the app has gone) and its nodes, in tree order."""
    activity: str
    nodes: list[UiNode] = field(default_factory=list)

    @property
    def gone(self) -> bool:
        return not self.activity or self.activity == "none"

    def texts(self) -> list[str]:
        return [n.label for n in self.nodes if n.visible and n.label]

    def size(self) -> tuple[int, int]:
        roots = [n for n in self.nodes if n.depth == 0]
        return (max([n.box[2] for n in roots] or [1]) or 1, max([n.box[3] for n in roots] or [1]) or 1)

    def fingerprint(self) -> str:
        """`Activity-HASH`, the same id apksim's crawler gives a screen (scripts/crawl.py `structure`): class, view
        id, purpose flags and coarse position of every visible node, runs of identical siblings written once, no text.
        Two reads of one screen with different data agree; a node that appears or goes changes it."""
        if self.gone:
            return "EXIT"
        kids = _children(self.nodes)
        w, h = self.size()
        c = "|".join(_canon(self.nodes, kids, i, w, h, False) for i in kids[-1])
        digest = hashlib.sha1((self.activity + "#" + c).encode()).hexdigest()[:8]
        return f"{self.activity.rsplit('.', 1)[-1]}-{digest}"

    def to_json(self) -> dict:
        return {"activity": self.activity, "nodes": [n.to_json() for n in self.nodes]}


def _children(nodes: list[UiNode]) -> dict[int, list[int]]:
    """kids[i]: the visible records directly under record i; kids[-1]: the roots. An invisible node hides its subtree."""
    kids: dict[int, list[int]] = {-1: []}
    stack: list[int] = []
    hidden = None
    for i, n in enumerate(nodes):
        if hidden is not None:
            if n.depth > hidden:
                continue
            hidden = None
        if not n.visible:
            hidden = n.depth
            continue
        while stack and nodes[stack[-1]].depth >= n.depth:
            stack.pop()
        kids.setdefault(i, [])
        kids[stack[-1] if stack else -1].append(i)
        stack.append(i)
    return kids


def _canon(nodes, kids, i, w, h, scrolling) -> str:
    n = nodes[i]
    cx, cy = n.centre()
    col = min(2, max(0, cx * 3 // w))
    row = "-" if scrolling else ("T" if cy < h * 0.15 else "B" if cy > h * 0.85 else "M")
    flags = "".join(c for c in STRUCT_FLAGS if c in n.flags)
    inner = scrolling or "s" in n.flags
    parts: list[list] = []
    for k in kids.get(i, []):
        s = _canon(nodes, kids, k, w, h, inner)
        if parts and parts[-1][0] == s:
            parts[-1][1] += 1
        else:
            parts.append([s, 1])
    body = ",".join(s + ("*" if c > 1 else "") for s, c in parts)
    return f"{n.cls.rsplit('.', 1)[-1]}:{n.rid}:{flags}:{col}{row}({body})"


def parse_apksim_tree(reply: str) -> list[UiNode]:
    """The records of apksim's `nodes tree`: U+001E between records, tabs between depth, class, id, flags,
    l,t,r,b, text, description, hint."""
    out = []
    for part in reply.split("\x1e"):
        f = part.strip("\n").split("\t")
        if len(f) < 5 or not f[0].strip().isdigit():
            continue
        f += [""] * (8 - len(f))
        try:
            box = tuple(int(x) for x in f[4].split(","))
        except ValueError:
            continue
        if len(box) == 4:
            out.append(UiNode(int(f[0]), f[1], f[2], f[3], box, f[5], f[6], f[7]))
    return out


# ------------------------------------------------------------------------------------------------- selectors

_SELECTOR_KEYS = {"id", "text", "text_contains", "text_matches", "desc", "desc_contains", "desc_matches", "cls",
                  "clickable", "enabled", "index"}


class SelectorError(ValueError):
    pass


@dataclass(frozen=True)
class Selector:
    """Picks nodes of a screen. Every field given must hold; `index` then picks one of the matches (0 = first)."""
    id: str | None = None
    text: str | None = None
    text_contains: str | None = None
    text_matches: str | None = None
    desc: str | None = None
    desc_contains: str | None = None
    desc_matches: str | None = None
    cls: str | None = None
    clickable: bool | None = None
    enabled: bool | None = None
    index: int | None = None

    @staticmethod
    def parse(raw: Any) -> "Selector":
        """A mapping of the fields above; a bare string is shorthand for {text: ...}."""
        if isinstance(raw, Selector):
            return raw
        if isinstance(raw, str):
            return Selector(text=raw)
        if not isinstance(raw, dict) or not raw:
            raise SelectorError(f"a selector is a mapping or a text, not {raw!r}")
        unknown = set(raw) - _SELECTOR_KEYS
        if unknown:
            raise SelectorError(f"unknown selector field(s) {sorted(unknown)} in {raw!r}")
        for k in ("text_matches", "desc_matches"):
            if raw.get(k) is not None:
                if not isinstance(raw[k], str):
                    raise SelectorError(f"{k} takes a regular expression as text, not {raw[k]!r}")
                try:
                    re.compile(raw[k])
                except re.error as e:
                    raise SelectorError(f"{k} {raw[k]!r}: {e}") from None
        return Selector(**raw)

    def accepts(self, n: UiNode) -> bool:
        if self.id is not None and not _id_is(n.rid, self.id):
            return False
        if self.text is not None and n.text != self.text:
            return False
        if self.text_contains is not None and self.text_contains not in n.text:
            return False
        if self.text_matches is not None and not re.search(self.text_matches, n.text):
            return False
        if self.desc is not None and n.desc != self.desc:
            return False
        if self.desc_contains is not None and self.desc_contains not in n.desc:
            return False
        if self.desc_matches is not None and not re.search(self.desc_matches, n.desc):
            return False
        if self.cls is not None and n.cls != self.cls and n.cls.rsplit(".", 1)[-1] != self.cls:
            return False
        if self.clickable is not None and n.clickable != self.clickable:
            return False
        if self.enabled is not None and n.enabled != self.enabled:
            return False
        return True

    def find(self, screen: Screen) -> list[UiNode]:
        """The visible nodes this selector picks, in tree order."""
        found = [n for n in screen.nodes if n.visible and self.accepts(n)]
        if self.index is not None:
            return [found[self.index]] if -len(found) <= self.index < len(found) else []
        return found

    def to_json(self) -> dict:
        return {k: getattr(self, k) for k in sorted(_SELECTOR_KEYS) if getattr(self, k) is not None}

    def __str__(self):
        return ", ".join(f"{k}={v!r}" for k, v in self.to_json().items())


def _id_is(rid: str, want: str) -> bool:
    """A Compose test tag is the whole id; a View's is `package:id/name`, matched by its name too."""
    return rid == want or rid.endswith(":id/" + want) or rid.endswith("/" + want)


def tap_target(screen: Screen, node: UiNode) -> UiNode:
    """What to tap for [node]: itself when clickable, else its nearest clickable ancestor (a label inside a row or a
    tab), else itself."""
    if node.clickable:
        return node
    try:
        i = next(k for k, n in enumerate(screen.nodes) if n is node)
    except StopIteration:
        return node
    depth = node.depth
    for j in range(i - 1, -1, -1):
        cand = screen.nodes[j]
        if cand.depth < depth:
            depth = cand.depth
            if cand.clickable and cand.visible:
                return cand
    return node


@dataclass(frozen=True)
class MatchRule:
    """Recognises a screen: every `all` selector finds something, at least one `any` does (when given), no `none`
    does, the activity's name ends with `activity` (when given), and the structural fingerprint is one of
    `fingerprint` (when given; what a model drafted from a crawl starts with)."""
    all: tuple[Selector, ...] = ()
    any: tuple[Selector, ...] = ()
    none: tuple[Selector, ...] = ()
    activity: str | None = None
    fingerprint: tuple[str, ...] = ()

    @staticmethod
    def parse(raw: Any) -> "MatchRule":
        if isinstance(raw, MatchRule):
            return raw
        if raw is None:
            return MatchRule()
        if isinstance(raw, (str, list)):
            raw = {"all": raw if isinstance(raw, list) else [raw]}
        if not isinstance(raw, dict):
            raise SelectorError(f"a match rule is a mapping, not {raw!r}")
        unknown = set(raw) - {"all", "any", "none", "activity", "fingerprint"} - _SELECTOR_KEYS
        if unknown:
            raise SelectorError(f"unknown match field(s) {sorted(unknown)}")
        # {id: x} or {text: y} directly is shorthand for all: [that].
        inline = {k: raw[k] for k in raw if k in _SELECTOR_KEYS}

        def many(key):
            v = raw.get(key) or []
            return tuple(Selector.parse(s) for s in (v if isinstance(v, list) else [v]))

        fp = raw.get("fingerprint") or []
        return MatchRule(all=many("all") + ((Selector.parse(inline),) if inline else ()), any=many("any"),
                         none=many("none"), activity=raw.get("activity"),
                         fingerprint=tuple(fp if isinstance(fp, list) else [fp]))

    @property
    def empty(self) -> bool:
        return not (self.all or self.any or self.none or self.activity or self.fingerprint)

    def matches(self, screen: Screen, fingerprint: str | None = None) -> bool:
        if self.empty or screen.gone:
            return False
        if self.activity and not screen.activity.endswith(self.activity):
            return False
        if self.fingerprint and (fingerprint or screen.fingerprint()) not in self.fingerprint:
            return False
        if not all(s.find(screen) for s in self.all):
            return False
        if self.any and not any(s.find(screen) for s in self.any):
            return False
        return not any(s.find(screen) for s in self.none)

    def to_json(self) -> dict:
        out: dict = {}
        for k in ("all", "any", "none"):
            if getattr(self, k):
                out[k] = [s.to_json() for s in getattr(self, k)]
        if self.activity:
            out["activity"] = self.activity
        if self.fingerprint:
            out["fingerprint"] = list(self.fingerprint)
        return out


def texts_of(nodes: Iterable[UiNode]) -> list[str]:
    return [n.label for n in nodes if n.visible and n.label]
