"""Compare HomeSafe's apksim executions in clean checkouts at the same SHA.

Export immediately after a successful run into a fresh results directory.
Selected runs replay the runner's class filters against native results. They
only establish coverage of the executed subset. E2E process isolation differs
by design and Axiom recording adds an agent, so report these separately.

DEVICE_PART in the environment says that the results are of one part of the suites (apksim-device-tests.py
--part). Then exactly that part's suites must have reported. The compiled classes are always those of every suite.
"""
import argparse
from collections import Counter
from contextlib import redirect_stdout
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET

if __package__:
    from .tandoor_device_apks import suites
    from .tandoor_host_parity import read_json, require
else:
    from tandoor_device_apks import suites
    from tandoor_host_parity import read_json, require


REFERENCE = ("all", "record", "fallback", "select")
SPEC = importlib.util.spec_from_file_location("apksim_device_tests", Path(__file__).with_name("apksim-device-tests.py"))
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


def digest(name):
    return hashlib.sha256(name.encode()).hexdigest()


def inventory():
    root = Path.cwd().resolve()
    names = set(suites(root, (root / "tandoor.lock").read_text()))
    require(not names.intersection({"journeys", "e2e"}))
    return sorted((names - {"androidApp"}) | {"journeys", "e2e"})


def expected_suites(names):
    """The suites that must have run here: all of them, or the part in DEVICE_PART."""
    part = os.environ.get("DEVICE_PART")
    return [name for name in names if runner.in_part(name, part)]


def class_inventory(names, native):
    classes = runner.strict_compiled_classes(names, native)
    return {digest(cls): sorted(owners) for cls, owners in classes.items()}


def filters(names, results):
    # The runner expands requests to classes or whole suites when necessary.
    # Replay its decision while the compiled class directories still exist.
    baseline = Path(".axiom/device/suites.tsv")
    selected = results / "selected.txt"
    require(not selected.is_symlink() and not baseline.is_symlink())
    inputs = [(name, "", "", []) for name in names]
    try:
        with redirect_stdout(io.StringIO()):
            chosen, _ = runner.only_selected(inputs, selected, baseline)
    except SystemExit:
        raise ValueError("Invalid selection") from None
    scope = {}
    for name, _, _, args in chosen:
        tokens = []
        if args:
            require(args[:2] == ["-e", "class"] and args[2])
            # class_argument escapes backslashes and commas in parameter names.
            parts = re.findall(r"(?:\\.|[^,\\])+", args[2])
            require(",".join(parts) == args[2])
            tokens = [digest(re.sub(r"\\([,\\])", r"\1", part)) for part in parts]
        scope[name] = tokens
    require(scope.get("e2e") == [])
    return scope


def read_suite(path):
    require(path.is_file() and not path.is_symlink())
    suite = ET.parse(path).getroot()
    require(suite.tag == "testsuite" and suite.get("name") == "apksim")
    require(all(node.tag in ("properties", "testcase") for node in suite))
    require(all(suite.get(key, "0") == "0" for key in ("disabled", "errors")))
    require(suite.get("skipped") == "0")
    rows = []
    for case in suite.findall("testcase"):
        cls, method = case.get("classname"), case.get("name")
        require(cls and cls.strip() and not cls.startswith("(") and "#" not in cls and method and method.strip())
        require("status" not in case.attrib and "disabled" not in case.attrib)
        require(all(node.tag in ("failure", "properties", "system-out", "system-err") for node in case))
        require(len(case.findall("failure")) <= 1)
        # Match instrument.py's died(): an isolated retry cannot prove
        # that a crashed or timed-out invocation actually completed.
        messages = [text for node in case.findall("failure") for text in (node.get("message", ""), node.text or "")]
        # instrument.py emits the retry count and first failure together.
        # The message can be empty, but its property must still be present.
        attempts = case.findall("./properties/property[@name='apksim.retried']")
        shared = case.findall("./properties/property[@name='apksim.shared_failure']")
        require(len(attempts) == len(shared) <= 1)
        retries = 0
        if attempts:
            value = attempts[0].get("value", "")
            require(re.fullmatch("[1-9][0-9]*", value) and "value" in shared[0].attrib)
            retries = int(value)
            messages.append(shared[0].attrib["value"])
        require(not any(msg.startswith(("apksim ", "not run:", "timed out ")) for msg in messages))
        rows.append((cls, cls + "#" + method, case.find("failure") is not None, retries))
    require(rows and suite.get("tests") == str(len(rows)))
    require(suite.get("failures") == str(sum(row[2] for row in rows)))
    return rows


