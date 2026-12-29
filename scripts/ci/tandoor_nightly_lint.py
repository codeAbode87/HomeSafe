"""Gate locked debug lint in Greenlight, requiring exact Gradle parity unless --native-only."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

from scripts.ci import tandoor_downloads, tandoor_lint_parity as parity
from scripts.ci.tandoor_services_locked import stage_locked
from scripts.ci.tandoor_services_mode import classify


SERVICES = "androidApp/google-services.json"
WRAPPERS = ("gradlew", "gradlew.bat", "gradle/wrapper/gradle-wrapper.jar")
OVERLAY = {"tandoor.lock", "androidApp/tandoor.xdl"}


def require(condition):
    if not condition:
        raise ValueError


def digest(path):
    require(parity.regular(path))
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def snapshot(root, env, sha, *, overlay=False, standalone=False):
    """Allow only validated debug overlay changes and deliberate wrapper removal."""
    def git(*args):
        return parity.run(root, env, "git", *args, capture=True)

    require(git("rev-parse", "HEAD").strip() == sha.encode())
    exclusions = [f":(exclude){name}" for name in OVERLAY] if overlay else []
    if standalone:
        exclusions.extend(f":(exclude){name}" for name in WRAPPERS)
        check_standalone(root, env)
    git("diff", "--quiet", sha, "--", ".", *exclusions)
    paths = (*parity.PROTECTED, "*.xdl", "**/tandoor.lock")
    require(not git("ls-files", "--others", "-z", "--", *paths))
    tracked = set(os.fsdecode(git("ls-files", "-z", "--", *paths)).split("\0")) - {""}
    require(tracked.issuperset(parity.PROTECTED) and tracked.issuperset(OVERLAY))
    for name in ("local.properties", "local.credentials.properties", "keystore.properties", "androidApp/keystore"):
        require(not os.path.lexists(root / name))
    result = {name: digest(root / name) for name in tracked}
    if classify(root) != "absent":
        result[SERVICES] = digest(root / SERVICES)
    return result


def check_standalone(project, env):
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
        require(parity.regular(path))
        path.unlink()
    Path(env["GRADLE_USER_HOME"]).mkdir(mode=0o700)
    guard = project.parent / "guard"
    guard.mkdir(mode=0o700)
    for name in ("gradle", "gradle.bat", "gradlew", "gradlew.bat"):
        tool = guard / name
        tool.write_text('#!/bin/sh\n: > "${0%/*}/invoked"\nexit 127\n')
        tool.chmod(0o700)
    env["PATH"] = str(guard) + os.pathsep + env["PATH"]
    check_standalone(project, env)


def seed_downloads(source, project, env, downloads):
    # Never run the tools with a shared store. Restore only the content
    # validated against the effective lock, including any debug overlay.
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
    parser.add_argument("--native-only", action="store_true", help="validate native reports without a Gradle run")
    parser.add_argument("--downloads", type=Path, help="read-only restored downloads outside the checkout")
    args = parser.parse_args(argv)
    stage = "setup"
    try:
        source = Path.cwd()
        require(re.fullmatch("[0-9a-f]{40}", args.sha))
        lint = parity.load_lint(args.engine)
        with TemporaryDirectory(dir=os.environ["TMPDIR"]) as tmp:
            scratch = Path(tmp).resolve()
            require(not scratch.is_relative_to(source))
            stage = "committed inputs"
            project, env = parity.checkout(source, scratch, "locked", args.sha)
            original = snapshot(source, env, args.sha)
            reference = None if args.native_only else digest(source / parity.REFERENCE)
            stage = "debug model staging"
            mode = stage_locked(source, project)
            require(mode == classify(source))
            overlay = mode == "debug"
            effective = snapshot(project, env, args.sha, overlay=overlay)
            # An unmatched client remains solely in the source checkout. The
            # pinned overlay validates both model digests before any writes.
            expected = dict(original)
            if overlay:
                for name in OVERLAY:
                    require(effective[name] != original[name])
                    expected[name] = effective[name]
            else:
                expected.pop(SERVICES, None)
            require(effective == expected)

            if args.native_only:
                stage = "Gradle isolation"
                isolate(project, env)

            if args.downloads is not None:
                stage = "download verification"
                seeded = seed_downloads(source, project, env, args.downloads)

            stage = "locked debug lint"
            raw = parity.run(project, env, "tandoor", "lint", ":androidApp", "--variant", "debug",
                             "--locked", "--once", "--json", capture=True)
            report = json.loads(raw, object_pairs_hook=parity.unique_fields)

            def unchanged():
                require(original == snapshot(source, env, args.sha))
                if not args.native_only:
                    require(reference == digest(source / parity.REFERENCE))
                require(effective == snapshot(project, env, args.sha, overlay=overlay, standalone=args.native_only))

            def reports():
                return {name: digest(project / ".tandoor/debug" / name / "lint/results.xml")
                        for name in parity.tandoor_greenlight.MODULES}

            stage = "input preservation"
            unchanged()
            stage = "native findings and baseline accounting"
            evidence = reports()
            if args.native_only:
                _, counts = parity.native_evidence(project, report, lint)
                counts["mode"] = "native-only"
            else:
                stage = "finding and baseline comparison"
                counts = parity.compare(source, project, report, lint)
            stage = "Greenlight import"
            merged = parity.tandoor_greenlight.collect(project, report)
            require(reports() == evidence)
            parity.tandoor_greenlight.gate_report(project, merged, env=env, quiet=True)
            stage = "post-Greenlight preservation"
            unchanged()
            require(reports() == evidence)
    except Exception:
        # Never forward a diagnostic, module path, fixture, config or raw XML.
        label = "native lint" if args.native_only else "lint comparison"
        print(f"Nightly {label} failed during {stage}", file=sys.stderr)
        return 1
    if args.downloads is not None:
        print("Verified cached downloads:", seeded, file=sys.stderr)
    print(json.dumps(counts, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
