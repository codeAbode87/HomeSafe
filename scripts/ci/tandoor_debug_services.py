"""Exercise the pinned HomeSafe comparison with two synthetic Google Services clients."""
import argparse
from contextlib import redirect_stderr, redirect_stdout
import importlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET


ENGINE_SHA = "4a4d6b99694928f16d0de7ba0a8f02c45617fbc1"
PACKAGE = "com.meticulouscreations.homesafe"
PROJECT = {"project_number": "123456789", "project_id": "synthetic"}
GRADLE = Path("reference/androidApp/build/generated/res/processDebugGoogleServices/values/values.xml")
NATIVE = Path("project/.tandoor/debug/androidApp/generated-res/google-services/values/values.xml")


def synthetic_config():
    def client(package, variant):
        return {
            "client_info": {
                "android_client_info": {"package_name": package},
                "mobilesdk_app_id": f"1:123456789:android:{variant}",
            },
            "api_key": [{"current_key": f"synthetic-{variant}"}],
        }

    # Release first so selecting the first client cannot pass accidentally.
    return {"project_info": PROJECT, "client": [client(PACKAGE, "release"), client(PACKAGE + ".debug", "debug")]}


def verify_values(path):
    if not path.is_file() or path.resolve(strict=True) != path or path.stat().st_nlink != 1:
        raise ValueError
    resources = ET.parse(path).getroot()
    expected = {
        "gcm_defaultSenderId": PROJECT["project_number"],
        "project_id": PROJECT["project_id"],
        "google_app_id": "1:123456789:android:debug",
        "google_api_key": "synthetic-debug",
        "google_crash_reporting_api_key": "synthetic-debug",
    }
    if resources.tag != "resources" or resources.attrib or (resources.text or "").strip():
        raise ValueError
    for item in resources:
        if (item.tag != "string" or len(item) or (item.tail or "").strip() or item.get("translatable") != "false"
                or set(item.attrib) != {"name", "translatable"}
                or item.attrib["name"] not in expected or expected.pop(item.attrib["name"]) != item.text):
            raise ValueError
    if expected:
        raise ValueError


def revision(folder, sha):
    if not re.fullmatch("[0-9a-f]{40}", sha):
        raise ValueError
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=folder, stderr=subprocess.DEVNULL)
    if head.strip() != sha.encode():
        raise ValueError


def qualify(source, engine, sha):
    revision(source, sha)
    if not engine.is_absolute():
        raise ValueError
    revision(engine, ENGINE_SHA)
    # homesafe.py imports its sibling comparison drivers.
    sys.path.insert(0, str(engine / "tests"))
    try:
        driver = importlib.import_module("homesafe")
        if Path(driver.__file__).resolve(strict=True) != engine / "tests/homesafe.py":
            raise ValueError
        with TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            if work.is_relative_to(source):
                raise ValueError
            services = work / "synthetic.json"
            services.write_text(json.dumps(synthetic_config()))
            count = driver.gate(source, work, "debug", services, False)
            if type(count) is not int or count <= 0:
                raise ValueError
            for output in (GRADLE, NATIVE):
                verify_values(work / output)
            revision(source, sha)
            return count
    finally:
        sys.path.pop(0)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--sha", required=True)
    args = parser.parse_args(argv)
    try:
        # Do not forward private diagnostic paths, XML or exception text.
        with open(os.devnull, "w") as sink, redirect_stderr(sink), redirect_stdout(sink):
            count = qualify(Path.cwd(), args.engine, args.sha)
    except Exception:
        print("Synthetic Google Services debug comparison failed", file=sys.stderr)
        return 1
    print(f"Verified both debug resource sets, APK comparison and {count} matching host tests")
    return 0


if __name__ == "__main__":
    sys.exit(main())
