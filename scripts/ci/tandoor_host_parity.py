"""Compare successful full HomeSafe host runs, keeping names and logs local.

Axiomatic v0.14.0 JunitXml.completed writes one case per requested ID, even
after a whole-class fallback. Its selected runs cannot prove invocation parity.
Use the Gradle full fallback or capture XML, never selected.txt or PR XML.
Export only after a successful run in a clean checkout. Cached Gradle XML
can have old timestamps, so freshness relies on the clean workspace.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

if __package__:
    from .tandoor_hosts import verify
else:
    from tandoor_hosts import verify


def require(condition):
    if not condition:
        raise ValueError("Invalid or incomplete host evidence")


def unique_fields(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


def read_json(path):
    return json.loads(path.read_text(), object_pairs_hook=unique_fields)


def cases(folder, module):
    require(folder.resolve(strict=True) == folder and folder.is_dir())
    seen = set()
    count = 0
    for path in folder.glob("*.xml"):
        require(path.match("TEST-*.xml") and not path.is_symlink() and path.is_file())
        suite = ET.parse(path).getroot()
        name = suite.get("name")
        require(suite.tag == "testsuite" and name and name.strip() and name not in seen)
        seen.add(name)
        tests = suite.findall("testcase")
        require(tests and suite.get("tests") == str(len(tests)))
        for key in ("errors", "failures", "skipped"):
            require(suite.get(key) == "0")
        require(suite.get("disabled", "0") == "0")
        require(all(child.tag in ("properties", "testcase", "system-out", "system-err") for child in suite))
        for test in tests:
            cls, method = test.get("classname"), test.get("name")
            require(cls and cls.strip() and method and method.strip())
            require("status" not in test.attrib and "disabled" not in test.attrib)
            require(all(child.tag in ("system-out", "system-err") for child in test))
            # Retain repeated display names, parameter suffixes and module boundaries.
            identity = json.dumps([module, cls, method], separators=(",", ":")).encode()
            yield hashlib.sha256(identity).hexdigest()
            count += 1
    require(count)


def collect(root, plan, sha, host=None, *, native_capture=False):
    root = root.resolve()
    require(plan in ("native", "full", "capture") and (plan == "native") == (host is not None))
    require(not native_capture or plan == "native")
    locked = re.findall(r"^\[compile (:[^ ]+)@test(?: (?:\w+ )*debug(?: \w+)*)?\]$", (root / "tandoor.lock").read_text(), re.M)
    modules = set(locked)
    require(len(modules) == len(locked) and ":fake-frigate" in modules and len(modules) > 1)
    folders = {}
    if host is not None:
        require(not host.is_symlink())
        report = read_json(host)
        total = verify(root, report, capture=native_capture)
        folders = {entry["module"]: root / entry["xml"] for entry in report["modules"]}
    else:
        folders[":fake-frigate"] = root / "fake-frigate/build/test-results/test"
        for folder in root.glob("**/build/test-results/testAndroidHostTest"):
            module = folder.parents[2]
            require(module.parent in (root, root / "features"))
            key = ":" + module.name
            # :app declares withHostTest but currently has no host sources.
            if key not in modules and not any(folder.glob("*.xml")):
                continue
            require(key not in folders)
            folders[key] = folder
    require(folders.keys() == modules)
    ids = Counter(case for module, folder in folders.items() for case in cases(folder, module))
    count = sum(ids.values())
    if host is not None:
        require(count == total)
    return {"version": 1, "sha": sha, "plan": plan, "passed": count, "cases": dict(ids)}


def compare(native, reference, sha):
    for report, plans in ((native, ("native",)), (reference, ("capture", "full"))):
        require(set(report) == {"version", "sha", "plan", "passed", "cases"})
        require(type(report["version"]) is int and report["version"] == 1)
        require(report["sha"] == sha and report["plan"] in plans)
        ids = report["cases"]
        require(isinstance(ids, dict) and ids)
        for digest, count in ids.items():
            require(re.fullmatch("[0-9a-f]{64}", digest) and type(count) is int and count > 0)
        require(type(report["passed"]) is int and report["passed"] == sum(ids.values()))
    actual, expected = Counter(native["cases"]), Counter(reference["cases"])
    return sum((expected - actual).values()), sum((actual - expected).values())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True, dest="command")
    export = commands.add_parser("export")
    export.add_argument("--plan", required=True, choices=("native", "full", "capture"))
    export.add_argument("--host", type=Path)
    export.add_argument("--out", required=True, type=Path)
    check = commands.add_parser("compare")
    check.add_argument("--plan", choices=("full", "capture"))
    check.add_argument("--native", required=True, type=Path)
    check.add_argument("--reference", required=True, type=Path)
    for command in (export, check):
        command.add_argument("--sha", required=True)
    args = parser.parse_args(argv)
    try:
        require(re.fullmatch("[0-9a-f]{40}", args.sha))
        if args.command == "export":
            head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, stderr=subprocess.DEVNULL)
            require(head.strip() == args.sha)
            report = collect(Path.cwd(), args.plan, args.sha, args.host)
            with args.out.open("x") as output:
                json.dump(report, output, sort_keys=True)
            print(f"Exported {report['passed']} passing host cases ({args.plan})")
        else:
            native = read_json(args.native)
            reference = read_json(args.reference)
            require(args.plan is None or reference["plan"] == args.plan)
            missing, extra = compare(native, reference, args.sha)
            if missing or extra:
                print(f"Host parity failed (missing={missing}, extra={extra})", file=sys.stderr)
                return 1
            print(f"Matched {native['passed']} passing host cases")
    except (OSError, subprocess.SubprocessError, ET.ParseError, ValueError, TypeError, KeyError, AttributeError):
        # XML, JSON, paths and exception details can all contain private data.
        print("Host parity blocked by invalid, stale or incomplete evidence", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