def collect(plan, sha, results):
    require(plan in (*REFERENCE, "native") and results.is_dir() and not results.is_symlink())
    names = inventory()
    classes = class_inventory(names, plan == "native")
    scope = filters(names, results) if plan == "select" else {name: [] for name in expected_suites(names)}
    summary = results / "results.json"
    require(not summary.is_symlink())
    outcomes = {}
    reports = {}
    expected = set()
    for name in scope:
        first = results / f"{name}.xml"
        expected.add(first)
        rows = read_suite(first)
        failures = [key for _, key, failed, _ in rows if failed]
        reruns = {}
        if failures:
            require(len(failures) <= runner.MAX_RERUNS and len(set(failures)) == len(failures))
            retry = results / f"{name}-rerun.xml"
            expected.add(retry)
            repeated = read_suite(retry)
            require(Counter(row[1] for row in repeated) == Counter(failures))
            for _, key, failed, attempts in repeated:
                require(not failed)
                reruns[key] = attempts
        cases = []
        for cls, key, failed, attempts in rows:
            # results.json loses duplicates. Retain all occurrences from XML,
            # rejecting collisions where the summary could hide a failure.
            require(classes.get(digest(cls)) == [name])
            outcome = "flaky" if failed else "passed"
            require(outcomes.setdefault(key, outcome) == outcome)
            cases.append([digest(cls), digest(key), attempts, reruns[key] if failed else None])
        reports[name] = sorted(cases)
    require(set(results.glob("*.xml")) == expected and read_json(summary) == outcomes)
    return dict(version=3, sha=sha, plan=plan, inventory=names, classes=classes, filters=scope, reports=reports)


def validate(data, sha, plans):
    require(set(data) == {"version", "sha", "plan", "inventory", "classes", "filters", "reports"})
    require(type(data["version"]) is int and data["version"] == 3 and data["sha"] == sha and data["plan"] in plans)
    names, scope, reports = data["inventory"], data["filters"], data["reports"]
    require(names == sorted(set(names)) and {"core-model", "core-data", "shared", "app", "e2e", "journeys"} <= set(names))
    classes = data["classes"]
    require(isinstance(classes, dict))
    for owners in classes.values():
        require(isinstance(owners, list) and owners and owners == sorted(set(owners)))
    require({suite for owners in classes.values() for suite in owners} == set(names))
    require(all(re.fullmatch("[0-9a-f]{64}", cls) for cls in classes))
    require(isinstance(scope, dict) and isinstance(reports, dict) and reports.keys() == scope.keys() <= set(names))
    if data["plan"] == "select":
        require(scope.get("e2e") == [])
    else:
        require(scope == {name: [] for name in expected_suites(names)})
    for name, rows in reports.items():
        require(isinstance(rows, list) and rows)
        tokens = scope[name]
        require(isinstance(tokens, list) and len(tokens) == len(set(tokens)))
        seen = set()
        for row in rows:
            require(isinstance(row, list) and len(row) == 4)
            cls, key, first, retry = row
            require(all(re.fullmatch("[0-9a-f]{64}", value) for value in (cls, key)))
            require(type(first) is int and first >= 0 and (retry is None or type(retry) is int and retry >= 0))
            require(classes.get(cls) == [name])
            require(not tokens or cls in tokens or key in tokens)
            seen.update((cls, key))
        require(set(tokens) <= seen)


def compare(native, reference, sha):
    validate(native, sha, ("native",))
    validate(reference, sha, REFERENCE)
    require(native["inventory"] == reference["inventory"])
    counts = Counter()
    # Even on a selected PR, every class executed by the full native run
    # must resolve to the same Gradle suite. Other files can be generated
    # helpers, so count their differences without claiming test coverage.
    observed = {row[0] for report in (native, reference) for rows in report["reports"].values() for row in rows}
    actual_classes, expected_classes = native["classes"], reference["classes"]
    changed = {cls for cls in actual_classes.keys() | expected_classes.keys()
               if actual_classes.get(cls) != expected_classes.get(cls)}
    counts["matched_classes"] = len(observed - changed)
    counts["class_diff"] = len(changed & observed)
    counts["unobserved_class_diff"] = len(changed - observed)
    for name, rows in reference["reports"].items():
        wanted = set(reference["filters"][name])
        actual = [row for row in native["reports"][name] if not wanted or row[0] in wanted or row[1] in wanted]
        expected_ids = Counter(tuple(row[:2]) for row in rows)
        actual_ids = Counter(tuple(row[:2]) for row in actual)
        counts["missing"] += sum((expected_ids - actual_ids).values())
        counts["extra"] += sum((actual_ids - expected_ids).values())
        counts["isolation_diff" if name == "e2e" else "observed"] += sum((expected_ids & actual_ids).values())
        for label, cases in (("native", actual), ("reference", rows)):
            counts[label + "_retried"] += sum(first > 0 or retry is not None for _, _, first, retry in cases)
        if expected_ids == actual_ids:
            counts["retry_diff"] += sum((Counter(map(tuple, actual)) - Counter(map(tuple, rows))).values())
    counts["outside_scope"] = sum(map(len, native["reports"].values())) - counts["observed"] - counts["isolation_diff"] - counts["extra"]
    return counts


