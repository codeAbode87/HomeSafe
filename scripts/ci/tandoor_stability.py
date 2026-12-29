"""Compare fresh Android Skydoves 0.15.0 reports with HomeSafe's baselines.

Before compiling, create a new reports directory and a marker file in it.
Set each plugin's stabilityOutputDir to REPORTS/<module path>. After a successful
main compilation, pass --reports REPORTS --started MARKER and both pinned jars.
No Gradle project, task, or daemon is loaded.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
MODULES = (
    "app", "kit", "shared", "features/atlas", "features/car3d", "features/charging",
    "features/finance", "features/fitness", "features/home", "features/packages", "features/weather",
)
# com.github.skydoves:compose-stability-gradle:0.15.0 and org.jetbrains.kotlin:kotlin-stdlib:2.5.0
COMPARATOR = "93b9df0e8500eb929d725869fff9be993e34e4eed8bd8a2fee64dce6408b029c"
STDLIB = "6163cdd7e635d01bf9f0329f9b4e7f67bb46454497c235e82d129fee470183a7"
STATES = {"STABLE", "RUNTIME", "UNKNOWN", "UNSTABLE"}


def field(value):
    if not isinstance(value, str) or not value.strip() or not value.isprintable():
        raise ValueError("invalid name or stability field")
    return value


def entry(name, skippable, restartable, parameters):
    # Only these fields participate in compareStability with no forced stable types.
    if type(skippable) is not bool or type(restartable) is not bool:
        raise ValueError("invalid composable flags")
    row = [field(name), str(skippable).lower(), str(restartable).lower()]
    for key, state in parameters:
        if field(state) not in STATES:
            raise ValueError("invalid parameter stability")
        if field(key) != "<this>":
            row.extend((key, state))
    return "\t".join(row)


def baseline(text):
    rows = []
    lines = [line for line in text.splitlines() if line and not line.startswith("//")]
    i = 0
    while i < len(lines):
        if lines[i] != "@Composable" or i + 4 >= len(lines) or lines[i + 4] != "  params:":
            raise ValueError("invalid baseline block")
        name = re.fullmatch(r"(?:public|private|internal) fun ([^ (]+)\(.*\): .+", lines[i + 1])
        skip = re.fullmatch(r"  skippable: (true|false)", lines[i + 2])
        restart = re.fullmatch(r"  restartable: (true|false)", lines[i + 3])
        if not name or not skip or not restart:
            raise ValueError("invalid baseline signature or flags")
        i += 5
        params = []
        while i < len(lines) and lines[i].startswith("    - "):
            param = re.fullmatch(r"    - ([^:]+): ([A-Z]+)(?: \(.*\))?", lines[i])
            if not param:
                raise ValueError("invalid baseline parameter")
            params.append(param.groups())
            i += 1
        rows.append(entry(name[1], skip[1] == "true", restart[1] == "true", params))
    if not rows:
        raise ValueError("empty baseline")
    return rows


def unique_keys(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON key")
    return obj


def report(text):
    composables = json.loads(text, object_pairs_hook=unique_keys)["composables"]
    if not isinstance(composables, list):
        raise ValueError("invalid composables")
    rows = []
    for item in composables:
        # 0.15.0 requires every field except the parameter's optional reason.
        for key in ("simpleName", "visibility", "returnType"):
            field(item[key])
        if not isinstance(item["parameters"], list):
            raise ValueError("invalid parameters")
        params = []
        for param in item["parameters"]:
            field(param["type"])
            if param.get("reason") is not None and not isinstance(param["reason"], str):
                raise ValueError("invalid parameter reason")
            params.append((param["name"], param["stability"]))
        row = entry(item["qualifiedName"], item["skippable"], item["restartable"], params)
        if "<anonymous>" not in item["qualifiedName"]:
            rows.append(row)
    if not rows:
        raise ValueError("empty compiler report")
    return rows


def _raise(error):
    raise error


def _inventory(root, *, source):
    """Walk the source checkout or the dedicated report tree, never through links."""
    if root.is_symlink() or not root.is_dir():
        raise ValueError(f"missing or redirected directory {root}")
    for directory, dirs, files in os.walk(root, onerror=_raise):
        parent = Path(directory)
        if source:
            dirs[:] = [d for d in dirs if d not in {".git", ".gradle", ".tandoor", "build"}]
        for name in dirs:
            if (parent / name).is_symlink():
                raise ValueError(f"redirected directory {parent / name}")
        for name in files:
            if source:
                if name not in ("build.gradle.kts", "build.gradle") and not name.endswith(".stability"):
                    continue
            elif name != "stability-info.json":
                continue
            path = parent / name
            if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
                raise ValueError(f"redirected input {path}")
            yield path.relative_to(root)


def _exact(label, actual, expected):
    missing = expected - actual
    if missing:
        raise FileNotFoundError(f"missing {label}: {sorted(missing)}")
    if actual - expected:
        raise ValueError(f"unexpected {label}: {sorted(actual - expected)}")


def check_sources(root):
    """HomeSafe applies the analyzer by catalog alias in each participating module."""
    baselines, enabled = set(), set()
    for path in _inventory(root, source=True):
        if path.suffix == ".stability":
            baselines.add(path)
            continue
        script = (root / path).read_text(encoding="utf-8")
        script = re.sub(r"/\*.*?\*/|//[^\n]*", "", script, flags=re.S)
        for match in re.finditer(
            r'alias\s*\(\s*libs\.plugins\.composeStabilityAnalyzer\s*\)'
            r"""|\bid\s*(?:\(\s*)?["']com\.github\.skydoves\.compose\.stability\.analyzer["'](?:\s*\))?""", script
        ):
            if re.match(r"\s*apply\s*(?:false\b|\(\s*false\s*\))", script[match.end():]):
                continue
            enabled.add(path.parent.as_posix())
    _exact("analyzer module", enabled, set(MODULES))
    _exact("baseline", baselines, {Path(m) / "stability" / (Path(m).name + ".stability") for m in MODULES})


def inputs(root, reports, started):
    check_sources(root)
    _exact("report", set(_inventory(reports, source=False)),
           {Path(module) / "stability-info.json" for module in MODULES})
    if started.is_symlink() or not started.is_file() or started.stat().st_nlink != 1:
        raise ValueError("missing build marker")
    threshold = started.stat().st_mtime_ns
    for module in MODULES:
        reference = root / module / "stability" / (Path(module).name + ".stability")
        current = reports / module / "stability-info.json"
        if current.resolve() != reports.resolve() / module / current.name or current.stat().st_mtime_ns <= threshold:
            raise ValueError(f"{current} is redirected or stale")
        for path, parse, side in ((reference, baseline, "baseline"), (current, report, "current")):
            try:
                rows = parse(path.read_text(encoding="utf-8"))
            except (ValueError, TypeError, KeyError) as exc:
                raise ValueError(f"{path} is invalid ({exc})") from exc
            for row in rows:
                yield f"{module}\t{side}\t{row}\n"


def compare(rows, comparator, stdlib):
    for path, digest in ((comparator, COMPARATOR), (stdlib, STDLIB)):
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"unexpected checksum for {path}")
    rows = list(rows)
    sides = {tuple(row.split("\t", 2)[:2]) for row in rows}
    expected = {(module, side) for module in MODULES for side in ("baseline", "current")}
    if not expected or sides != expected:
        raise ValueError("incomplete or unexpected stability comparison inputs")
    helper = Path(__file__).with_suffix("") / "Compare.java"
    return subprocess.run(
        ["java", "-Xmx192m", "-cp", os.pathsep.join(map(str, (comparator, stdlib))), str(helper)],
        input="".join(rows), text=True, encoding="utf-8", check=False,
    ).returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("reports", "started", "comparator", "stdlib"):
        parser.add_argument("--" + arg, required=True, type=Path)
    args = parser.parse_args()
    try:
        return compare(inputs(ROOT, args.reports, args.started), args.comparator, args.stdlib)
    except (ValueError, OSError) as exc:
        print(f"Compose stability check failed ({exc})", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
