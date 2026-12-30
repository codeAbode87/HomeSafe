"""Run locked debug lint without Gradle and gate its findings in Greenlight."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

from scripts.ci import tandoor_downloads, tandoor_greenlight, tandoor_outputs
from scripts.ci.tandoor_host_parity import unique_fields
from scripts.ci.tandoor_services_mode import classify, stage as stage_services


SERVICES = "androidApp/google-services.json"
WRAPPERS = ("gradlew", "gradlew.bat", "gradle/wrapper/gradle-wrapper.jar")
PROTECTED = ("tandoor.lock", "tandoor.xdl", "androidApp/lint-baseline.xml",
             "config/greenlight/baseline.txt")
MODEL = {"tandoor.lock", "androidApp/tandoor.xdl"}


def require(condition):
    if not condition:
        raise ValueError


def regular(path):
    return path.is_file() and path.resolve(strict=True) == path and path.stat().st_nlink == 1


def run(root, env, *args, capture=False):
    return subprocess.run(args, cwd=root, env=env, check=True, stdin=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL,
                          stdout=subprocess.PIPE if capture else subprocess.DEVNULL).stdout


def digest(path):
    require(regular(path))
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def snapshot(root, env, sha, *, isolated=False):
    """Allow only deliberate wrapper removal."""
    def git(*args):
        return run(root, env, "git", *args, capture=True)

    require(git("rev-parse", "HEAD").strip() == sha.encode())
    exclusions = []
    if isolated:
        exclusions = [f":(exclude){name}" for name in WRAPPERS]
        check_isolated(root, env)
    git("diff", "--quiet", sha, "--", ".", *exclusions)
    paths = (*PROTECTED, "*.xdl", "**/tandoor.lock")
    require(not git("ls-files", "--others", "-z", "--", *paths))
    tracked = set(os.fsdecode(git("ls-files", "-z", "--", *paths)).split("\0")) - {""}
    require(tracked.issuperset(PROTECTED) and tracked.issuperset(MODEL))
    for name in ("local.properties", "local.credentials.properties", "keystore.properties", "androidApp/keystore"):
        require(not os.path.lexists(root / name))
    result = {name: digest(root / name) for name in tracked}
    if classify(root) != "absent":
        result[SERVICES] = digest(root / SERVICES)
    return result


def check_isolated(project, env):
    gradle = Path(env["GRADLE_USER_HOME"])
    require(gradle.resolve(strict=True) == gradle and not any(gradle.iterdir()))
    require(not os.path.lexists(Path(env["HOME"]) / ".gradle"))
    require(not os.path.lexists(project.parent / "guard/invoked"))
    for name in (*WRAPPERS, ".gradle", "androidApp/build", "build"):
        require(not os.path.lexists(project / name))


def isolate(project, env):
    # Only the disposable clone loses its wrappers. Keep wrapper properties
    # because they are part of the strict import's tracked Gradle inputs.
    for name in WRAPPERS:
        path = project / name
        require(regular(path))
        path.unlink()
    Path(env["GRADLE_USER_HOME"]).mkdir(mode=0o700)
    guard = project.parent / "guard"
    guard.mkdir(mode=0o700)
    for name in ("gradle", "gradle.bat", "gradlew", "gradlew.bat"):
        tool = guard / name
        tool.write_text('#!/bin/sh\n: > "${0%/*}/invoked"\nexit 127\n')
        tool.chmod(0o700)
    env["PATH"] = str(guard) + os.pathsep + env["PATH"]
    check_isolated(project, env)


def load_lint(engine):
    # CI verifies the engine revision before invoking the adapter.
    source = engine / "tests/homesafe_lint.py"
    require(engine.is_absolute() and source.is_file() and not source.is_symlink())
    spec = importlib.util.spec_from_file_location("homesafe_lint", source)
    lint = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lint)
    return lint


def checkout(source, scratch):
    folder = scratch / "locked"
    home, tmp, root = folder / "home", folder / "tmp", folder / "app"
    for path in (folder, home, tmp):
        path.mkdir()
    env = {key: os.environ[key] for key in ("PATH", "JAVA_HOME", "ANDROID_HOME", "RUNNER_OS",
           "TANDOOR_HEAP", "TANDOOR_THREADS", "TANDOOR_CMDLINE_TOOLS") if key in os.environ}
    env.update(HOME=str(home), TMPDIR=str(tmp), GRADLE_USER_HOME=str(folder / "gradle"),
               JAVA_TOOL_OPTIONS=f'-Duser.home="{home}" -Djava.io.tmpdir="{tmp}"',
               TANDOOR_STRICT_IMPORT="1", TANDOOR_CACHE="off", TANDOOR_STORE=str(folder / "store"))
    run(source, env, "git", "clone", "--quiet", "--no-local", "--no-tags", "--depth=1",
        "--", str(source), str(root))
    require(not os.path.lexists(root / ".tandoor"))
    return root, env


def evidence(project, report, lint):
    """Require every module's XML with located findings, and count what the baseline filtered.

    The document Greenlight imports drops the baseline's own entries, so count the original files."""
    paths = lint.lint_paths(project, report, {":" + name for name in tandoor_greenlight.MODULES})
    require(all(regular(path) for path in paths))
    counts = {"modules": len(paths), "active": 0, "baseline_errors": 0,
              "baseline_warnings": 0, "baseline_hints": 0}
    for key, count in lint.findings(project, paths).items():
        counts[f"baseline_{key[2]}s" if key[0] == "LintBaseline" else "active"] += count
    return counts


