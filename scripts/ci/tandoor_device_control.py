"""Exercise one native device edit in a private copy after the full CI recording.

The original APK and recording stay untouched. A single packed snapshot from
that build drives both selections. Never use this control to narrow the gate.
"""
import argparse
from contextlib import chdir
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET
from zipfile import BadZipFile

from scripts.ci import tandoor_axiom_control as control
from scripts.ci import tandoor_device_apks as apks
from scripts.ci import tandoor_device_execution as execution
from scripts.ci import tandoor_device_snapshot as snapshot
from scripts.ci.tandoor_device_stage import require, stage
from scripts.ci.tandoor_host_parity import unique_fields

SUITE = "core-model"
APK = Path("core-model/build/outputs/apk/androidTest/core-model-androidTest.apk")
CLASS = Path(".tandoor/debug/core-model/kotlin") / control.PACKAGE.replace(".", "/") / "ClipRangeKt.class"
LOCK = Path("tandoor.lock")


def checkout(scratch, sha):
    root = Path.cwd()
    require(os.environ["GITHUB_ACTIONS"] == "true" and os.environ["GITHUB_SHA"] == sha)
    require(root == Path(os.environ["GITHUB_WORKSPACE"]) / "app")
    require(scratch.parent == root and re.fullmatch(r"\.snapshot\.[a-zA-Z0-9]{8}", scratch.name))
    require(re.fullmatch("[0-9a-f]{40}", sha))
    require(snapshot.invoke("git", "rev-parse", "--show-toplevel").strip() == str(root))
    require(snapshot.invoke("git", "rev-parse", "HEAD").strip() == sha)
    snapshot.invoke("git", "diff", "--quiet", "--cached", "HEAD", "--")
    snapshot.invoke("git", "diff", "--quiet", "--")


def fingerprint(path):
    require(path.resolve(strict=True) == path.absolute() and path.is_file())
    return sha256(path.read_bytes()).digest()


def build(lock):
    root = Path.cwd()
    report = json.loads(snapshot.invoke("tandoor", "device-test", ":core-model", "--variant", "debug",
                                        "--assemble-only", "--locked", "--offline", "--once", "--json"),
                        object_pairs_hook=unique_fields)
    require(report["ok"] is True and fingerprint(LOCK) == lock)
    apks.check_instrumentation(root, SUITE, report)
    apk = apks.apk(root, report, "testApk", SUITE + "@androidTest")
    return apk, fingerprint(apk), fingerprint(CLASS)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scratch", required=True, type=Path)
    parser.add_argument("--started-ns", required=True, type=int)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--axiom", default="axiom")
    options = parser.parse_args(argv)
    step = "checkout"
    try:
        checkout(options.scratch, options.sha)
        step = "release"
        require(snapshot.invoke(options.axiom, "--version").strip() == "axiom 0.17.0")
        step = "recording"
        _, owners, files, seen, always = snapshot.evidence(options.scratch, options.sha, options.started_ns)
        known = {test for test, suite in owners.items() if suite == SUITE}
        require(execution.FAILURES <= seen[SUITE] - always)
        with TemporaryDirectory(dir=options.scratch) as tmp:
            golden = Path(tmp) / "original.axb"
            step = "unchanged selection"
            floor, unchanged = snapshot.probe_suite(options.axiom, SUITE, files[SUITE], seen[SUITE],
                                                     known, packed_out=golden)
            baseline = unchanged | floor | (always & known)
            require(execution.FAILURES.isdisjoint(baseline))
            original = fingerprint(APK), fingerprint(CLASS)
            lock = fingerprint(LOCK)
            packed = fingerprint(golden)

            step = "isolated build"
            copy = Path(tmp) / "native"
            copy.mkdir()
            snapshot.invoke("git", "checkout-index", "--all", f"--prefix={copy}/")
            with chdir(copy):
                require(fingerprint(LOCK) == lock and build(lock)[1:] == original)
                step = "edit"
                source = copy / control.SOURCE
                require(source.resolve(strict=True) == source and source.stat().st_nlink == 1)
                saved = source.read_bytes()
                try:
                    control.edit(copy)
                    step = "changed build"
                    apk, apk_hash, class_hash = build(lock)
                    require(apk_hash != original[0] and class_hash != original[1])
                    step = "changed selection"
                    require(fingerprint(golden) == packed)
                    with stage(SUITE) as repo:
                        changed = snapshot.select(options.axiom, repo, golden, known)
                    selected = changed | floor | (always & known)
                    require(baseline < selected < known and execution.FAILURES <= selected - baseline)
                    step = "changed execution"
                    executed = execution.execute(apk, known, selected, mutated=True)
                    require(executed == len(selected))
                finally:
                    require(source.resolve(strict=True) == source and source.stat().st_nlink == 1)
                    source.write_bytes(saved)
                step = "restored build"
                reverted, apk_hash, class_hash = build(lock)
                require((apk_hash, class_hash) == original and source.read_bytes() == saved)
                step = "restored execution"
                require(execution.execute(reverted, known, selected, mutated=False) == executed)
            step = "original inputs"
            require(fingerprint(LOCK) == lock and (fingerprint(APK), fingerprint(CLASS)) == original)
        print(json.dumps(dict(tests=len(known), unchanged=len(baseline), selected=len(selected),
                              newly_selected=len(selected - baseline), executed=executed,
                              expected_failures=len(execution.FAILURES), restored=executed)))
        return 0
    except (OSError, ValueError, TypeError, AttributeError, LookupError, RuntimeError, BadZipFile,
            ET.ParseError, subprocess.SubprocessError):
        print(f"Device control failed ({step}). Keep the full run.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
