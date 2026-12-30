"""Compare two successful full HomeSafe host runs, keeping names and logs local.

Axiomatic v0.17.0 JunitXml.completed writes one case per requested ID, even
after a whole-class fallback. Its selected runs cannot prove invocation parity.
Use a full run or its capture XML, never selected.txt or PR XML.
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


def collect(root, sha, host, *, native_capture=False):
    root = root.resolve()
    require(not host.is_symlink())
    report = read_json(host)
    # Requires a fresh result for every locked module.
    total = verify(root, report, capture=native_capture)
    ids = Counter(case for entry in report["modules"] for case in cases(root / entry["xml"], entry["module"]))
    require(sum(ids.values()) == total)
    return {"version": 1, "sha": sha, "passed": total, "cases": dict(ids)}


def compare(native, reference, sha):
    for report in (native, reference):
        require(set(report) == {"version", "sha", "passed", "cases"})
        require(type(report["version"]) is int and report["version"] == 1)
        require(report["sha"] == sha)
        ids = report["cases"]
        require(isinstance(ids, dict) and ids)
        for digest, count in ids.items():
            require(re.fullmatch("[0-9a-f]{64}", digest) and type(count) is int and count > 0)
        require(type(report["passed"]) is int and report["passed"] == sum(ids.values()))
    actual, expected = Counter(native["cases"]), Counter(reference["cases"])
    return sum((expected - actual).values()), sum((actual - expected).values())


def main(argv=None):
    parser = argparse.ArgumentParser(description="Export the hashed cases of a full host run.")
    parser.add_argument("--host", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--sha", required=True)
    args = parser.parse_args(argv)
    try:
        require(re.fullmatch("[0-9a-f]{40}", args.sha))
        head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, stderr=subprocess.DEVNULL)
        require(head.strip() == args.sha)
        report = collect(Path.cwd(), args.sha, args.host)
        with args.out.open("x") as output:
            json.dump(report, output, sort_keys=True)
        print(f"Exported {report['passed']} passing host cases")
    except (OSError, subprocess.SubprocessError, ET.ParseError, ValueError, TypeError, KeyError, AttributeError):
        # XML, JSON, paths and exception details can all contain private data.
        print("Host export blocked by invalid, stale or incomplete evidence", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
