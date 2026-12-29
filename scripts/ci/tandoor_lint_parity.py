"""Compare full debug lint from the committed Android model and Gradle without credentials."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

from scripts.ci import tandoor_greenlight
from scripts.ci.tandoor_host_parity import unique_fields

REFERENCE = Path("androidApp/build/reports/lint-results-debug.xml")
PROTECTED = ("tandoor.lock", "tandoor.xdl", "androidApp/lint-baseline.xml",
             "config/greenlight/baseline.txt")
INVALID = (OSError, LookupError, TypeError, ValueError, AttributeError, RuntimeError,
           ElementTree.ParseError)


def regular(path):
    return path.is_file() and path.resolve(strict=True) == path and path.stat().st_nlink == 1


def native_evidence(project, report, lint):
    """Require all native XML, located findings and applied baseline counts."""
    try:
        modules = {":" + name for name in tandoor_greenlight.MODULES}
        paths = lint.lint_paths(project, report, modules)
        if not all(regular(path) for path in paths):
            raise ValueError
        # Run the same structural checks as native CI. The merged document
        # drops baseline accounting, so compare the original files instead.
        tandoor_greenlight.collect(project, report)
        actual = lint.findings(project, paths)
    except INVALID:
        raise ValueError("Incomplete or invalid lint evidence") from None
    counts = {"modules": len(paths), "active": 0, "baseline_errors": 0,
              "baseline_warnings": 0, "baseline_hints": 0}
    for key, count in actual.items():
        field = f"baseline_{key[2]}s" if key[0] == "LintBaseline" else "active"
        counts[field] += count
    return actual, counts


def compare(reference, project, report, lint):
    """Compare original reports, including duplicates and per-severity baseline counts."""
    actual, counts = native_evidence(project, report, lint)
    try:
        gradle = reference / REFERENCE
        if not regular(gradle):
            raise ValueError
        expected = lint.findings(reference, [gradle])
    except INVALID:
        raise ValueError("Incomplete or invalid lint evidence") from None
    if expected != actual:
        raise ValueError("Lint findings or baseline counts differ")
    return counts


def load_lint(engine):
    # CI verifies the engine revision before invoking the adapter.
    source = engine / "tests/homesafe_lint.py"
    if not engine.is_absolute() or not source.is_file() or source.is_symlink():
        raise ValueError("Missing pinned comparator")
    spec = importlib.util.spec_from_file_location("homesafe_lint", source)
    lint = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lint)
    return lint


def run(root, env, *args, capture=False):
    return subprocess.run(args, cwd=root, env=env, check=True, stdin=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL,
                          stdout=subprocess.PIPE if capture else subprocess.DEVNULL).stdout


def check_inputs(root, env, sha):
    if run(root, env, "git", "rev-parse", "HEAD", capture=True).strip() != sha.encode():
        raise ValueError("Revision mismatch")
    paths = (*PROTECTED, "**/tandoor.xdl")
    tracked = run(root, env, "git", "ls-files", "-z", "--", *paths, capture=True)
    names = set(os.fsdecode(tracked).split("\0")) - {""}
    if not names.issuperset(PROTECTED) or any(not regular(root / name) for name in names):
        raise ValueError("Missing model or baseline")
    for name in ("local.properties", "keystore.properties", "local.credentials.properties",
                 "androidApp/google-services.json"):
        if os.path.lexists(root / name):
            raise ValueError("Unexpected local settings")
    run(root, env, "git", "diff", "--quiet", sha, "--", *paths)
    if run(root, env, "git", "ls-files", "--others", "--", *paths, capture=True):
        raise ValueError("Unexpected model inputs")


def checkout(source, scratch, name, sha):
    folder = scratch / name
    folder.mkdir()
    home, tmp, root = folder / "home", folder / "tmp", folder / "app"
    home.mkdir()
    tmp.mkdir()
    env = {key: os.environ[key] for key in ("PATH", "JAVA_HOME", "ANDROID_HOME", "RUNNER_OS",
           "TANDOOR_HEAP", "TANDOOR_THREADS", "TANDOOR_CMDLINE_TOOLS") if key in os.environ}
    env.update(HOME=str(home), TMPDIR=str(tmp), GRADLE_USER_HOME=str(folder / "gradle"),
               JAVA_TOOL_OPTIONS=f'-Duser.home="{home}" -Djava.io.tmpdir="{tmp}"',
               TANDOOR_STRICT_IMPORT="1", TANDOOR_CACHE="off", TANDOOR_STORE=str(folder / "store"))
    run(source, env, "git", "clone", "--quiet", "--no-local", "--no-tags", "--depth=1",
        "--", str(source), str(root))
    check_inputs(root, env, sha)
    if any(os.path.lexists(root / path) for path in (".tandoor", "androidApp/build")):
        raise ValueError("Stale lint outputs")
    return root, env


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--sha", required=True)
    options = parser.parse_args(argv)
    stage = "setup"
    try:
        if not re.fullmatch("[0-9a-f]{40}", options.sha):
            raise ValueError
        lint = load_lint(options.engine)
        source = Path.cwd()
        with TemporaryDirectory(dir=os.environ["TMPDIR"]) as work:
            scratch = Path(work).resolve()
            stage = "committed inputs"
            reference, gradle_env = checkout(source, scratch, "reference", options.sha)
            project, native_env = checkout(source, scratch, "locked", options.sha)
            stage = "Gradle lint"
            run(reference, gradle_env, "./gradlew", "--no-daemon", "--no-scan", "--no-build-cache",
                "--max-workers=2", ":androidApp:lintDebug")
            stage = "locked Tandoor lint"
            report = json.loads(run(project, native_env, "tandoor", "lint", ":androidApp", "--variant",
                                    "debug", "--locked", "--once", "--json", capture=True),
                                object_pairs_hook=unique_fields)
            stage = "input preservation"
            check_inputs(reference, gradle_env, options.sha)
            check_inputs(project, native_env, options.sha)
            stage = "finding and baseline comparison"
            counts = compare(reference, project, report, lint)
    except (*INVALID, subprocess.SubprocessError, ImportError, SyntaxError):
        print(f"Locked debug lint comparison failed during {stage}", file=sys.stderr)
        return 1
    print(json.dumps(counts, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
