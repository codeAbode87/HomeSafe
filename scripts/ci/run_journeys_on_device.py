"""Run named tests of one self-instrumenting APK on the connected device, and require each to pass.

    python3 scripts/ci/run_journeys_on_device.py APK RESULTS.xml --aapt2 AAPT2 [--delay-ms N] CLASS#METHOD...

The APK is Tandoor's (`tandoor device-test :app --assemble-only`). A test that is missing, skipped,
ignored or reported twice fails the run, as does an instrumentation that didn't finish. The results
are JUnit XML, for scripts/print-test-failures.py.
"""
import argparse
from pathlib import Path
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

RUNNER = "androidx.test.runner.AndroidJUnitRunner"
TEST = re.compile(r"[A-Za-z_][\w.]*#[A-Za-z_]\w*")


def parse(log):
    """Each finished test's status code and stack trace, and whether the instrumentation finished."""
    finished = []
    fields, key, done = {}, None, False
    for line in log.splitlines():
        if line.startswith("INSTRUMENTATION_STATUS: "):
            key, _, value = line.split(": ", 1)[1].partition("=")
            fields[key] = value
        elif line.startswith("INSTRUMENTATION_STATUS_CODE: "):
            code = int(line.split(": ", 1)[1])
            if code != 1:  # 1 is a test's start.
                finished.append((f"{fields.get('class')}#{fields.get('test')}", code, fields.get("stack", "")))
            fields, key = {}, None
        elif line.startswith("INSTRUMENTATION_"):
            done |= line.strip() == "INSTRUMENTATION_CODE: -1"
            key = None
        elif key:
            fields[key] += "\n" + line
    return finished, done


def problems(expected, finished, done):
    ran = [name for name, _, _ in finished]
    found = [f"{name} ended with status {code}" for name, code, _ in finished if code != 0]
    found += [f"{name} ran {ran.count(name)} times" for name in expected if ran.count(name) != 1]
    found += [f"{name} wasn't asked for" for name in ran if name not in expected]
    if not done:
        found.append("the instrumentation didn't finish")
    return found


def junit(finished):
    suite = ET.Element("testsuite", name="device journeys", tests=str(len(finished)))
    for name, code, stack in finished:
        cls, _, method = name.partition("#")
        case = ET.SubElement(suite, "testcase", classname=cls, name=method)
        if code in (-3, -4):
            ET.SubElement(case, "skipped")
        elif code != 0:
            # XML 1.0 can't hold most control characters.
            ET.SubElement(case, "failure").text = re.sub(r"[^\t\n\x20-\ud7ff\ue000-\ufffd]", "?", stack)
    return ET.tostring(suite, encoding="unicode")


def adb(*args):
    result = subprocess.run(["adb", *args], text=True, errors="replace", stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if result.returncode:
        sys.exit(f"adb {args[0]} failed: {result.stdout.strip()}")
    return result.stdout


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("apk", type=Path)
    parser.add_argument("results", type=Path)
    parser.add_argument("tests", nargs="+")
    parser.add_argument("--aapt2", required=True)
    parser.add_argument("--delay-ms", type=int, default=0, help="AndroidJUnitRunner's delay_msec, before each test")
    args = parser.parse_args(argv)
    if len(set(args.tests)) != len(args.tests) or not all(TEST.fullmatch(test) for test in args.tests):
        sys.exit("Name each test once, as CLASS#METHOD")
    package = subprocess.check_output([args.aapt2, "dump", "packagename", str(args.apk)], text=True).strip()
    if not re.fullmatch(r"[A-Za-z]\w*(\.[A-Za-z]\w*)+", package):
        sys.exit("The APK has no package name")
    if "Success" not in adb("install", "-r", "-t", str(args.apk)).split():
        sys.exit("adb didn't install the APK")
    extras = ["-e", "delay_msec", str(args.delay_ms)] if args.delay_ms else []
    log = adb("shell", "am", "instrument", "-w", "-r", *extras, "-e", "class", ",".join(args.tests), f"{package}/{RUNNER}")
    finished, done = parse(log)
    args.results.parent.mkdir(parents=True, exist_ok=True)
    args.results.write_text(junit(finished))
    found = problems(args.tests, finished, done)
    for problem in found:
        print("::error::" + problem)
    if not done:
        print(log[-4000:])
    if not found:
        print(f"{len(finished)} journeys passed")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
