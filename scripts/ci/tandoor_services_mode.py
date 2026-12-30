"""Mirror HomeSafe's debug Google Services selection in a disposable project."""
import json
import os
from pathlib import Path
import re
import stat


_NAME = "google-services.json"
_DEBUG = "com.meticulouscreations.homesafe.debug"


def _invalid(*_):
    raise ValueError("Invalid or ambiguous Google Services input")


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            _invalid()
        result[key] = value
    return result


def _text(value):
    if not isinstance(value, str) or not value or value != value.strip():
        _invalid()
    return value


def _mode(data):
    config = json.loads(data.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_invalid)
    clients = config["client"]
    if not isinstance(clients, list) or not clients:
        _invalid()
    packages = set()
    for client in clients:
        info = client["client_info"]
        package = _text(info["android_client_info"]["package_name"])
        if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]*(?:\.[a-zA-Z][a-zA-Z0-9_]*)+", package) or package in packages:
            _invalid()
        packages.add(package)
        if package == _DEBUG:
            project = config["project_info"]
            _text(project["project_id"])
            number = project["project_number"]
            if type(number) is int:
                number = str(number)
            if not re.fullmatch("[0-9]+", _text(number)):
                _invalid()
            _text(info["mobilesdk_app_id"])
            keys = client["api_key"]
            if not isinstance(keys, list) or len(keys) != 1:
                _invalid()
            _text(keys[0]["current_key"])
    return "debug" if _DEBUG in packages else "unmatched"


def _module(root):
    app = root.absolute() / "androidApp"
    if app.resolve(strict=True) != app or not app.is_dir():
        _invalid()
    return app


def _read(root):
    app = _module(root)
    # Variant-specific files can override the module file in either builder.
    for name in ("", "main", "debug", "Debug"):
        folder = app / "src" / name
        if folder.is_symlink() or os.path.lexists(folder / _NAME):
            _invalid()
    try:
        fd = os.open(app / _NAME, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return "absent", None
    with os.fdopen(fd, "rb") as file:
        entry = os.fstat(fd)
        if not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1:
            _invalid()
        data = file.read()
    return _mode(data), data


def classify(root: Path) -> str:
    """Return absent, unmatched or debug without exposing the input in diagnostics."""
    try:
        return _read(root)[0]
    except (ValueError, TypeError, KeyError, OSError, RuntimeError):
        raise ValueError("Cannot classify Google Services input") from None


def stage(source: Path, project: Path) -> str:
    """Only copy the exact validated debug bytes to a separate, clean checkout."""
    try:
        mode, data = _read(source)
        app = _module(project)
        if source.absolute().is_relative_to(app.parent) or app.parent.is_relative_to(source.absolute()):
            _invalid()
        for folder, dirs, files in os.walk(app.parent, onerror=_invalid):
            if any(name == _NAME or (Path(folder) / name).is_symlink() for name in dirs + files):
                _invalid()
        if mode == "debug":
            path = app / _NAME
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            try:
                with os.fdopen(fd, "wb") as file:
                    file.write(data)
            except BaseException:
                path.unlink(missing_ok=True)
                raise
        return mode
    except (ValueError, TypeError, KeyError, OSError, RuntimeError):
        raise ValueError("Cannot stage Google Services input") from None


def synthetic_config():
    """A made-up file with a release and a debug client, for checks that can't use HomeSafe's own."""
    def client(package, variant):
        return {
            "client_info": {
                "android_client_info": {"package_name": package},
                "mobilesdk_app_id": f"1:123456789:android:{variant}",
            },
            "api_key": [{"current_key": f"synthetic-{variant}"}],
        }

    package = "com.meticulouscreations.homesafe"
    # Release first so selecting the first client cannot pass accidentally.
    return {"project_info": {"project_number": "123456789", "project_id": "synthetic"},
            "client": [client(package, "release"), client(package + ".debug", "debug")]}
