"""Run from the HomeSafe root with Tandoor and Greenlight on PATH.

Keep the ordinary Greenlight source checks. This companion job uses the full
locked Android lint run, so it needs no Gradle handoff script or saved setup.
"""
import json
import os
from pathlib import Path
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
    lint = subprocess.run(
        ["tandoor", "lint", ":androidApp", "--variant", "debug", "--once", "--locked", "--json"],
        cwd=root, stdout=subprocess.PIPE, check=True,
    )
    merged = collect(root, json.loads(lint.stdout))
    if before != [p.read_bytes() for p in protected]:
        raise ValueError("Lint changed the lock or a baseline")
    gate_report(root, merged)
    print(f"Greenlight accepted {len(MODULES)} Tandoor lint reports ({len(merged)} findings)")


if __name__ == "__main__":
    try:
        gate(Path.cwd())
    except subprocess.CalledProcessError as error:
        sys.exit(f"{error.cmd[0]} failed (exit {error.returncode})")
    except (OSError, ValueError, KeyError, TypeError, AttributeError, ET.ParseError):
        sys.exit("Tandoor lint reports, lock or baselines failed validation")
