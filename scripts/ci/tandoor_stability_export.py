"""Publish a complete, reviewable stability tree outside the source checkout."""
import ctypes
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from scripts.ci import tandoor_stability as gate


def destination(path):
    if (not path.is_absolute() or path.resolve() != path or path.is_relative_to(gate.ROOT)
            or not path.parent.is_dir() or os.path.lexists(path)):
        raise ValueError("expected a new absolute dump directory outside the checkout")


def publish(staged, target):
    # Path.rename can silently replace an existing empty directory. Require
    # atomic no-replace semantics even when two local commands finish together.
    libc = ctypes.CDLL(None, use_errno=True)
    source, dest = os.fsencode(staged), os.fsencode(target)
    if sys.platform == "darwin":
        result = libc.renamex_np(source, dest, 4)  # RENAME_EXCL
    elif sys.platform == "linux" and hasattr(libc, "renameat2"):
        result = libc.renameat2(-100, source, -100, dest, 1)  # AT_FDCWD, RENAME_NOREPLACE
    else:
        raise ValueError("exclusive stability dump publication unavailable")
    if result != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))


def export(reports, marker, rows, target):
    from scripts.ci.tandoor_stability_dump import render

    destination(target)
    threshold = marker.stat().st_mtime_ns
    with TemporaryDirectory(dir=target.parent, prefix=".stability-") as temp:
        staged = Path(temp) / "dump"
        staged.mkdir(mode=0o700)
        for module in gate.MODULES:
            source = reports / module / "stability-info.json"
            if (source.resolve(strict=True) != source or not source.is_file()
                    or source.stat().st_nlink != 1 or source.stat().st_mtime_ns <= threshold):
                raise ValueError("stale or redirected stability report")
            text = source.read_text(encoding="utf-8")
            prefix = module + "\tcurrent\t"
            if [prefix + row + "\n" for row in gate.report(text)] != [r for r in rows if r.startswith(prefix)]:
                raise ValueError("stability report changed after validation")
            data = render(module, text)
            if not data:
                raise ValueError("empty stability dump")
            path = staged / module / "stability" / (Path(module).name + ".stability")
            path.parent.mkdir(parents=True)
            with path.open("xb") as stream:
                os.fchmod(stream.fileno(), 0o600)
                stream.write(data)
        destination(target)
        publish(staged, target)
