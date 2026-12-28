"""`nines inventory`: a source inventory of an app's UI surfaces, driven by a YAML config.

The denominator of a model is only as big as the model, so a screen nobody wrote down is a blind spot. This reads the
app's sources (Kotlin, Java and Android XML) with regular expressions and indentation, no build and no language model,
and writes the `{"items": [{"id", "kind", "label", "source"}]}` file that `nines audit --inventory` consumes.
docs/inventory.md is the config reference.

    nines inventory --config inventory.yaml [--out inventory.json] [--check]
"""
from __future__ import annotations

import argparse
import fnmatch
import glob
import json
import os
import re
import string
import sys
from dataclasses import dataclass, field

import yaml


class InventoryConfigError(ValueError):
    """A config that is not the documented shape."""


# ---------------------------------------------------------------------------------------------
# Config

SELECTORS = ("enum", "sealed", "declarations", "calls", "functions", "sealed_matching", "enum_matching",
             "xml_tags", "manifest_activities", "classes_extending")
RULE_KEYS = set(SELECTORS) | {"kind", "id", "label", "id_prefix", "in", "annotated", "top_level", "id_attr",
                              "include_abstract"}
TOP_KEYS = {"base", "roots", "exclude", "skip_annotated", "rules", "stats"}
SOURCE_EXTS = (".kt", ".java", ".xml")
TEMPLATE_VARS = {"kind", "type", "name", "human", "file", "fun", "callee", "prefix", "path", "tag"}


def _strs(value, where: str) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return list(value)
    raise InventoryConfigError(f"{where}: expected a string or a list of strings")


def _check_template(text: str, where: str):
    try:
        names = {f for _, f, _, _ in string.Formatter().parse(text) if f}
    except ValueError as e:
        raise InventoryConfigError(f"{where}: bad template {text!r}: {e}") from e
    bad = names - TEMPLATE_VARS
    if bad:
        raise InventoryConfigError(f"{where}: unknown placeholder(s) {sorted(bad)} (known: {sorted(TEMPLATE_VARS)})")


def _check_regex(text: str, where: str):
    try:
        re.compile(text)
    except re.error as e:
        raise InventoryConfigError(f"{where}: bad regular expression {text!r}: {e}") from e


