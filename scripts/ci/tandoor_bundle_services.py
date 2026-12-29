"""Prove that both release builds selected the synthetic non-debug client."""
import json
import os
from pathlib import Path
from xml.etree import ElementTree as ET

from scripts.ci.tandoor_debug_services import synthetic_config


CONFIG = Path("androidApp/google-services.json")
GRADLE = Path("androidApp/build/generated/res/processReleaseGoogleServices/values/values.xml")
NATIVE = Path(".tandoor/release/androidApp/generated-res/google-services/values/values.xml")
EXPECTED = {
    "gcm_defaultSenderId": "123456789",
    "project_id": "synthetic",
    "google_app_id": "1:123456789:android:release",
    "google_api_key": "synthetic-release",
    "google_crash_reporting_api_key": "synthetic-release",
}


def _fixture():
    config = synthetic_config()
    # The debug gate puts release first. Here a first-client shortcut must fail.
    config["client"].reverse()
    return json.dumps(config).encode()


def stage(root: Path) -> None:
    path = root / CONFIG
    try:
        if path.parent.resolve(strict=True) != path.parent:
            raise ValueError
        with path.open("xb") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(_fixture())
    except (OSError, RuntimeError, ValueError):
        raise ValueError("Cannot stage synthetic release services") from None


def _read(path):
    if (path.resolve(strict=True) != path or not path.is_file()
            or path.stat().st_nlink != 1 or not 0 < path.stat().st_size <= 16384):
        raise ValueError
    return path.read_bytes()


def _values(data):
    if b"<!" in data or b"\0" in data:
        raise ValueError
    resources = ET.fromstring(data.decode("utf-8"))
    if resources.tag != "resources" or resources.attrib or (resources.text or "").strip():
        raise ValueError
    missing = EXPECTED.copy()
    for item in resources:
        name = item.get("name")
        if (item.tag != "string" or len(item) or (item.tail or "").strip()
                or item.attrib != {"name": name, "translatable": "false"}
                or name not in missing or missing.pop(name) != item.text):
            raise ValueError
    if missing:
        raise ValueError


def verify(reference: Path, candidate: Path) -> None:
    try:
        if reference == candidate:
            raise ValueError
        fixture = _fixture()
        for root, output in ((reference, GRADLE), (candidate, NATIVE)):
            if _read(root / CONFIG) != fixture:
                raise ValueError
            _values(_read(root / output))
    except (ET.ParseError, OSError, RuntimeError, ValueError):
        raise ValueError("Synthetic release service evidence differs or is missing") from None
