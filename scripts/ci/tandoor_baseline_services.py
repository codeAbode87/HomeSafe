"""Bind nonMinifiedRelease profile inputs to the production Firebase client."""
from functools import wraps
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
from xml.etree import ElementTree as ET


NAME = "google-services.json"
PACKAGE = "com.meticulouscreations.homesafe"
LIMIT = 1024 * 1024


def _private(fn):
    @wraps(fn)
    def call(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception:
            raise ValueError("Invalid profile Google Services evidence") from None
    return call


def _invalid(*_):
    raise ValueError


def _require(check):
    if not check:
        _invalid()


def _unique(pairs):
    result = {}
    for key, value in pairs:
        _require(key not in result)
        result[key] = value
    return result


def _text(value):
    _require(isinstance(value, str) and value and value.strip() == value and value.isprintable())
    return value


def _expected(data):
    doc = json.loads(data.decode(), object_pairs_hook=_unique, parse_constant=_invalid)
    info = doc["project_info"]
    sender = info["project_number"]
    if type(sender) is int:
        sender = str(sender)
    _require(re.fullmatch("[1-9][0-9]*", sender))
    clients = {}
    _require(isinstance(doc["client"], list))
    for entry in doc["client"]:
        package = entry["client_info"]["android_client_info"]["package_name"]
        _require(re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+", package)
                 and package not in clients)
        clients[package] = entry
    client = clients[PACKAGE]
    app = client["client_info"]["mobilesdk_app_id"]
    _require(re.fullmatch(r"1:" + sender + r":android:[A-Za-z0-9]+", app))
    keys = client["api_key"]
    _require(isinstance(keys, list) and len(keys) == 1)
    key = _text(keys[0]["current_key"])
    _require(re.fullmatch(r"[A-Za-z0-9_-]+", key))
    expected = {"gcm_defaultSenderId": sender, "google_app_id": app,
                "project_id": _text(info["project_id"]), "google_api_key": key,
                "google_crash_reporting_api_key": key}
    for field, name in (("storage_bucket", "google_storage_bucket"), ("firebase_url", "firebase_database_url")):
        if field in info:
            expected[name] = _text(info[field])
    oauth = client.get("oauth_client", [])
    _require(isinstance(oauth, list))
    for entry in oauth:
        if str(entry["client_type"]) == "3":
            _require("default_web_client_id" not in expected)
            expected["default_web_client_id"] = _text(entry["client_id"])
    services = client.get("services", {})
    if str(services.get("maps_service", {}).get("status")) == "2":
        expected["google_maps_key"] = key
    analytics = services.get("analytics_service", {})
    if str(analytics.get("status")) == "2":
        expected["ga_trackingId"] = _text(analytics["analytics_property"]["tracking_id"])
    return expected


def _read(path):
    _require(path.resolve(strict=True) == path)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and 0 < info.st_size <= LIMIT)
        data = stream.read(LIMIT + 1)
        _require(len(data) == info.st_size)
        return data


def _write(path, data):
    _require(path.parent.resolve(strict=True) == path.parent)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            _require(stream.write(data) == len(data))
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def _config(root):
    app = root / "androidApp"
    _require(app.resolve(strict=True) == app and app.is_dir())
    # No source set may substitute a different file for the module input.
    src = app / "src"
    _require(not src.is_symlink())
    if src.exists():
        _require(src.is_dir())
        for folder, dirs, files in os.walk(src, onerror=_invalid):
            for name in dirs + files:
                _require(name.lower() != NAME and not (Path(folder) / name).is_symlink())
    return app / NAME


@_private
def stage(root: Path, services: Path | None) -> str | None:
    dest = _config(root)
    _require(not os.path.lexists(dest))
    if services is None:
        return None
    data = _read(services)
    _expected(data)
    _write(dest, data)
    return hashlib.sha256(data).hexdigest()


@_private
def evidence(root: Path) -> str | None:
    dest = _config(root)
    if not os.path.lexists(dest):
        return None
    data = _read(dest)
    _expected(data)
    return hashlib.sha256(data).hexdigest()


@_private
def verify(root: Path, values: Path) -> None:
    dest = _config(root)
    _require(values.resolve() == values)
    if not os.path.lexists(dest):
        _require(not os.path.lexists(values))
        return
    expected = _expected(_read(dest))
    xml = _read(values).decode()
    _require("<!" not in xml)
    resources = ET.fromstring(xml)
    _require(resources.tag == "resources" and not resources.attrib and not (resources.text or "").strip())
    for item in resources:
        _require(item.tag == "string" and not len(item) and not (item.tail or "").strip()
                 and set(item.attrib) == {"name", "translatable"} and item.get("translatable") == "false"
                 and expected.pop(item.attrib["name"]) == item.text)
    _require(not expected)


@_private
def fixture(path: Path) -> None:
    def client(package, suffix):
        return {"client_info": {"android_client_info": {"package_name": package},
                                "mobilesdk_app_id": f"1:123456789:android:{suffix}"},
                "api_key": [{"current_key": f"synthetic-{suffix}"}]}

    doc = {"project_info": {"project_number": "123456789", "project_id": "synthetic"},
           "client": [client(PACKAGE + ".debug", "abcdef01"), client(PACKAGE, "abcdef02")]}
    _write(path, json.dumps(doc).encode())


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "fixture":
        sys.exit("Expected fixture destination")
    try:
        fixture(Path(sys.argv[2]))
    except ValueError:
        sys.exit("Cannot stage synthetic profile Google Services input")
