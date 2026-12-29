"""Compare one locked debug lint run with Gradle and gate that same run in Greenlight."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

from scripts.ci import tandoor_lint_parity as parity
from scripts.ci.tandoor_services_locked import stage_locked
from scripts.ci.tandoor_services_mode import classify


SERVICES = "androidApp/google-services.json"
OVERLAY = {"tandoor.lock", "androidApp/tandoor.xdl"}


def require(condition):
    if not condition:
        raise ValueError


def digest(path):
    require(parity.regular(path))
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def snapshot(root, env, sha, *, overlay=False):
    """Only the validated debug overlay may differ from committed tracked inputs."""
    def git(*args):
        return parity.run(root, env, "git", *args, capture=True)

    require(git("rev-parse", "HEAD").strip() == sha.encode())
    exclusions = [f":(exclude){name}" for name in OVERLAY] if overlay else []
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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--sha", required=True)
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
            reference = digest(source / parity.REFERENCE)
            stage = "debug model staging"
            mode = stage_locked(source, project)
            require(mode == classify(source))
            overlay = mode == "debug"
            effective = snapshot(project, env, args.sha, overlay=overlay)
            # An unmatched client remains solely in Gradle's checkout. The
            # pinned overlay validates both model digests before any writes.
            expected = dict(original)
            if overlay:
                for name in OVERLAY:
                    require(effective[name] != original[name])
                    expected[name] = effective[name]
            else:
                expected.pop(SERVICES, None)
            require(effective == expected)

            stage = "locked debug lint"
            raw = parity.run(project, env, "tandoor", "lint", ":androidApp", "--variant", "debug",
                             "--locked", "--once", "--json", capture=True)
            report = json.loads(raw, object_pairs_hook=parity.unique_fields)

            def unchanged():
                require(original == snapshot(source, env, args.sha))
                require(reference == digest(source / parity.REFERENCE))
                require(effective == snapshot(project, env, args.sha, overlay=overlay))

            def reports():
                return {name: digest(project / ".tandoor/debug" / name / "lint/results.xml")
                        for name in parity.tandoor_greenlight.MODULES}

            stage = "input preservation"
            unchanged()
            stage = "finding and baseline comparison"
            evidence = reports()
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
        print(f"Nightly lint comparison failed during {stage}", file=sys.stderr)
        return 1
    print(json.dumps(counts, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
