"""Replay complete HomeSafe Axiom selections against native JUnit evidence.

Run unchanged before the edit, edited before the single-class control restores
the checkout, then clean with exactly the same selection as edited. Only counts
leave the disposable workspace.
"""
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET

if __package__:
    from . import tandoor_axiom_control as control, tandoor_axiom_execution as execution
    from . import tandoor_axiom_inventory as capture
    from .tandoor_host_parity import require, unique_fields
else:
    import tandoor_axiom_control as control, tandoor_axiom_execution as execution
    import tandoor_axiom_inventory as capture
    from tandoor_host_parity import require, unique_fields


def inventory(scratch):
    root = scratch / "native"
    # Capture XML survives normal test runs. Recheck module roots, the locked
    # task list and the ordinary run's case hashes before consuming any names.
    manifest = scratch / "capture/classpaths.tsv"
    capture.check(root, os.environ["sha"], manifest, scratch / "host.json", scratch / "reference.json", True)
    for row in control.lines(manifest):
        fields = capture.decode(row.split("\t")[-1]).splitlines()
        require("testFramework=junit4" in fields)
    cases = set()
    for module in capture.locked_tasks(root):
        folder = capture.host_output(root, True) / (module[1:] + "@test/capture-results")
        for path in folder.iterdir():
            suite = ET.fromstring(execution.read(path))
            cls = suite.attrib["name"]
            require(path.name == f"TEST-{cls}.xml")
            for case in suite.findall("testcase"):
                key = (module, cls, case.attrib["name"])
                require(case.attrib["classname"] == cls and key not in cases)
                cases.add(key)
    return cases


def plan(cases, ids):
    # HomeSafe host tests use JUnit 4. Platform display names alone would
    # not establish a mapping from a unique engine ID to an invocation.
    by_id = {}
    classes = defaultdict(lambda: defaultdict(set))
    for module, cls, name in cases:
        require(re.fullmatch(r":[\w-]+", module) and re.fullmatch(r"[\w$]+(?:\.[\w$]+)*", cls))
        key = f"{cls}#{name}"
        require(key not in by_id)
        by_id[key] = module, cls, name
        classes[module][cls].add(name)
    require(ids <= by_id.keys())
    selected = defaultdict(lambda: defaultdict(set))
    for key in ids:
        module, cls, name = by_id[key]
        selected[module][cls].add(name)

    runs = {}
    for module, wanted in sorted(selected.items()):
        patterns, expected = [], set()
        for cls, names in sorted(wanted.items()):
            all_names = classes[module][cls]
            # Avoid Tandoor glob and parameter-base expansion. A complete
            # class is also cheaper to express with a single argument.
            if names == all_names or any(not re.fullmatch(r"[\w$]+", n) for n in all_names):
                patterns.append(cls)
                names = all_names
            else:
                patterns.extend(f"{cls}.{name}" for name in sorted(names))
            expected.update((cls, name) for name in names)
        # Keep argv bounded even when thousands of methods are selected.
        total = sum(map(len, classes[module].values()))
        if len(expected) == total or sum(16 + len(p.encode()) for p in patterns) > 32768:
            patterns = []
            expected = {(cls, n) for cls, names in classes[module].items() for n in names}
        runs[module] = patterns, expected
    return runs


def results(folder, expected):
    require(folder.resolve(strict=True) == folder)
    remaining = set(expected)
    failures = {}
    for path in folder.iterdir():
        suite = ET.fromstring(execution.read(path))
        cls = suite.attrib["name"]
        require(suite.tag == "testsuite" and path.name == f"TEST-{cls}.xml")
        require(suite.get("errors") == suite.get("skipped") == "0" and suite.get("disabled", "0") == "0")
        count = failed = 0
        for case in suite:
            if case.tag in ("properties", "system-out", "system-err"):
                require(len(case) == 0)
                continue
            require(case.tag == "testcase" and case.get("classname") == cls)
            require("status" not in case.attrib and "disabled" not in case.attrib)
            name = case.attrib["name"]
            key = cls, name
            require(key in remaining)
            remaining.remove(key)
            count += 1
            if len(case):
                failure, = case
                require(cls == execution.CLASS and failure.tag == "failure" and len(failure) == 0)
                require(failure.get("type") == "java.lang.AssertionError")
                require(f"at {cls}.{name}(ClipRangeTest.kt:" in failure.text)
                failures[key] = failure.attrib["message"], failure.text
                failed += 1
        require(count and suite.get("tests") == str(count) and suite.get("failures") == str(failed))
    require(expected and not remaining)
    return failures


