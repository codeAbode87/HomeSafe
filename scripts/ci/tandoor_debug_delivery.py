"""Check that the debug APK built with the stability analyzer is the one built without it.

Uses made-up services, and also requires fresh Compose stability reports.
"""
import argparse
from contextlib import redirect_stderr, redirect_stdout
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

from scripts.ci import tandoor_stability as gate
from scripts.ci import tandoor_stability_native as native
from scripts.ci.tandoor_services_mode import synthetic_config


APK = Path("androidApp-debug.apk")
DIFFERENT = {
    native.PAYLOAD_CHANGED: "The stability analyzer changed what the debug APK holds",
    native.BYTES_CHANGED: "The debug APK holds the same with and without the stability analyzer, but is packed differently",
}


def verify_resources(apk):
    tool = Path(os.environ["ANDROID_HOME"]) / "build-tools/36.0.0/aapt2"
    table = subprocess.check_output([tool, "dump", "resources", apk], stderr=subprocess.DEVNULL,
                                    env={}, timeout=60)
    if b"synthetic-release" in table or b"1:123456789:android:release" in table:
        raise ValueError
    expected = {
        b"gcm_defaultSenderId": b"123456789",
        b"project_id": b"synthetic",
        b"google_app_id": b"1:123456789:android:debug",
        b"google_api_key": b"synthetic-debug",
        b"google_crash_reporting_api_key": b"synthetic-debug",
    }
    seen = set()
    # Each key must have exactly one default value and no qualified overrides.
    for block in re.split(rb"(?m)^ *resource 0x[0-9a-fA-F]+ +", table)[1:]:
        lines = block.splitlines()
        resource = re.match(rb"(?:[\w.]+:)?string/(\w+)\b", lines[0])
        if resource and resource[1] in expected:
            name = resource[1]
            values = [line.strip() for line in lines[1:] if line.lstrip().startswith(b"(")]
            if name in seen or values != [b'() "' + expected[name] + b'"']:
                raise ValueError
            seen.add(name)
    if seen != expected.keys():
        raise ValueError


def verify_output(output, started):
    if output.resolve(strict=True) != output or not output.is_dir():
        raise ValueError
    reports = {Path("reports") / module / "stability-info.json" for module in gate.MODULES}
    if len(reports) != 11:
        raise ValueError
    files = reports | {APK, Path(native.CLASSES)}
    folders = {parent for path in reports for parent in path.parents if parent != Path(".")}
    for folder, dirs, names in os.walk(output, onerror=gate._raise):
        for name in dirs:
            path = Path(folder) / name
            if path.is_symlink() or path.relative_to(output) not in folders:
                raise ValueError
        for name in names:
            path = Path(folder) / name
            relative = path.relative_to(output)
            if relative not in files or path.is_symlink() or not path.is_file():
                raise ValueError
            info = path.stat()
            if info.st_nlink != 1 or not info.st_size or info.st_mtime_ns <= started:
                raise ValueError
            if relative in reports:
                gate.report(path.read_text(encoding="utf-8"))
            files.remove(relative)
    if files:
        raise ValueError
    verify_resources(output / APK)


def qualify(sha, jars, output):
    if (not re.fullmatch("[0-9a-f]{40}", sha) or not output.is_absolute() or output.resolve() != output
            or output.is_relative_to(gate.ROOT) or os.path.lexists(output)):
        raise ValueError
    with TemporaryDirectory(dir=output.parent) as scratch:
        root = Path(scratch)
        config = root / "androidApp/google-services.json"
        config.parent.mkdir()
        config.write_text(json.dumps(synthetic_config()))
        started = config.stat().st_mtime_ns
        result = native.main(["--sha", sha, "--jars", str(jars), "--output", str(output),
                              "--check-identity", "--services-root", str(root)])
        if type(result) is int and result in DIFFERENT:
            return result
        if type(result) is not int or result != 0:
            raise ValueError
        verify_output(output, started)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--jars", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        # native.main isolates its subprocesses when --services-root is set.
        with open(os.devnull, "w") as sink, redirect_stderr(sink), redirect_stdout(sink):
            result = qualify(args.sha, args.jars, args.output)
    except (Exception, SystemExit):
        print("Synthetic debug delivery failed", file=sys.stderr)
        return 1
    if result:
        print(DIFFERENT[result], file=sys.stderr)
        return result
    print("Verified synthetic debug APK identity, resources and 11 fresh stability reports")
    return 0


if __name__ == "__main__":
    sys.exit(main())
