"""Require fresh JUnit results for every locked HomeSafe host-test module."""
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET


def check_counts(entry, total):
    for field, count in (("passed", total), ("failed", 0), ("skipped", 0)):
        if type(entry.get(field)) is not int or entry[field] != count:
            raise ValueError(f"Inconsistent {field} in {entry.get('module', 'summary')}")


def host_output(root, capture):
    return root / ("build/classes/tandoor/debug" if capture else ".tandoor/debug")


def verify(root, report, *, capture=False, out=None, modules=None):
    """Return the passed cases of every locked module, or of the given ones in the given output."""
    root = root.resolve()
    out = out or host_output(root, capture)
    lock = (root / "tandoor.lock").read_text()
    expected = set(re.findall(r"^\[compile (:[^ ]+)@test(?: (?:\w+ )*debug(?: \w+)*)?\]$", lock, re.M))
    # Detect tests added to a module before the lock has been refreshed.
    sources = {":fake-frigate"}
    for build in root.glob("**/tandoor.xdl"):
        module = build.parent
        if re.search(r"\bhostTest true\b", build.read_text()) and any(
            next((module / "src" / source).rglob(pattern), None)
            for source in ("commonTest", "androidHostTest")
            for pattern in ("*.kt", "*.java")
        ):
            sources.add(":" + module.name)
    if sources - expected:
        raise ValueError(f"Missing locked host modules: {sorted(sources - expected)}")
    if modules is not None:
        if not modules or not modules <= expected:
            raise ValueError("Unknown selected host modules")
        expected = set(modules)
    if report.get("ok") is not True or report.get("broken") or report.get("failures"):
        raise ValueError("Unsuccessful host tests")

    results = "capture-results" if capture else "results"
    total = 0
    for entry in report["modules"]:
        name = entry["module"]
        folder = (root / entry["xml"]).resolve(strict=True)
        if (name not in expected or entry.get("same") is not False
                or folder != out / (name[1:] + "@test") / results):
            raise ValueError(f"Unexpected, duplicate or stale host results for {name}")
        expected.remove(name)
        count = 0
        for path in folder.glob("TEST-*.xml"):
            if path.is_symlink():
                raise ValueError(f"Redirected report for {name}")
            suite = ET.parse(path).getroot()
            cases = suite.findall("testcase")
            if (suite.tag != "testsuite" or suite.get("tests") != str(len(cases))
                    or any(suite.get(key) != "0" for key in ("errors", "failures", "skipped"))):
                raise ValueError(f"Incomplete or unsuccessful suite for {name}")
            for case in cases:
                if (not case.get("classname") or not case.get("name")
                        or any(child.tag not in ("system-out", "system-err") for child in case)):
                    raise ValueError(f"Invalid test result for {name}")
            count += len(cases)
        if not count:
            raise ValueError(f"No host tests for {name}")
        check_counts(entry, count)
        total += count
    if expected:
        raise ValueError(f"Missing host results: {sorted(expected)}")
    check_counts(report, total)
    return total


if __name__ == "__main__":
    if __package__:
        from . import tandoor_host_methods
    else:
        import tandoor_host_methods

    root = Path.cwd()
    data = json.loads(Path(sys.argv[1]).read_text())
    total = verify(root, data)
    compiled = tandoor_host_methods.verify(root, data)
    if type(compiled) is not int or compiled != total:
        sys.exit("Compiled and executed host test totals differ")
    print(f"Verified {total} host tests across {len(data['modules'])} modules")
    if len(sys.argv) > 2:
        print(f"Host tests: full, {total} of {total}, because {sys.argv[2]}")