def load_config(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            cfg = yaml.safe_load(f)
    except (OSError, yaml.YAMLError) as e:
        raise InventoryConfigError(f"{path}: cannot read: {e}") from e
    return check_config(cfg, path)


def check_config(cfg, where: str = "config") -> dict:
    if not isinstance(cfg, dict):
        raise InventoryConfigError(f"{where}: expected a mapping")
    unknown = set(cfg) - TOP_KEYS
    if unknown:
        raise InventoryConfigError(f"{where}: unknown key(s) {sorted(unknown)} (known: {sorted(TOP_KEYS)})")
    if "roots" not in cfg:
        raise InventoryConfigError(f"{where}: `roots` is required")
    cfg = dict(cfg)
    for key in ("roots", "exclude", "skip_annotated"):
        cfg[key] = _strs(cfg.get(key) or [], f"{where}: {key}")
    if not cfg["roots"]:
        raise InventoryConfigError(f"{where}: `roots` is empty")
    if cfg.get("base") is not None and not isinstance(cfg["base"], str):
        raise InventoryConfigError(f"{where}: `base` must be a path")
    stats = cfg.get("stats") or {}
    if not isinstance(stats, dict):
        raise InventoryConfigError(f"{where}: `stats` is a mapping of name to regular expression")
    for k, v in stats.items():
        if not isinstance(v, str):
            raise InventoryConfigError(f"{where}: stats.{k} must be a regular expression")
        _check_regex(v, f"{where}: stats.{k}")
    cfg["stats"] = dict(stats)
    rules = cfg.get("rules")
    if not isinstance(rules, list) or not rules:
        raise InventoryConfigError(f"{where}: `rules` must be a non-empty list")
    out = []
    for i, r in enumerate(rules):
        w = f"{where}: rules[{i}]"
        if not isinstance(r, dict):
            raise InventoryConfigError(f"{w}: expected a mapping")
        bad = set(r) - RULE_KEYS
        if bad:
            raise InventoryConfigError(f"{w}: unknown key(s) {sorted(bad)} (known: {sorted(RULE_KEYS)})")
        if not isinstance(r.get("kind"), str) or not r["kind"]:
            raise InventoryConfigError(f"{w}: `kind` is required")
        if not any(s in r for s in SELECTORS):
            raise InventoryConfigError(f"{w}: needs one of {', '.join(SELECTORS)}")
        r = dict(r)
        for key in ("enum", "sealed", "calls", "xml_tags", "classes_extending", "in", "annotated"):
            if key in r:
                r[key] = _strs(r[key], f"{w}: {key}")
        for key in ("declarations", "functions", "sealed_matching", "enum_matching"):
            if key in r:
                if not isinstance(r[key], str):
                    raise InventoryConfigError(f"{w}: {key} must be a regular expression")
                _check_regex(r[key], f"{w}: {key}")
        for key in ("id", "label"):
            if key in r:
                _check_template(str(r[key]), f"{w}: {key}")
        out.append(r)
    cfg["rules"] = out
    return cfg


# ---------------------------------------------------------------------------------------------
# Globs

_glob_cache: dict[str, re.Pattern] = {}


def glob_to_regex(pattern: str) -> re.Pattern:
    """`**` crosses directories, `*` and `?` do not; a pattern with no `/` also matches a bare file name."""
    if pattern in _glob_cache:
        return _glob_cache[pattern]
    i, out, n = 0, "", len(pattern)
    while i < n:
        if pattern.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif pattern.startswith("**", i):
            out += ".*"
            i += 2
        elif pattern[i] == "*":
            out += "[^/]*"
            i += 1
        elif pattern[i] == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(pattern[i])
            i += 1
    rx = re.compile(out)
    _glob_cache[pattern] = rx
    return rx


def glob_match(pattern: str, rel: str) -> bool:
    rx = glob_to_regex(pattern)
    if rx.fullmatch(rel):
        return True
    return "/" not in pattern and bool(rx.fullmatch(rel.rsplit("/", 1)[-1]))


def any_glob(patterns, rel: str) -> bool:
    return any(glob_match(p, rel) for p in patterns)


# ---------------------------------------------------------------------------------------------
# Reading and masking


def mask(src: str) -> str:
    """Blank out comments, string and char literal contents (keeping newlines and offsets)."""
    out = list(src)
    n = len(src)
    i = 0

    def blank(a, b):
        for k in range(a, b):
            if out[k] != "\n":
                out[k] = " "

    while i < n:
        c = src[i]
        if src.startswith("//", i):
            j = src.find("\n", i)
            j = n if j < 0 else j
            blank(i, j)
            i = j
        elif src.startswith("/*", i):
            depth, j = 1, i + 2
            while j < n and depth:
                if src.startswith("/*", j):
                    depth += 1
                    j += 2
                elif src.startswith("*/", j):
                    depth -= 1
                    j += 2
                else:
                    j += 1
            blank(i, j)
            i = j
        elif src.startswith('"""', i):
            j = src.find('"""', i + 3)
            j = n if j < 0 else j + 3
            blank(i + 1, j - 1)
            i = j
        elif c == '"':
            j = i + 1
            while j < n and src[j] != '"' and src[j] != "\n":
                j += 2 if src[j] == "\\" else 1
            blank(i + 1, j)
            i = j + 1
        elif c == "'" and re.match(r"'(\\.[^']*|[^\\'])'", src[i:i + 12]):
            m = re.match(r"'(\\.[^']*|[^\\'])'", src[i:i + 12])
            blank(i + 1, i + m.end() - 1)
            i += m.end()
        else:
            i += 1
    return "".join(out)


def mask_xml(src: str) -> str:
    out = list(src)
    for m in re.finditer(r"<!--.*?-->", src, re.S):
        for k in range(m.start(), m.end()):
            if out[k] != "\n":
                out[k] = " "
    return "".join(out)


class SourceFile:
    def __init__(self, base: str, rel: str):
        self.rel = rel
        self.base = os.path.basename(rel).rsplit(".", 1)[0]
        self.lang = {"kt": "kotlin", "java": "java", "xml": "xml"}[rel.rsplit(".", 1)[-1]]
        with open(os.path.join(base, rel), encoding="utf-8", errors="replace") as f:
            self.raw = f.read()
        self.text = mask_xml(self.raw) if self.lang == "xml" else mask(self.raw)
        self.line_starts = [0]
        for m in re.finditer("\n", self.text):
            self.line_starts.append(m.end())
        self._funs = None

    def line_of(self, pos: int) -> int:
        lo, hi = 0, len(self.line_starts) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self.line_starts[mid] <= pos:
                lo = mid
            else:
                hi = mid - 1
        return lo + 1

    def indent_of(self, pos: int) -> int:
        ls = self.text.rfind("\n", 0, pos) + 1
        seg = self.text[ls:pos]
        return len(seg) - len(seg.lstrip())

    def match_close(self, pos: int, open_ch: str, close_ch: str) -> int:
        """Index just past the bracket matching the one at pos."""
        depth, j, n = 0, pos, len(self.text)
        while j < n:
            ch = self.text[j]
            if ch == open_ch:
                depth += 1
            elif ch == close_ch:
                depth -= 1
                if depth == 0:
                    return j + 1
            j += 1
        return n


# ---------------------------------------------------------------------------------------------
# Functions

KT_FUN_RE = re.compile(r"(?<![\w.])fun\s+(?:<[^>\n]*>\s*)?(?:[\w<>?,. ]+\.)?(\w+)\s*\(")
JAVA_METHOD_RE = re.compile(
    r"^[ \t]*(?:@[\w.]+(?:\([^)\n]*\))?[ \t]+)*"
    r"(?:(?:public|private|protected|static|final|abstract|synchronized|native|default|strictfp)\s+)*"
    r"(?:<[^>\n]*>\s+)?(?:[\w.]+(?:<[^>\n]*>)?(?:\[\])*\s+)?(\w+)\s*\(", re.M)
JAVA_NOT_METHODS = {"if", "for", "while", "switch", "catch", "synchronized", "return", "new", "else", "try", "throw",
                    "do", "super", "this", "assert"}


def annotations_above(f: SourceFile, pos: int) -> str:
    """The annotation text on the lines directly above (and on) the declaration at pos."""
    ls = f.text.rfind("\n", 0, pos) + 1
    parts = [f.text[ls:pos]]
    k = ls
    while k > 0:
        pls = f.text.rfind("\n", 0, k - 1) + 1
        line = f.text[pls:k - 1].strip()
        if line.startswith("@") or (line.startswith("(") or line.endswith(")") and "@" in line):
            parts.append(line)
            k = pls
        else:
            break
    return " ".join(parts)


def _kotlin_funs(f: SourceFile) -> list:
    res = []
    for m in KT_FUN_RE.finditer(f.text):
        start = m.start()
        paren = m.end() - 1
        after = f.match_close(paren, "(", ")")
        indent = f.indent_of(start)
        j, n = after, len(f.text)
        body_start = body_end = None
        while j < n:
            ch = f.text[j]
            if ch == "{":
                body_start, body_end = j, f.match_close(j, "{", "}")
                break
            if ch == "=" and f.text[j + 1:j + 2] != "=":
                body_start = j
                # Expression body: until the next line at indent <= the fun's that is not a continuation.
                k = f.text.find("\n", j)
                end = n
                while 0 <= k < n:
                    nxt = f.text.find("\n", k + 1)
                    nxt = n if nxt < 0 else nxt
                    line = f.text[k + 1:nxt]
                    if line.strip() and (len(line) - len(line.lstrip())) <= indent \
                            and not line.lstrip().startswith((")", "}", ".", "?", ":", "&&", "||")):
                        end = k
                        break
                    k = nxt if nxt < n else -1
                body_end = end
                break
            if ch == "\n" and re.match(r"\s*\n|\s*(@|fun |val |var |class |object |interface |private |internal |public )",
                                       f.text[j:j + 40]) and f.text[j:after + 1].strip() == "":
                break
            if ch == "\n":
                nxt = f.text[j + 1:j + 60].lstrip()
                if re.match(r"(@|fun\b|val\b|var\b|class\b|object\b|interface\b|private\b|internal\b|public\b|data\b|enum\b|sealed\b)", nxt) \
                        and len(f.text[j + 1:j + 60]) - len(nxt) <= indent:
                    break  # abstract / interface declaration without a body
            j += 1
        if body_start is None:
            continue
        res.append((m.group(1), start, body_start, body_end, indent, annotations_above(f, start)))
    return res


def _java_funs(f: SourceFile) -> list:
    res = []
    for m in JAVA_METHOD_RE.finditer(f.text):
        name = m.group(1)
        if name in JAVA_NOT_METHODS:
            continue
        paren = m.end() - 1
        after = f.match_close(paren, "(", ")")
        mm = re.match(r"\s*(?:throws\s+[\w.,\s]+)?\{", f.text[after:after + 200])
        if not mm:
            continue
        body = after + mm.end() - 1
        start = m.start() + (len(m.group(0)) - len(m.group(0).lstrip()))
        res.append((name, start, body, f.match_close(body, "{", "}"), f.indent_of(start), annotations_above(f, start)))
    return res


def funs(f: SourceFile) -> list:
    """[(name, start, body_start, body_end, indent, annotations)] for every function with a body."""
    if f._funs is None:
        f._funs = _kotlin_funs(f) if f.lang == "kotlin" else _java_funs(f) if f.lang == "java" else []
    return f._funs


def enclosing_fun(f: SourceFile, pos: int):
    """The innermost named function whose body holds pos (a lambda is not one: it belongs to the function around it)."""
    best = None
    for fn in funs(f):
        if fn[2] <= pos < fn[3] and (best is None or fn[1] > best[1]):
            best = fn
    return best


def has_annotation(ann_text: str, patterns) -> bool:
    names = re.findall(r"@([\w.]+)", ann_text)
    for p in patterns:
        p = p.lstrip("@")
        if any(fnmatch.fnmatchcase(n, p) for n in names):
            return True
    return False


# ---------------------------------------------------------------------------------------------
# Declarations

KT_DECL_RE = re.compile(
    r"(?<![\w.])((?:(?:sealed|data|value|enum|abstract|open|private|internal|public|inner|annotation|fun)\s+)*)"
    r"(class|object|interface)\s+(\w+)")
JAVA_DECL_RE = re.compile(
    r"(?<![\w.@])((?:(?:public|protected|private|static|final|abstract|sealed|non-sealed|strictfp)\s+)*)"
    r"(class|interface|enum)\s+(\w+)")


def _decl_header(f: SourceFile, m_end: int):
    """After a Kotlin class/object name: skip generics and constructor; (supertypes text, body start or None)."""
    t = f.text
    j = m_end
    n = len(t)
    while j < n and t[j] in " \t":
        j += 1
    if j < n and t[j] == "<":
        j = f.match_close(j, "<", ">")
    mm = re.match(r"\s*(?:(?:private|internal|public|protected)\s+)?(?:constructor\s*)?(?=\()", t[j:j + 40])
    if mm and t[j + mm.end():j + mm.end() + 1] == "(":
        j = f.match_close(j + mm.end(), "(", ")")
    k = j
    supers = ""
    mm = re.match(r"\s*:", t[k:k + 20])
    if mm:
        k += mm.end()
        depth = 0
        s = k
        while k < n:
            ch = t[k]
            if ch in "(<[":
                depth += 1
            elif ch in ")>]":
                depth -= 1
            elif ch == "{" and depth <= 0:
                break
            elif ch == "\n" and depth <= 0:
                nxt = t[k + 1:k + 80].lstrip()
                if t[s:k].strip() and not nxt.startswith((",", "where")) and not t[s:k].rstrip().endswith(","):
                    break  # the supertypes end at a line that does not continue them
            k += 1
        supers = t[s:k]
    body = None
    mm = re.match(r"\s*\{", t[k:k + 40])
    if mm:
        body = k + mm.end() - 1
    return supers, body


def _java_header(f: SourceFile, m_end: int):
    t = f.text
    j = m_end
    n = len(t)
    while j < n and t[j] in " \t":
        j += 1
    if j < n and t[j] == "<":
        j = f.match_close(j, "<", ">")
    k = t.find("{", j)
    if k < 0:
        return "", None
    head = re.split(r"\bpermits\b", t[j:k])[0]
    head = re.sub(r"\b(extends|implements)\b", ",", head).strip(" ,\n\t")
    return head, k


def declarations(files) -> list[dict]:
    """Every class/object/interface: dict(name, kind, mods, file, pos, supers, body)."""
    decls = []
    for f in files:
        if f.lang == "kotlin":
            for m in KT_DECL_RE.finditer(f.text):
                mods = m.group(1).split()
                pre = f.text[max(0, m.start() - 12):m.start()]
                if m.group(2) == "object" and pre.rstrip().endswith("companion"):
                    continue
                supers, body = _decl_header(f, m.end())
                decls.append(dict(name=m.group(3), kind=m.group(2), mods=mods, file=f, pos=m.start(),
                                  supers=supers, body=body))
        elif f.lang == "java":
            for m in JAVA_DECL_RE.finditer(f.text):
                mods = m.group(1).split()
                kind = m.group(2)
                if kind == "enum":
                    mods.append("enum")
                    kind = "class"
                supers, body = _java_header(f, m.end())
                decls.append(dict(name=m.group(3), kind=kind, mods=mods, file=f, pos=m.start(),
                                  supers=supers, body=body))
    return decls


def super_names(supers: str) -> list[str]:
    """Bare type names (last identifier of each dotted path) among the supertypes."""
    out, depth, cur = [], 0, ""
    for ch in supers:
        if ch in "(<[":
            depth += 1
        elif ch in ")>]":
            depth -= 1
        elif ch == "," and depth == 0:
            out.append(cur)
            cur = ""
            continue
        if depth == 0 and ch not in "()<>[]":
            cur += ch
    out.append(cur)
    names = []
    for part in out:
        mm = re.match(r"([\w.]+)", part.strip())
        if mm:
            names.append(mm.group(1).split(".")[-1])
    return names


def subtypes(decls, parent: str) -> list[dict]:
    """Direct object/class subtypes of `parent`, anywhere (nested in its body or declared beside it)."""
    return [d for d in decls if d["kind"] in ("class", "object") and "enum" not in d["mods"]
            and parent in super_names(d["supers"])]


def enum_entries(f: SourceFile, decl: dict) -> list[tuple[str, int]]:
    """[(name, pos)] of an enum's entries, with or without arguments and bodies."""
    t = f.text
    body = decl["body"]
    if body is None:
        return []
    end = f.match_close(body, "{", "}")
    j = body + 1
    res = []
    while j < end - 1:
        mm = re.match(r"\s*(?:@\w+(?:\([^)]*\))?\s*)*(\w+)", t[j:end])
        if not mm or not re.match(r"[A-Za-z_]\w*$", mm.group(1)):
            break
        name = mm.group(1)
        pos = j + mm.start(1)
        k = j + mm.end()
        if t[k:k + 1] == "(":
            k = f.match_close(k, "(", ")")
        mm2 = re.match(r"\s*\{", t[k:end])
        if mm2:
            k = f.match_close(k + mm2.end() - 1, "{", "}")
        res.append((name, pos))
        mm3 = re.match(r"\s*,", t[k:end])
        if mm3:
            j = k + mm3.end()
            continue
        break
    return res


# ---------------------------------------------------------------------------------------------
# Extraction


def humanize(s: str) -> str:
    if s.isupper():
        return s.replace("_", " ").capitalize()
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", s).replace("_", " ").lower().capitalize()


@dataclass
class Found:
    id: str
    kind: str
    label: str
    path: str
    line: int


@dataclass
class Scan:
    files: list = field(default_factory=list)
    decls: list = field(default_factory=list)
    root_dirs: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    skipped: dict = field(default_factory=dict)  # rel -> [(start, end)] of functions to ignore


def _expand_roots(base: str, roots: list[str], warnings: list[str]) -> list[str]:
    dirs = []
    for pattern in roots:
        hits = [h for h in sorted(glob.glob(os.path.join(base, pattern), recursive=True)) if os.path.isdir(h)]
        if not hits:
            warnings.append(f"root {pattern!r} matches no directory under {base}")
        for h in hits:
            rel = os.path.relpath(h, base).replace(os.sep, "/")
            if rel not in dirs:
                dirs.append(rel)
    return dirs


def _collect(base: str, cfg: dict, scan: Scan):
    scan.root_dirs = _expand_roots(base, cfg["roots"], scan.warnings)
    seen = set()
    for d in scan.root_dirs:
        for dirpath, dirnames, names in os.walk(os.path.join(base, d)):
            dirnames.sort()
            for n in sorted(names):
                if not n.endswith(SOURCE_EXTS):
                    continue
                rel = os.path.relpath(os.path.join(dirpath, n), base).replace(os.sep, "/")
                if rel in seen or any_glob(cfg["exclude"], rel):
                    continue
                seen.add(rel)
                scan.files.append(SourceFile(base, rel))
    scan.files.sort(key=lambda f: f.rel)
    code = [f for f in scan.files if f.lang != "xml"]
    scan.decls = declarations(code)
    if cfg["skip_annotated"]:
        for f in code:
            spans = [(fn[1], fn[3]) for fn in funs(f) if has_annotation(fn[5], cfg["skip_annotated"])]
            if spans:
                scan.skipped[f.rel] = spans


def _skipped(scan: Scan, f: SourceFile, pos: int) -> bool:
    return any(a <= pos < b for a, b in scan.skipped.get(f.rel, ()))


def _fill(template: str, **vars_) -> str:
    return template.format_map({k: ("" if v is None else v) for k, v in vars_.items()})


def _simple(name: str) -> str:
    return name.rsplit(".", 1)[-1]


def _run_rule(rule: dict, scan: Scan, cfg: dict) -> list[Found]:
    kind = rule["kind"]
    found: list[Found] = []
    files_in = lambda f: "in" not in rule or any_glob(rule["in"], f.rel)  # noqa: E731

    def add(default_id, default_label, f, pos, **vars_):
        vars_.setdefault("kind", kind)
        vars_.setdefault("file", f.base)
        vars_.setdefault("path", f.rel)
        vars_.setdefault("prefix", rule.get("id_prefix", ""))
        vars_["human"] = humanize(vars_.get("name") or "")
        found.append(Found(_fill(rule.get("id", default_id), **vars_), kind,
                           _fill(rule.get("label", default_label), **vars_), f.rel, f.line_of(pos)))

    def entries(d, type_name):
        for name, pos in enum_entries(d["file"], d):
            add("{kind}:{type}.{name}", "{type} {name}", d["file"], pos, type=type_name, name=name)

    def subs(parent):
        for s in subtypes(scan.decls, parent):
            if not _skipped(scan, s["file"], s["pos"]) and files_in(s["file"]):
                add("{kind}:{type}.{name}", "{type} {name}", s["file"], s["pos"], type=parent, name=s["name"])

    def is_enum(d):
        return "enum" in d["mods"]

    def live(d):
        return files_in(d["file"]) and not _skipped(scan, d["file"], d["pos"])

    for parent in rule.get("sealed", []):
        subs(parent)
    for en in rule.get("enum", []):
        for d in scan.decls:
            if d["name"] == en and is_enum(d) and live(d):
                entries(d, en)
    if "sealed_matching" in rule:
        rx = re.compile(rule["sealed_matching"])
        for d in scan.decls:
            if rx.fullmatch(d["name"]) and "sealed" in d["mods"] and not is_enum(d) and live(d):
                subs(d["name"])
    if "enum_matching" in rule:
        rx = re.compile(rule["enum_matching"])
        for d in scan.decls:
            if rx.fullmatch(d["name"]) and is_enum(d) and live(d):
                entries(d, d["name"])
    if "declarations" in rule:
        rx = re.compile(rule["declarations"])
        for d in scan.decls:
            if d["kind"] in ("class", "object") and not is_enum(d) and rx.fullmatch(d["name"]) and live(d):
                add("{kind}:{prefix}{name}", "{name}", d["file"], d["pos"], name=d["name"])
    if "classes_extending" in rule:
        known = set(rule["classes_extending"])
        picked: dict[int, dict] = {}
        changed = True
        while changed:  # a class extending a project class that extends Fragment is one too
            changed = False
            for d in scan.decls:
                if id(d) not in picked and d["kind"] == "class" and not is_enum(d) \
                        and known & set(super_names(d["supers"])):
                    picked[id(d)] = d
                    known.add(d["name"])
                    changed = True
        for d in scan.decls:
            if id(d) in picked and live(d) and (rule.get("include_abstract") or "abstract" not in d["mods"]):
                add("{kind}:{name}", "{name}", d["file"], d["pos"], name=d["name"])
    if "functions" in rule:
        rx = re.compile(rule["functions"])
        ann = rule.get("annotated") or []
        for f in scan.files:
            if f.lang == "xml" or not files_in(f):
                continue
            for name, start, _bs, _be, indent, atext in funs(f):
                if not rx.fullmatch(name):
                    continue
                if rule.get("top_level") and indent != 0:
                    continue
                if ann and not has_annotation(atext, ann):
                    continue
                if _skipped(scan, f, start):
                    continue
                add("{kind}:{name}", "{name}", f, start, name=name)
    if "calls" in rule:
        names = "|".join(re.escape(c) for c in rule["calls"])
        kt = re.compile(r"(?<![\w.])(%s)\s*\(" % names)
        jv = re.compile(r"(?<![\w.])new\s+(%s)(?:\.\w+)?\s*\(" % names)
        by_fn: dict[tuple, list] = {}
        for f in scan.files:
            if f.lang == "xml" or not files_in(f):
                continue
            for m in (kt if f.lang == "kotlin" else jv).finditer(f.text):
                ls = f.text.rfind("\n", 0, m.start()) + 1
                if re.search(r"\bfun\s+$", f.text[ls:m.start()]):
                    continue  # the declaration of a function with that name, not a call
                if _skipped(scan, f, m.start()):
                    continue
                fn = enclosing_fun(f, m.start())
                by_fn.setdefault((f.rel, fn[0] if fn else "(file)"), []).append((f, m.start(), m.group(1)))
        for (_rel, fname), sites in by_fn.items():
            for i, (f, pos, callee) in enumerate(sorted(sites, key=lambda s: s[1]), 1):
                n0 = len(found)
                add("{kind}:{file}.{fun}", "{callee}", f, pos, fun=fname, callee=callee, name=fname)
                if i > 1:
                    found[n0].id += "#%d" % i
    if "xml_tags" in rule:
        tags = "|".join(re.escape(t) for t in rule["xml_tags"])
        tag_rx = re.compile(r"<(%s)\b([^>]*)>" % tags)
        attr = rule.get("id_attr", "android:id")
        for f in scan.files:
            if f.lang != "xml" or not files_in(f):
                continue
            for m in tag_rx.finditer(f.text):
                attrs = dict(re.findall(r"([\w:.-]+)\s*=\s*\"([^\"]*)\"", m.group(2)))
                raw = attrs.get(attr) or ""
                name = re.sub(r"^@\+?(?:android:)?id/", "", raw) or _simple(attrs.get("android:name", "")) or m.group(1)
                add("{kind}:{file}.{name}", "{tag} {name}", f, m.start(), name=name, tag=m.group(1))
    if rule.get("manifest_activities"):
        for f in scan.files:
            if f.lang != "xml" or os.path.basename(f.rel) != "AndroidManifest.xml" or not files_in(f):
                continue
            for m in re.finditer(r"<(activity|activity-alias)\b([^>]*)>", f.text):
                attrs = dict(re.findall(r"([\w:.-]+)\s*=\s*\"([^\"]*)\"", m.group(2)))
                name = _simple(attrs.get("android:name", ""))
                if name:
                    add("{kind}:{name}", "{name}", f, m.start(), name=name, tag=m.group(1))
    return found


def _number_duplicates(items: list[Found]) -> list[Found]:
    """Identical ids get `#2`, `#3` in source order; the same id at the same place is one item."""
    uniq, seen = [], set()
    for it in items:
        key = (it.id, it.path, it.line)
        if key not in seen:
            seen.add(key)
            uniq.append(it)
    uniq.sort(key=lambda it: (it.id, it.path, it.line))
    count: dict[str, int] = {}
    for it in uniq:
        count[it.id] = count.get(it.id, 0) + 1
        if count[it.id] > 1:
            it.id += "#%d" % count[it.id]
    uniq.sort(key=lambda it: it.id)
    return uniq


def _stats(cfg: dict, scan: Scan) -> dict:
    out = {}
    for name, pattern in cfg["stats"].items():
        rx = re.compile(pattern)
        per = {}
        for d in scan.root_dirs:
            vals = set()
            for f in scan.files:
                if f.lang != "xml" and (f.rel == d or f.rel.startswith(d + "/")):
                    for m in rx.finditer(f.raw):
                        vals.add(m.group(1) if rx.groups else m.group(0))
            per[d] = len(vals)
        out[f"{name}_per_root"] = dict(sorted(per.items()))
    return out


def generate(cfg: dict, base: str | None = None, warnings: list | None = None) -> dict:
    """Scan the sources and return the inventory document."""
    base = os.path.abspath(base or cfg.get("base") or os.getcwd())
    if not os.path.isdir(base):
        raise InventoryConfigError(f"base {base}: not a directory")
    scan = Scan()
    _collect(base, cfg, scan)
    items: list[Found] = []
    for rule in cfg["rules"]:
        items += _run_rule(rule, scan, cfg)
    final = _number_duplicates(items)
    kinds: dict[str, int] = {}
    for it in final:
        kinds[it.kind] = kinds.get(it.kind, 0) + 1
    stats = {"items_per_kind": dict(sorted(kinds.items()))}
    stats.update(_stats(cfg, scan))
    if warnings is not None:
        warnings.extend(scan.warnings)
    return {"items": [{"id": it.id, "kind": it.kind, "label": it.label, "source": f"{it.path}:{it.line}"} for it in final],
            "stats": stats}


def render(data: dict) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def diff_ids(old_text: str | None, new: dict) -> tuple[list[str], list[str], int]:
    """(added, removed, changed): ids the regenerated inventory has that the file lacks, the reverse, and how many
    shared ids moved or were relabelled."""
    try:
        old = json.loads(old_text) if old_text else {"items": []}
        old_items = {i["id"]: i for i in old.get("items", [])}
    except (ValueError, AttributeError, KeyError, TypeError):
        old_items = {}
    new_items = {i["id"]: i for i in new["items"]}
    added = sorted(set(new_items) - set(old_items))
    removed = sorted(set(old_items) - set(new_items))
    changed = sum(1 for k in set(new_items) & set(old_items) if new_items[k] != old_items[k])
    return added, removed, changed


# ---------------------------------------------------------------------------------------------
# Command


def cmd_inventory(args) -> int:
    try:
        cfg = load_config(args.config)
        warnings: list[str] = []
        base = args.base or cfg.get("base")
        data = generate(cfg, base, warnings)
    except InventoryConfigError as e:
        print(f"nines inventory: {e}", file=sys.stderr)
        return 2
    for w in warnings:
        print(f"nines inventory: warning: {w}", file=sys.stderr)
    text = render(data)
    n = len(data["items"])
    if args.check:
        try:
            with open(args.out, encoding="utf-8") as f:
                cur = f.read()
        except FileNotFoundError:
            cur = None
        if cur == text:
            print(f"{args.out} is up to date ({n} items)")
            return 0
        added, removed, changed = diff_ids(cur, data)
        print(f"{args.out} is out of date: run `nines inventory --config {args.config}"
              f"{' --out ' + args.out if args.out != 'inventory.json' else ''}`", file=sys.stderr)
        if cur is None:
            print(f"  the file does not exist ({n} items would be written)", file=sys.stderr)
        for label, ids in (("added", added), ("removed", removed)):
            if ids:
                print(f"  {label} ({len(ids)}):", file=sys.stderr)
                for i in ids[:50]:
                    print(f"    {i}", file=sys.stderr)
                if len(ids) > 50:
                    print(f"    ... and {len(ids) - 50} more", file=sys.stderr)
        if changed:
            print(f"  {changed} item(s) kept their id but moved or changed label", file=sys.stderr)
        return 1
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(text)
    per = data["stats"]["items_per_kind"]
    print(f"wrote {args.out}: {n} items {per}")
    return 0


def register(subparsers) -> argparse.ArgumentParser:
    """Add `nines inventory` to the CLI's subparsers."""
    p = subparsers.add_parser("inventory", help="extract an inventory of the app's UI surfaces from its sources",
                              description=__doc__.split("\n\n")[0])
    p.add_argument("--config", required=True, help="the YAML config (docs/inventory.md)")
    p.add_argument("--out", default="inventory.json", help="the inventory file (default inventory.json)")
    p.add_argument("--base", help="the directory the config's globs are relative to (default: the config's `base`, "
                                  "else the current directory)")
    p.add_argument("--check", action="store_true",
                   help="regenerate in memory and exit 1, listing added and removed ids, when --out differs")
    p.set_defaults(fn=cmd_inventory)
    return p
