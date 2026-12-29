"""Replay the edited Axiom selection for one pinned class through Tandoor.

Axiom 0.14 reports requested IDs even on class fallback. Compare native JUnit
events from repeated --only filters with a full class run on each source state.
Run from the disposable native checkout immediately after edited selection.
"""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET

if __package__:
    from . import tandoor_axiom_control as control
    from .tandoor_host_parity import require, unique_fields
else:
    import tandoor_axiom_control as control
    from tandoor_host_parity import require, unique_fields


CLASS, EXPECTED = control.EXPECTED.split("#")
MODULE = ":core-model"


def read(path):
    require(path.resolve(strict=True) == path and path.is_file() and path.stat().st_nlink == 1)
    return path.read_bytes()


def selected_methods(path, methods):
    selected = set()
    for case in control.read_ids(path):
        cls, _, method = case.partition("#")
        if cls == CLASS:
            require(method in methods)
            selected.add(method)
        else:
            require(CLASS not in case)
    require(EXPECTED in selected)
    return selected


def results(folder, methods):
    require(folder.resolve(strict=True) == folder)
    path, = folder.iterdir()
    require(path.name == f"TEST-{CLASS}.xml")
    suite = ET.fromstring(read(path))
    require(suite.tag == "testsuite" and suite.get("name") == CLASS)
    require(suite.get("tests") == str(len(methods)) and suite.get("disabled", "0") == "0")
    require(suite.get("errors") == suite.get("skipped") == "0")
    seen, failures = set(), {}
    for case in suite:
        if case.tag in ("properties", "system-out", "system-err"):
            require(len(case) == 0)
            continue
        require(case.tag == "testcase" and case.get("classname") == CLASS)
        require("status" not in case.attrib and "disabled" not in case.attrib)
        name = case.attrib["name"]
        require(name in methods and name not in seen)
        seen.add(name)
        if len(case):
            failure, = case
            require(failure.tag == "failure" and failure.get("type") == "java.lang.AssertionError")
            message = failure.attrib["message"]
            require(message.startswith("java.lang.AssertionError: ") and len(failure) == 0)
            require(f"at {CLASS}.{name}(ClipRangeTest.kt:" in failure.text)
            failures[name] = (message, failure.text)
    require(seen == methods and suite.get("failures") == str(len(failures)))
    return failures


def run(root, methods, *, full):
    folder = root / "build/classes/tandoor/debug/core-model@test/results"
    # A failed worker must never inherit a previous invocation's report.
    require(folder.resolve() == folder)
    if folder.exists():
        with TemporaryDirectory(dir=root.parent) as previous:
            folder.rename(Path(previous) / "results")
    args = ["tandoor", "test", MODULE, "--locked", "--again", "--once", "--variant", "debug", "--json"]
    for pattern in ([CLASS] if full else [f"{CLASS}.{name}" for name in sorted(methods)]):
        args.extend(["--only", pattern])
    process = subprocess.run(args, cwd=root, stdin=subprocess.DEVNULL, capture_output=True)
    report = json.loads(process.stdout, object_pairs_hook=unique_fields)
    require(report["broken"] == [] and "errors" not in report)
    module, = report["modules"]
    require(module["module"] == MODULE and module["same"] is False and root / module["xml"] == folder)
    failures = results(folder, methods)
    require(process.returncode == int(bool(failures)) and report["ok"] is (not failures))
    for entry in (module, report):
        for key, count in (("failed", len(failures)), ("passed", len(methods) - len(failures)), ("skipped", 0)):
            require(type(entry[key]) is int and entry[key] == count)
    require(isinstance(report["failures"], list) and len(report["failures"]) == len(failures))
    require({f["name"] for f in report["failures"]} == failures.keys())
    for f in report["failures"]:
        require(f["module"] == MODULE and f["class"] == CLASS)
        require((f["message"], f["trace"]) == failures[f["name"]])
    return {name: message for name, (message, _) in failures.items()}


def check(scratch):
    root = scratch / "native"
    require(scratch.name.startswith("host-inventory.") and root == Path.cwd())
    source = root / control.SOURCE
    pristine = subprocess.check_output(["git", "show", f"HEAD:{control.SOURCE}"], cwd=root, stderr=subprocess.DEVNULL)
    # Reuse the pinned digest checks and transformation without editing the checkout.
    with TemporaryDirectory(dir=scratch) as tmp:
        copy = Path(tmp)
        for path, data in ((control.SOURCE, pristine), (control.TEST, read(root / control.TEST))):
            (copy / path).parent.mkdir(parents=True)
            (copy / path).write_bytes(data)
        control.edit(copy)
        edited = read(copy / control.SOURCE)
        test = read(copy / control.TEST)
    require(read(source) == edited)
    try:
        require(os.environ["TANDOOR_OUT"] == str(root / "build/classes/tandoor"))
        methods = set(re.findall(r"@Test\s+fun (\w+)\(\)", test.decode()))
        require(len(methods) == test.count(b"@Test") > 1)
        selected = selected_methods(scratch / "edited.txt", methods)
        failures = run(root, methods, full=True)
        require(failures.keys() <= selected)
        require(failures[EXPECTED] == "java.lang.AssertionError: expected:<1498.0> but was:<1499.0>")
        require(read(source) == edited and read(root / control.TEST) == test)
        require(run(root, selected, full=False) == failures)
        # A conservative selection can include every method. Prove filtering
        # separately in that case, using the same full-class assertion.
        if selected == methods:
            require(read(source) == edited and read(root / control.TEST) == test)
            require(run(root, {EXPECTED}, full=False) == {EXPECTED: failures[EXPECTED]})
    finally:
        require(read(source) == edited)
        source.write_bytes(pristine)
    require(read(root / control.TEST) == test)
    require(not run(root, methods, full=True))
    require(read(source) == pristine and read(root / control.TEST) == test)
    require(not run(root, selected, full=False))
    require(read(source) == pristine and read(root / control.TEST) == test)
    if selected == methods:
        require(not run(root, {EXPECTED}, full=False))
        require(read(source) == pristine and read(root / control.TEST) == test)
    return len(selected), len(methods), len(failures)


def main(argv):
    try:
        directory, = argv
        selected, total, failed = check(Path(directory).resolve(strict=True))
    except (OSError, ValueError, RuntimeError, TypeError, LookupError, AttributeError,
            ET.ParseError, subprocess.SubprocessError):
        print("Native execution control failed", file=sys.stderr)
        return 1
    print(f"Replayed {selected} of {total} class methods. Matched {failed} edited failures and all clean passes.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
