"""Publish the original debug APK and the verified stability reports separately."""
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from scripts.ci import tandoor_preview as preview
from scripts.ci import tandoor_stability as gate


APK = Path(".tandoor/debug/androidApp/androidApp-debug.apk")
PACKAGE = "com.meticulouscreations.homesafe.debug"


def _destination(source, output, name):
    for root in (source, output):
        if not root.is_absolute() or root.resolve(strict=True) != root or not root.is_dir():
            raise ValueError("Expected an absolute, independent directory")
    target = output / name
    if output.is_relative_to(source) or source.is_relative_to(output) or os.path.lexists(target):
        raise ValueError("Expected a separate unused export destination")
    return target


def _regular(path):
    if path.resolve(strict=True) != path or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("Expected a regular independent input")


def export_apk(checkout, apk, output, env):
    """Verify the actual copy before publishing it, ahead of the instrumented build."""
    target = _destination(checkout, output, APK.name)
    if apk != checkout / APK:
        raise ValueError("Unexpected stability APK path")
    _regular(apk)
    key = checkout / preview.DEBUG_KEYSTORE_REL
    _regular(key)
    tools = Path(env["ANDROID_HOME"]) / "build-tools/36.0.0"
    expected = preview.export_debug_keystore_sha256(key, env)
    with TemporaryDirectory(dir=output, prefix=".apk-") as scratch:
        candidate = Path(scratch) / APK.name
        shutil.copyfile(apk, candidate)
        candidate.chmod(0o600)
        certs = preview.run(candidate.parent, env, [tools / "apksigner", "verify", "--verbose",
                                                  "--print-certs", candidate], "verify debug APK")
        if preview.parse_signer(certs, "debug") != expected:
            raise ValueError("Unexpected stability APK signer")
        badging = preview.run(candidate.parent, env, [tools / "aapt2", "dump", "badging", candidate],
                              "verify debug package")
        identity = preview.parse_badging(badging, "debug")
        if identity["package"] != PACKAGE or b"application-debuggable" not in badging.splitlines():
            raise ValueError("Expected a debuggable HomeSafe package")
        # Same filesystem. A concurrent publisher cannot overwrite the first copy.
        os.link(candidate, target)
    return target


def export_reports(reports, output):
    """After gate.inputs and comparison, publish just the expected JSON tree."""
    target = _destination(reports, output, "reports")
    expected = {Path(module) / "stability-info.json" for module in gate.MODULES}
    if not expected or set(gate._inventory(reports, source=False)) != expected:
        raise ValueError("Unexpected stability report inventory")
    with TemporaryDirectory(dir=output, prefix=".reports-") as scratch:
        staged = Path(scratch) / "reports"
        for relative in sorted(expected):
            data = (reports / relative).read_bytes()
            try:
                gate.report(data.decode("utf-8"))
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError("Invalid stability report") from exc
            path = staged / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        staged.rename(target)
    return target
