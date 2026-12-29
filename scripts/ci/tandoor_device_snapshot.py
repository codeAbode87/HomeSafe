"""Probe Axiom 0.14.0 immediately after a full native recording in a clean checkout.

Keep the unrecorded full run in apksim-results/. Supply the private scratch
directory containing results/ and recording/, and
the wall clock time just before recording. Each snapshot lives for one suite
of this build only. This cannot establish coverage across builds. Never
publish a baseline or use this probe to narrow a run.
"""
import argparse
from collections import Counter, defaultdict
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import xml.etree.ElementTree as ET

from scripts.ci.tandoor_device_parity import collect, digest
from scripts.ci.tandoor_device_stage import require, stage
from scripts.ci.tandoor_host_parity import unique_fields


def fresh(path, started):
    require(path.is_file() and not path.is_symlink())
    info = path.stat()
    require(info.st_nlink == 1 and started <= info.st_mtime_ns <= time.time_ns())


def case_counts(reports):
    # Recording can change retry behaviour. Compare original invocations only.
    return Counter((suite, cls, key) for suite, rows in reports.items() for cls, key, *_ in rows)


def evidence(scratch, sha, started):
    scratch = scratch.absolute()
    require(scratch.parent == Path.cwd() and scratch.is_dir() and not scratch.is_symlink())
    require(scratch.stat().st_uid == os.getuid() and scratch.stat().st_mode & 0o777 == 0o700)
    results, recording = scratch / "results", scratch / "recording"
    folder = recording / "witness"
    for directory in (results, recording, folder):
        require(directory.is_dir() and not directory.is_symlink())
        require(0 < started <= directory.stat().st_mtime_ns <= time.time_ns())
    index = recording / "suites.tsv"
    for path in (index, results / "results.json", *results.glob("*.xml")):
        fresh(path, started)

    # The XML preserves retries and repeated IDs which results.json loses.
    reports = collect("native", sha, results)["reports"]
    reference = collect("native", sha, Path("apksim-results"))["reports"]
    require(case_counts(reports) == case_counts(reference))
    expected = {key: suite for suite, rows in reports.items() for _, key, *_ in rows}
    repeated = Counter(key for rows in reports.values() for _, key, *_ in rows)
    unsafe = {key for suite, rows in reports.items() for _, key, attempts, retry in rows
              if attempts or retry is not None or repeated[key] > 1 or suite == "e2e"}
    owners, always = {}, set()
    for line in index.read_text().splitlines():
        test, suite, kind = line.split("\t")
        require(test not in owners and expected.get(digest(test)) == suite)
        require(kind in ("always", "witness") and test.partition("#")[2].split("[")[0].strip())
        owners[test] = suite
        if kind == "always" or digest(test) in unsafe:
            always.add(test)
    require(len(owners) == len(expected))

    files, seen = defaultdict(list), defaultdict(set)
    for path in folder.iterdir():
        fresh(path, started)
        match = re.fullmatch(r"([\w-]+?)(-rerun)?-[0-9]+\.jsonl", path.name)
        require(match and match[1] in reports and match[1] != "e2e")
        suite = match[1]
        files[suite].append(path)
        with path.open() as stream:
            for line in stream:
                require(line.endswith("\n"))
                row = json.loads(line, object_pairs_hook=unique_fields)
                test = row["test"]
                require(owners.get(test) == suite and type(row["capture_v"]) is int and row["capture_v"] == 5)
                duration = row.get("duration_us", 0)
                require(type(duration) is int and duration >= 0)
                require(type(row["passed"]) is bool and type(row["sealed"]) is bool)
                for key in ("atoms", "taints", "lookups", "static_writes"):
                    values = row.get(key, [])
                    require(isinstance(values, list) and all(isinstance(v, str) and v for v in values))
                if (match[2] or test in seen[suite] or not row["passed"] or not row["sealed"]
                        or row.get("taints") or not row["atoms"]):
                    always.add(test)
                seen[suite].add(test)
    always.update(test for test, suite in owners.items() if test not in seen[suite])
    return reports.keys(), owners, files, seen, always


