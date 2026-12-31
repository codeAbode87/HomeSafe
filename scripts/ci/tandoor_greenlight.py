"""Run from the HomeSafe root with Tandoor and Greenlight on PATH.

Keep the ordinary Greenlight source checks. This companion job uses the full
locked Android lint run, so it needs no Gradle handoff script or saved setup.
"""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from xml.etree import ElementTree as ET


# HomeSafe's :androidApp checkDependencies closure. An incomplete report must
# fail, even when the missing module had no findings in the previous run.
MODULES = frozenset("""
    androidApp app home finance weather fitness atlas packages charging car3d
    kit shared icons core-data core-model resources database
""".split())

# Tandoor finds a result of main only for the same arguments, and keeps one only if lint asked nothing of the network
# (docs/ci-compiled-outputs.md).
OFFLINE = ["tandoor", "lint", ":androidApp", "--variant", "debug", "--once", "--locked", "--offline", "--json"]


class Missing(Exception):
    """Libraries that --offline did not find on this machine."""


def offline(root, env=None):
    result = subprocess.run(OFFLINE, cwd=root, env=env, stdout=subprocess.PIPE)
    if result.returncode:
        missing = re.findall(rb"[\w.:@#-]+: (\S+) is not on this machine", result.stdout)
        if missing:
            raise Missing(" ".join(sorted({name.decode() for name in missing})))
        raise subprocess.CalledProcessError(result.returncode, OFFLINE)
    return json.loads(result.stdout)


def online(root, env=None):
    """This fetches libraries and analyzes everything. Tandoor keeps none of its results."""
    command = [argument for argument in OFFLINE if argument != "--offline"]
    return json.loads(subprocess.run(command, cwd=root, env=env, stdout=subprocess.PIPE, check=True).stdout)


def unkept(result):
    """Why Tandoor keeps a module's result to itself. It names libraries and variables, nothing of the app."""
    return sorted({text.split("because ", 1)[1] for text in result.get("warnings", ()) if "lint runs each time, because " in text})


def collect(root, result):
    if result["ok"] is not True or result["vital"] is not False:
        raise ValueError("Expected full debug lint")
    merged = ET.Element("issues", format="6")
    pending = set(MODULES)
    applied = False
    for row in result["reports"]:
        name = row["module"].removeprefix(":")
        if row["ok"] is not True or name not in pending or row["module"] != ":" + name:
            raise ValueError("Missing, duplicate or failed lint module")
        pending.remove(name)
        xml, = [p for p in row["files"] if p.endswith(".xml")]
        path = (root / xml).resolve(strict=True)
        if path != root / ".tandoor" / "debug" / name / "lint" / "results.xml":
            raise ValueError("Unexpected report location")
        doc = ET.parse(path).getroot()
        if doc.tag != "issues" or doc.get("type") == "baseline":
            raise ValueError("Expected Android lint results")
        for issue in doc:
            if issue.tag != "issue" or not issue.get("id") or not issue.get("message"):
                raise ValueError("Malformed lint issue")
            if issue.get("severity") not in ("Warning", "Information", "Hint"):
                raise ValueError("Unknown or failing lint severity")
            # Isolated modules report baseline accounting separately. These
            # describe the baseline itself, not new diagnostics to import.
            if issue.get("severity") == "Hint" and issue.get("id") in ("LintBaseline", "LintBaselineFixed"):
                applied |= issue.get("id") == "LintBaseline"
                continue
            # Tandoor uses --fullpath for checkDependencies. Greenlight ignores
            # unlocated or external findings, so reject these before import.
            locations = issue.findall("location")
            if not locations:
                raise ValueError("Missing lint location")
            for location in locations:
                source = Path(location.attrib["file"])
                if not source.is_absolute():
                    raise ValueError("Ambiguous lint path")
                location.set("file", source.resolve().relative_to(root).as_posix())
            merged.append(issue)
    if pending or not applied:
        raise ValueError("Incomplete lint coverage or no applied baseline")
    return merged


def gate_report(root, merged, *, env=None, quiet=False):
    """Check the merged XML from collect() without retaining lint evidence."""
    root = root.resolve(strict=True)
    output = root / ".tandoor"
    if output.is_symlink() or not output.is_dir():
        raise ValueError("Expected a local Tandoor output directory")
    if quiet and (env is None or not env.get("PATH")):
        raise ValueError("Quiet Greenlight requires an isolated tool environment")
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        folder = Path(tmp)
        if folder.resolve(strict=True) != folder or folder.stat().st_mode & 0o077:
            raise ValueError("Expected a private lint report directory")
        report = folder / "lint-results-debug.xml"
        with report.open("xb") as stream:
            os.fchmod(stream.fileno(), 0o600)
            ET.ElementTree(merged).write(stream, encoding="utf-8", xml_declaration=True)
        mute = subprocess.DEVNULL if quiet else None
        subprocess.run(
            ["greenlight", "check", ".", "--imported-only", "--require-imports",
             "--import-lint", str(report.relative_to(root))],
            cwd=root, env=env, check=True, stdout=mute, stderr=mute,
        )


def gate(root):
    root = root.resolve()
    if (root / ".tandoor").is_symlink():
        raise ValueError("Redirected Tandoor output directory")
    protected = [root / name for name in (
        "tandoor.lock", "androidApp/lint-baseline.xml", "config/greenlight/baseline.txt",
    )]
    before = [p.read_bytes() for p in protected]
    try:
        result = offline(root)
    except Missing as error:
        print(f"Lint again with the network, to fetch {error}", flush=True)
        result = online(root)
    merged = collect(root, result)
    reused = result["reused"]
    if type(reused) is not int or not 0 <= reused <= len(MODULES):
        raise ValueError("Unexpected number of reused lint results")
    # Releases rely on this run, so it must not take a result from anywhere.
    if reused and os.environ.get("GITHUB_REF") == "refs/heads/main":
        raise ValueError("Lint on main reused results")
    if before != [p.read_bytes() for p in protected]:
        raise ValueError("Lint changed the lock or a baseline")
    gate_report(root, merged)
    for note in unkept(result):
        print("Lint can't be reused, because " + note)
    print(f"Greenlight accepted {len(MODULES)} Tandoor lint reports ({len(merged)} findings, {reused} reports reused from main)")


if __name__ == "__main__":
    try:
        gate(Path.cwd())
    except subprocess.CalledProcessError as error:
        sys.exit(f"{error.cmd[0]} failed (exit {error.returncode})")
    except (OSError, ValueError, KeyError, TypeError, AttributeError, ET.ParseError):
        sys.exit("Tandoor lint reports, lock or baselines failed validation")
