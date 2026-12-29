"""Check a local prepare-axiom export against actual full host runs.

Use fresh checkouts of the same commit. Supply the Gradle full/capture artifact
from tandoor_host_parity.py export and a fresh unfiltered native test --json.
Selected Axiom 0.14 XML records requests, so it cannot establish this inventory.
Keep the TSV, native report and XML local. This checks coverage, not JVM parity.
"""
import argparse
import base64
from collections import Counter
from pathlib import Path
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

if __package__:
    from . import tandoor_host_parity as parity
    from .tandoor_hosts import host_output
else:
    import tandoor_host_parity as parity
    from tandoor_hosts import host_output


def locked_tasks(root):
    # The Gradle reference exporter uses exactly these two task selectors and
    # checks every nonempty module against the same lock before hashing cases.
    tasks = {}
    for line in (root / "tandoor.lock").read_text().splitlines():
        if not line.startswith("[compile ") or "@test" not in line:
            continue
        match = re.fullmatch(r"\[compile (:[\w-]+)@test( (?:\w+ )*debug(?: \w+)*)?\]", line)
        parity.require(match)
        module, variant = match.groups()
        parity.require(module not in tasks and bool(variant) == (module != ":fake-frigate"))
        tasks[module] = "testAndroidHostTest" if variant else "test"
    parity.require(":fake-frigate" in tasks and len(tasks) > 1)
    return tasks


def decode(value):
    return base64.b64decode(value, validate=True).decode("utf-8")


def check_classes(out, roots, capture):
    folder = out / ("capture-results" if capture else "results")
    parity.require(folder.resolve(strict=True) == folder)
    classes = set()
    for path in folder.glob("TEST-*.xml"):
        parity.require(not path.is_symlink())
        classes.update(case.attrib["classname"] for case in ET.parse(path).findall("testcase"))
    parity.require(classes)
    for name in classes:
        parity.require(all(part and "/" not in part and "\\" not in part for part in name.split(".")))
        files = [d / (name.replace(".", "/") + ".class") for d in roots]
        parity.require(any(p.is_file() and p.resolve() == p for p in files))


def check_manifest(root, path, capture):
    tasks = locked_tasks(root)
    remaining = tasks.copy()
    sidecar = Path(str(path) + ".env")
    parity.require(not path.is_symlink() and not sidecar.exists() and not sidecar.is_symlink())
    for row in path.read_text().splitlines():
        module, task, project, classpath, properties, heap, launch = row.split("\t")
        parity.require(remaining.pop(module) == task)
        directory = Path(project)
        parity.require(directory in (root / module[1:], root / "features" / module[1:]))
        parity.require(directory.is_dir() and directory.resolve() == directory)
        cp = [Path(item) for item in classpath.split(":")]
        parity.require(all(item.is_absolute() and item.exists() for item in cp))
        parity.require(heap.strip())
        decode(properties)

        # Check the discovery roots too. A row labelled with the right task
        # could otherwise launch another module's tests.
        out = host_output(root, capture) / (module[1:] + "@test")
        roots = [out / name for name in ("kotlin", "javac") if (out / name).is_dir()]
        parity.require(roots and all(d in cp and d.resolve() == d for d in roots))
        check_classes(out, roots, capture)
        fields = decode(launch).split("\n")
        parity.require(fields[0] == f"workingDir={directory}")
        parity.require(fields[1].startswith("javaExecutable=/") and fields[2] == f"tmpDir={out}/tmp")
        end = 3 + len(roots)
        parity.require(fields[3:end] == [f"testClassesDir={d}" for d in roots])
        parity.require(fields[end] in ("testFramework=junit4", "testFramework=platform"))
        parity.require(re.fullmatch("forkEvery=[0-9]+", fields[end + 1]))
        parity.require(all(field.startswith("jvmArg=") for field in fields[end + 2:]))
    parity.require(not remaining)
    return tasks


def check_preparation(report, tasks):
    parity.require(report["ok"] is True and report["testsRun"] is False and "errors" not in report)
    modules = report["modulesPrepared"]
    parity.require(isinstance(modules, list) and sorted(modules) == sorted(name + "@test" for name in tasks))


def check(root, sha, manifest, host, reference, capture, preparation=None):
    parity.require(re.fullmatch("[0-9a-f]{40}", sha))
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, stderr=subprocess.DEVNULL)
    parity.require(head.decode().strip() == sha)
    lock = root / "tandoor.lock"
    parity.require(not lock.is_symlink() and lock.read_bytes() == subprocess.check_output(
        ["git", "show", "HEAD:tandoor.lock"], cwd=root, stderr=subprocess.DEVNULL))
    tasks = check_manifest(root, manifest, capture)
    if preparation is not None:
        parity.require(not preparation.is_symlink())
        check_preparation(parity.read_json(preparation), tasks)
    native = parity.collect(root, "native", sha, host, native_capture=capture)
    parity.require(not reference.is_symlink())
    missing, extra = parity.compare(native, parity.read_json(reference), sha)
    parity.require(missing == extra == 0)
    return Counter(tasks.values()), native["passed"]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--preparation", type=Path, help="validate a prepare-axiom --json report against the lock")
    parser.add_argument("--capture", action="store_true",
                        help="require native --capture-axiom output under build/classes/tandoor")
    for option in ("--manifest", "--host", "--reference"):
        parser.add_argument(option, type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        counts, passed = check(Path.cwd(), **vars(args))
    except (OSError, subprocess.SubprocessError, ET.ParseError, ValueError, TypeError,
            LookupError, AttributeError, RuntimeError):
        # Paths, launch fields, test names and exception messages are private.
        print("Axiom inventory blocked by invalid, stale or incomplete evidence", file=sys.stderr)
        return 1
    print(f"Matched {counts['testAndroidHostTest']} Android host tasks, "
          f"{counts['test']} JVM task and {passed} passing host cases")
    return 0


if __name__ == "__main__":
    sys.exit(main())
