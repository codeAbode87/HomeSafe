"""Require fresh evidence from every suite of an unfiltered native apksim run.

With DEVICE_PART it is every suite of that part. ci-green requires both parts, and each suite is in one of them.
"""
from itertools import permutations
import json
import os
from pathlib import Path
import re
import sys
import time

if __package__:
    from . import tandoor_device_methods as methods, tandoor_device_route as route
    from . import tandoor_device_parity as parity
    from .tandoor_device_sources import PARAMETER_ARITY
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        import tandoor_device_methods as methods
        import tandoor_device_route as route
        import tandoor_device_parity as parity
        from tandoor_device_sources import PARAMETER_ARITY
    finally:
        sys.path.pop(0)

require = parity.require


def summary(path, reports):
    # The runner counts unique IDs, while parity.collect preserves XML
    # multiplicities. Only an unfiltered, sharded run has this table and
    # no selection footer. Keep the runner's successful isolated reruns.
    lines = path.read_text().splitlines()
    require(lines[:4] == [
        "### Device tests on apksim", "",
        "| Suite | Tests | Passed | Failed | Flaky (passed on a rerun) | Skipped | Wall time |",
        "|---|---|---|---|---|---|---|",
    ])
    expected = []
    total = flaky = 0
    for name, cases in reports.items():
        n = len({row[1] for row in cases})
        retries = sum(row[3] is not None for row in cases)
        expected.append(f"| {name} | {n} | {n - retries} | 0 | {retries} | 0")
        total += n
        flaky += retries
    end = 5 + len(reports)
    rows = []
    for line in lines[4:end]:
        row, elapsed = line.rsplit(" | ", 1)
        require(re.fullmatch(r"[0-9]+ s \|", elapsed))
        rows.append(row)
    require(sorted(rows[:-1]) == sorted(expected))
    require(rows[-1] == f"| **all** | {total} | | 0 | {flaky} |")
    if flaky:
        require(lines[end:end + 3] == ["", "**Flaky: failed, then passed in a process of its own**", ""])
        require(len(lines[end + 3:]) == flaky and all(line.startswith("- `") for line in lines[end + 3:]))
    else:
        require(len(lines) == end)
    return total, flaky


def verify_edits(compiled, suites, reports):
    # Keep the normal class-level proof for untouched tests. For edited tests,
    # source declarations, actual JVM annotations and XML must agree exactly.
    seen = set()
    apps = None
    for suite, cls, names in route.changed_tests():
        require(cls not in seen and suite in suites and names and len(names) == len(set(names)))
        seen.add(cls)
        require(cls in compiled and set(compiled[cls]) == {suite})
        require(methods.declared(compiled[cls][suite], cls) == set(names))
        cases = names
        if cls in PARAMETER_ARITY:
            arity = PARAMETER_ARITY[cls]
            require(suite == "journeys" and arity in (1, 2))
            if apps is None:
                apps = route.inner_apps()
            require(len(apps) == len(set(apps)) and len(apps) >= arity)
            # JUnit appends [APP] or [FROM to TO] to each declared method.
            # Opposite directions are separate cases. Self-switches never run.
            cases = (f"{method}[{' to '.join(case)}]" for method in names for case in permutations(apps, arity))
        if suite not in reports:
            continue  # The other part of the suites ran it, and matches its cases there.
        owner = parity.digest(cls)
        observed = [row[1] for row in reports[suite] if row[0] == owner]
        require(sorted(observed) == sorted(parity.digest(cls + "#" + name) for name in cases))


def verify(started, sha):
    folder = Path.cwd() / "apksim-results"
    require(re.fullmatch("[0-9a-f]{40}", sha))
    require(0 < started <= time.time_ns())
    require(folder.resolve(strict=True) == folder and folder.is_dir() and folder.stat().st_mtime_ns >= started)
    files = set()
    for path in folder.iterdir():
        require(path.is_file() and not path.is_symlink())
        info = path.stat()
        require(info.st_nlink == 1 and info.st_mtime_ns >= started)
        files.add(path.name)

    data = parity.collect("native", sha, folder)
    parity.validate(data, sha, ("native",))
    reports = data["reports"]
    expected = {"results.json", "summary.md"}
    for name, cases in reports.items():
        expected.add(name + ".xml")
        if any(row[3] is not None for row in cases):
            expected.add(name + "-rerun.xml")
    logs = {name[:-4] + ".log" for name in expected if name.endswith(".xml")}
    require(expected <= files <= expected | logs)

    # As in the device runner, only a class declaring a JUnit test has to
    # appear in the execution evidence. Helper classes can be unexecuted.
    compiled = parity.runner.strict_compiled_classes(data["inventory"], native=True)
    if os.environ.get("REQUIRE_DEVICE_FULL") == "true":
        verify_edits(compiled, data["inventory"], reports)
    observed = {name: {row[0] for row in cases} for name, cases in reports.items()}
    e2e_classes = set()
    for cls, owners in compiled.items():
        for suite, path in owners.items():
            if suite in reports and b"Lorg/junit/Test;" in path.read_bytes():
                require(parity.digest(cls) in observed[suite])
                if suite == "e2e":
                    e2e_classes.add(parity.digest(cls))
    if "e2e" in reports:
        require(e2e_classes and e2e_classes == observed["e2e"])
    total, flaky = summary(folder / "summary.md", reports)
    return dict(suites=len(reports), tests=total, flaky=flaky, e2e=len(reports.get("e2e", [])))


def main():
    try:
        counts = verify(int(os.environ["TANDOOR_DEVICE_STARTED_NS"]), os.environ["GITHUB_SHA"])
    except Exception:
        print("Missing or invalid full native device evidence", file=sys.stderr)
        return 1
    print(json.dumps(counts, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