def seed_downloads(source, project, env, downloads):
    # Never run the tools with a shared store. Restore only the content
    # validated against the committed lock.
    require(downloads.is_absolute() and downloads.resolve() == downloads)
    for root in (source, project.parent):
        require(not downloads.is_relative_to(root) and not root.is_relative_to(downloads))
    store = Path(env["TANDOOR_STORE"])
    require(store == project.parent / "store" and store.parent.resolve(strict=True) == store.parent)
    store.mkdir(mode=0o700)
    count = tandoor_downloads.seed(project / "tandoor.lock", downloads, store / "files")
    require(type(count) is int and count >= 0)
    return count


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--downloads", type=Path, help="read-only restored downloads outside the checkout")
    parser.add_argument("--outputs", type=Path, help="what main compiled, restored outside the checkout")
    args = parser.parse_args(argv)
    stage = "setup"
    try:
        source = Path.cwd()
        require(re.fullmatch("[0-9a-f]{40}", args.sha))
        lint = load_lint(args.engine)
        with TemporaryDirectory(dir=os.environ["TMPDIR"]) as tmp:
            scratch = Path(tmp).resolve()
            require(not scratch.is_relative_to(source))
            stage = "committed inputs"
            project, env = checkout(source, scratch)
            original = snapshot(source, env, args.sha)
            stage = "services staging"
            mode = stage_services(source, project)
            require(mode == classify(source))
            effective = snapshot(project, env, args.sha)
            # An unmatched client remains solely in the source checkout.
            expected = dict(original)
            if mode != "debug":
                expected.pop(SERVICES, None)
            require(effective == expected)

            stage = "Gradle isolation"
            isolate(project, env)

            if args.downloads is not None:
                stage = "download verification"
                seeded = seed_downloads(source, project, env, args.downloads)

            if args.outputs is not None:
                stage = "output reuse"
                tandoor_outputs.transfer(args.outputs, Path(env["TANDOOR_STORE"]) / "actions")
                env["TANDOOR_CACHE"] = "on"

            stage = "locked debug lint"
            raw = run(project, env, "tandoor", "lint", ":androidApp", "--variant", "debug",
                             "--locked", "--once", "--json", capture=True)
            report = json.loads(raw, object_pairs_hook=unique_fields)

            def unchanged():
                require(original == snapshot(source, env, args.sha))
                require(effective == snapshot(project, env, args.sha, isolated=True))

            def reports():
                return {name: digest(project / ".tandoor/debug" / name / "lint/results.xml")
                        for name in tandoor_greenlight.MODULES}

            stage = "input preservation"
            unchanged()
            stage = "native findings and baseline accounting"
            files = reports()
            counts = evidence(project, report, lint)
            stage = "Greenlight import"
            merged = tandoor_greenlight.collect(project, report)
            require(reports() == files)
            tandoor_greenlight.gate_report(project, merged, env=env, quiet=True)
            stage = "post-Greenlight preservation"
            unchanged()
            require(reports() == files)
    except Exception:
        # Never forward a diagnostic, module path, fixture, config or raw XML.
        print(f"Nightly native lint failed during {stage}", file=sys.stderr)
        return 1
    if args.downloads is not None:
        print("Verified cached downloads:", seeded, file=sys.stderr)
    print(json.dumps(counts, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