def invoke(*args):
    return subprocess.run(args, check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          timeout=300, text=True).stdout


def check_snapshot(path, witnessed):
    # Snapshot can unseal a raw witness when it settles dynamic lookups.
    found, always = set(), set()
    with path.open() as stream:
        version, atoms, count = next(stream, "").split()
        require(version == "#AXIOM-GOLDEN-V4" and int(atoms) > 0 and int(count) == len(witnessed))
        remaining = int(atoms)
        for line in stream:
            require(line.endswith("\n"))
            if remaining:
                require(line.startswith("A\t"))
                remaining -= 1
                continue
            tag, name, passed, sealed, duration, values = line.rstrip("\n").split("\t")
            test = name.replace("%25", "%")
            require(tag == "T" and test in witnessed and test not in found and duration.isdecimal())
            require(passed in ("0", "1") and sealed in ("0", "1"))
            found.add(test)
            if passed != "1" or sealed != "1" or not values:
                always.add(test)
    require(not remaining and found == witnessed)
    return always


def probe_suite(axiom, suite, files, witnessed, known, *, packed_out=None):
    with TemporaryDirectory() as tmp, stage(suite) as repo:
        root = Path(tmp)
        folder = root / "witness"
        folder.mkdir()
        for path in files:
            shutil.copyfile(path, folder / path.name)
        golden, packed = root / "device.axg", packed_out or root / "device.axb"
        args = ("--repo", repo, "--target", "android")
        log = invoke(axiom, "snapshot", *args, "--witness-dir", folder, "--allow-empty", "--out", golden)
        classes = sum(1 for _ in (repo / "build/classes").rglob("*.class"))
        require(classes and re.findall(r": (\d+) \.class files,", log) == [str(classes)])
        always = check_snapshot(golden, witnessed)
        invoke(axiom, "pack", "--golden", golden, "--out", packed)
        return always, select(axiom, repo, packed, known)


def select(axiom, repo, packed, known):
    with TemporaryDirectory() as tmp:
        output = Path(tmp) / "selected"
        log = invoke(axiom, "select", "--repo", repo, "--target", "android",
                     "--golden", packed, "--out", output)
        selected = output.read_text().splitlines()
        require(re.findall(r"^  RUN +: (\d+)$", log, re.MULTILINE) == [str(len(selected))])
        require(len(selected) == len(set(selected)) and set(selected) <= known)
        return set(selected)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scratch", required=True, type=Path)
    parser.add_argument("--started-ns", required=True, type=int)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--axiom", default="axiom")
    options = parser.parse_args(argv)
    step = "revision"
    try:
        require(re.fullmatch("[0-9a-f]{40}", options.sha))
        require(invoke("git", "rev-parse", "HEAD").strip() == options.sha)
        step = "release"
        require(invoke(options.axiom, "--version").strip() == "axiom 0.14.0")
        step = "recording"
        suites, owners, files, seen, always = evidence(options.scratch, options.sha, options.started_ns)
        step = "suite snapshot or selection"
        selected = set()
        for suite in suites:
            known = {test for test, name in owners.items() if name == suite}
            floor, chosen = probe_suite(options.axiom, suite, files[suite], seen[suite], known)
            always.update(floor)
            selected.update(chosen)
        step = "no usable witnesses"
        require(owners.keys() - always)
        print(json.dumps(dict(suites=len(suites), tests=len(owners), always=len(always),
                              selected=len(selected | always), e2e=sum(s == "e2e" for s in owners.values()))))
        return 0
    except (OSError, ValueError, TypeError, AttributeError, LookupError, RuntimeError,
            ET.ParseError, subprocess.SubprocessError):
        print(f"Device snapshot unavailable ({step}). Keep the full run.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