def run(root, module, patterns, expected):
    folder = capture.host_output(root, True) / (module[1:] + "@test/results")
    require(folder.resolve() == folder and not folder.is_symlink())
    if folder.exists():
        with TemporaryDirectory(dir=root.parent) as previous:
            folder.rename(Path(previous) / "results")
    args = ["tandoor", "test", module, "--locked", "--again", "--once", "--variant", "debug", "--json"]
    for pattern in patterns:
        args.extend(["--only", pattern])
    process = subprocess.run(args, cwd=root, stdin=subprocess.DEVNULL, capture_output=True)
    report = json.loads(process.stdout, object_pairs_hook=unique_fields)
    require(report["broken"] == [] and "errors" not in report)
    entry, = report["modules"]
    require(entry["module"] == module and entry["same"] is False and root / entry["xml"] == folder)
    failures = results(folder, expected)
    require(report["ok"] is (not failures) and process.returncode == int(bool(failures)))
    for summary in (entry, report):
        for key, count in (("passed", len(expected) - len(failures)), ("failed", len(failures)), ("skipped", 0)):
            require(type(summary[key]) is int and summary[key] == count)
    require(isinstance(report["failures"], list) and len(report["failures"]) == len(failures))
    seen = set()
    for failure in report["failures"]:
        key = failure["class"], failure["name"]
        require(failure["module"] == module and key not in seen)
        require(failures[key] == (failure["message"], failure["trace"]))
        seen.add(key)
    return {key: message for key, (message, _) in failures.items()}


def verify_source(root, edited):
    pristine = subprocess.check_output(["git", "show", f"HEAD:{control.SOURCE}"], cwd=root, stderr=subprocess.DEVNULL)
    with TemporaryDirectory(dir=root.parent) as tmp:
        copy = Path(tmp)
        for path, data in ((control.SOURCE, pristine), (control.TEST, execution.read(root / control.TEST))):
            (copy / path).parent.mkdir(parents=True)
            (copy / path).write_bytes(data)
        control.edit(copy)
        require(execution.read(root / control.SOURCE) == ((copy / control.SOURCE).read_bytes() if edited else pristine))
    subprocess.run(["git", "diff", "--quiet", "HEAD", "--", ".", f":(exclude){control.SOURCE}"],
                   cwd=root, check=True, stderr=subprocess.DEVNULL)


def digest(cases, ids):
    data = json.dumps([sorted(cases), sorted(ids)]).encode()
    return hashlib.sha256(data).digest()


def check(scratch, phase):
    root = scratch / "native"
    require(scratch.name.startswith("host-inventory.") and root == Path.cwd())
    require(os.environ["TANDOOR_OUT"] == str(root / "build/classes/tandoor"))
    require(phase in ("unchanged", "edited", "clean"))
    edited = phase == "edited"
    verify_source(root, edited)
    cases = inventory(scratch)
    unchanged = control.read_ids(scratch / "unchanged.txt")
    control.reason_summary(scratch / "unchanged.reasons.tsv", len(unchanged))
    require(all(control.CONTROL_CLASS not in key for key in unchanged))
    ids = unchanged
    if phase != "unchanged":
        require(execution.read(scratch / "unchanged.receipt") == digest(cases, unchanged))
        ids = control.read_ids(scratch / "edited.txt")
        control.reason_summary(scratch / "edited.reasons.tsv", len(ids))
        require(unchanged < ids and control.EXPECTED in ids)
    if phase == "clean":
        require(execution.read(scratch / "edited.receipt") == digest(cases, ids))
    runs = plan(cases, ids)
    expected_failures = {}
    if edited:
        methods = {name for module, cls, name in cases if (module, cls) == (execution.MODULE, execution.CLASS)}
        red = execution.run(root, methods, full=True)
        require(red[execution.EXPECTED] == "java.lang.AssertionError: expected:<1498.0> but was:<1499.0>")
        require(all(f"{execution.CLASS}#{name}" in ids for name in red))
        expected_failures = {(execution.CLASS, name): message for name, message in red.items()}
    executed = 0
    for module, (patterns, expected) in runs.items():
        failures = run(root, module, patterns, expected)
        require(failures == (expected_failures if module == execution.MODULE else {}))
        executed += len(expected)
    require(not edited or execution.MODULE in runs)
    verify_source(root, edited)
    with (scratch / f"{phase}.receipt").open("xb") as output:
        output.write(digest(cases, ids))
    return len(ids), executed, len(expected_failures)


def main(argv):
    try:
        phase, directory = argv
        selected, executed, failed = check(Path(directory).resolve(strict=True), phase)
    except (OSError, ValueError, RuntimeError, TypeError, LookupError, AttributeError,
            ET.ParseError, subprocess.SubprocessError):
        print("Native suite replay failed", file=sys.stderr)
        return 1
    print(f"{phase} selected={selected} executed={executed} extras={executed - selected} failed={failed}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
