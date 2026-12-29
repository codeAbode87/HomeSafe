"""Pin the minimal debug Google Services delta for disposable HomeSafe copies."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile


ROOT = Path(__file__).resolve().parents[2]
_APP = "androidApp/tandoor.xdl"
_LOCK = "tandoor.lock"
_FEATURE = b"  googleServices {}\n"
_STAMPS = {"import_stamp": b"[import]\ndebug\n", "jvm_stamp": b"[jvmApplication :fake-frigate]\n"}


def _raise(error):
    raise error


def _model(root):
    files = {}
    for folder, dirs, names in os.walk(root, onerror=_raise):
        here = Path(folder)
        if ".git" in dirs:
            dirs.remove(".git")
        if any((here / d).is_symlink() or d.endswith(".xdl") or d == _LOCK for d in dirs):
            raise ValueError("Unexpected model directory or link")
        for name in names:
            if not name.endswith(".xdl") and name != _LOCK:
                continue
            path = here / name
            entry = path.lstat()
            if not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1:
                raise ValueError("Expected independent regular model files")
            files[path.relative_to(root).as_posix()] = path.read_bytes()
    if not {_APP, _LOCK, "tandoor.xdl"} <= files.keys():
        raise ValueError("Incomplete Tandoor model")
    return files


def _digest(files):
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
    return hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()


def _stamp(lock, prefix):
    header = prefix.splitlines()[0]
    if lock.splitlines().count(header) != 1:
        raise ValueError("Missing or ambiguous lock section")
    match = re.search(rb"^" + re.escape(prefix) + rb"([0-9a-f]{32})\n(?=\n|\Z)", lock, re.M)
    if not match:
        raise ValueError("Expected a debug lock with canonical stamps")
    return match[1].decode("ascii")


def _render(files, overlay):
    lines = files[_APP].splitlines(keepends=True)
    index = overlay["line"]
    if type(index) is not int or not 0 < index < len(lines):
        raise ValueError("Invalid Google Services line")
    # The importer indents each block level by two spaces.
    following = next((line for line in lines[index:] if line.strip()), b"")
    if (lines[0] != b"androidApplication {\n" or b"googleServices" in files[_APP]
            or not re.match(rb"^(  [A-Za-z]|\})", following)):
        raise ValueError("Expected a single application-level Google Services addition")
    lines.insert(index, _FEATURE)
    lock = files[_LOCK]
    if lock.splitlines().count(b"[import scope]") != 1 or not re.search(
            rb"^\[import scope\]\nandroid\n(?=\n|\Z)", lock, re.M):
        raise ValueError("Expected an Android-only import")
    for key, prefix in _STAMPS.items():
        old = _stamp(lock, prefix)
        new = overlay[key]
        if not isinstance(new, str) or not re.fullmatch("[0-9a-f]{32}", new) or new == old:
            raise ValueError("Expected updated import and JVM stamps")
        lock = re.sub(rb"^" + re.escape(prefix) + old.encode(), prefix + new.encode(), lock, flags=re.M)
    return {**files, _APP: b"".join(lines), _LOCK: lock}


def derive(base: Path, imported: Path) -> dict:
    """Accept only the exact byte-level delta emitted by the debug importer."""
    before, after = _model(base), _model(imported)
    overlay = {
        "version": 1,
        "base_sha256": _digest(before),
        "imported_sha256": _digest(after),
        "line": after[_APP].splitlines(keepends=True).index(_FEATURE),
        **{key: _stamp(after[_LOCK], prefix) for key, prefix in _STAMPS.items()},
    }
    if _render(before, overlay) != after:
        raise ValueError("Unexpected changes in imported Tandoor model")
    return overlay


def _replace(path, data):
    temp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with temp:
            temp.write(data)
        os.chmod(temp.name, stat.S_IMODE(path.stat().st_mode))
        os.replace(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def apply(project: Path, overlay: dict) -> None:
    """Apply a reviewed overlay to an exclusively owned disposable copy."""
    if project.is_symlink() or project.resolve() == ROOT:
        raise ValueError("Expected a separate disposable project")
    if (type(overlay) is not dict or set(overlay) != {"version", "base_sha256", "imported_sha256", "line", *_STAMPS}
            or type(overlay["version"]) is not int or overlay["version"] != 1):
        raise ValueError("Unsupported Google Services overlay")
    before = _model(project)
    if _digest(before) != overlay["base_sha256"]:
        raise ValueError("Stale Google Services base model")
    after = _render(before, overlay)
    if _digest(after) != overlay["imported_sha256"]:
        raise ValueError("Stale Google Services import")
    _replace(project / _APP, after[_APP])
    try:
        _replace(project / _LOCK, after[_LOCK])
    except OSError:
        _replace(project / _APP, before[_APP])
        raise