def check_selection(report, results):
    """Consume a controlled selection from the full run without launching any tests."""
    # collect and validate already checked this summary against every XML case
    # and its compiled suite. Use ordinary methods so a class filter cannot
    # silently stand in for a method selection.
    records = {}
    passing = []
    for key, outcome in sorted(read_json(results / "results.json").items()):
        cls, _, method = key.partition("#")
        name, = report["classes"][digest(cls)]
        records[key] = name
        if name != "e2e" and outcome == "passed" and method.isidentifier():
            passing.append(key)
    # The suites of the other part didn't run here. Their compiled test classes stand in for their tests.
    for cls, owners in runner.strict_compiled_classes(report["inventory"], native=True).items():
        if len(owners) == 1:
            (name, path), = owners.items()
            if name not in report["reports"] and b"Lorg/junit/Test;" in path.read_bytes():
                records[cls + "#ranElsewhere"] = name
    sizes = Counter(key.partition("#")[0] for key in records)
    selected = next((key for key in passing if sizes[key.partition("#")[0]] > 1), None)
    require(selected is not None)
    always = next((key for key in passing if records[key] != records[selected]), None)
    require(always is not None)

    with TemporaryDirectory() as tmp:
        baseline, requested = Path(tmp, "suites.tsv"), Path(tmp, "selected.txt")
        baseline.write_text("".join(f"{key}\t{name}\t{'always' if key == always else 'witness'}\n"
                                    for key, name in records.items()), encoding="utf-8")
        requested.write_text(selected + "\n", encoding="utf-8")
        inputs = [(name, "", "", []) for name in report["inventory"]]
        with redirect_stdout(io.StringIO()):
            chosen, skipped = runner.only_selected(inputs, requested, baseline, native=True)

    # A singleton unwitnessed class can legitimately use a class filter.
    cls = always.partition("#")[0]
    expected = {records[selected]: ["-e", "class", selected],
                records[always]: ["-e", "class", always if sizes[cls] > 1 else cls], "e2e": []}
    require(len(chosen) == len(expected) and {name: args for name, _, _, args in chosen} == expected)
    require(skipped == sum(name != "e2e" for name in records.values()) - 2)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True, dest="command")
    export = commands.add_parser("export")
    export.add_argument("--plan", choices=(*REFERENCE, "native"), required=True)
    export.add_argument("--out", type=Path, required=True)
    probe = commands.add_parser("check-selection")
    for command in (export, probe):
        command.add_argument("--results", type=Path, default=Path("apksim-results"))
    probe.set_defaults(plan="native")
    check = commands.add_parser("compare")
    check.add_argument("--plan", choices=REFERENCE)
    check.add_argument("--native", type=Path, required=True)
    check.add_argument("--reference", type=Path, required=True)
    for command in (export, check, probe):
        command.add_argument("--sha", required=True)
    args = parser.parse_args(argv)
    try:
        require(re.fullmatch("[0-9a-f]{40}", args.sha))
        if args.command in ("export", "check-selection"):
            head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, stderr=subprocess.DEVNULL)
            require(head.strip() == args.sha)
            report = collect(args.plan, args.sha, args.results)
            validate(report, args.sha, (args.plan,))
            if args.command == "check-selection":
                check_selection(report, args.results)
                print("Verified native method selection, unwitnessed test and full E2E scope")
                return 0
            with args.out.open("x") as output:
                json.dump(report, output, sort_keys=True)
            print(f"Exported {len(report['reports'])} device suites ({args.plan})")
        else:
            reference = read_json(args.reference)
            require(args.plan is None or reference["plan"] == args.plan)
            counts = compare(read_json(args.native), reference, args.sha)
            print(f"Device coverage ({reference['plan']}, native E2E isolated):", json.dumps(counts, sort_keys=True))
            return int(bool(counts["missing"] or counts["extra"] or counts["retry_diff"] or counts["class_diff"]))
    except (OSError, subprocess.SubprocessError, ET.ParseError, ValueError, TypeError, AttributeError, KeyError, IndexError):
        print("Device comparison blocked by invalid, stale or incomplete evidence", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
