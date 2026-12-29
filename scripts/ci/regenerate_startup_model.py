"""Generate reviewed benchmarkRelease model files outside both clean checkouts.

Run from HomeSafe with JAVA_HOME and ANDROID_HOME set. Build the pinned
Tandoor release executable first. Review the resulting directory against
ci/benchmarkRelease before proposing any replacement.
"""
import argparse
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile

if __package__:
    from . import tandoor_startup as startup, tandoor_startup_overlay as overlay
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        import tandoor_startup as startup
        import tandoor_startup_overlay as overlay
    finally:
        sys.path.pop(0)


OUTPUTS = {"manifest.json", "tandoor.lock.snapshot", "tandoor.xdl.snapshot",
           "androidApp/tandoor.xdl.snapshot", "baselineprofile/tandoor.xdl.snapshot"}


def clean(root, sha):
    env = {"PATH": os.environ["PATH"], "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
           "GIT_OPTIONAL_LOCKS": "0"}
    startup.require(re.fullmatch("[0-9a-f]{40}", sha) and root.resolve(strict=True) == root)
    startup.require(startup.git(root, env, "rev-parse", "--show-toplevel") == os.fsencode(root))
    startup.require(startup.git(root, env, "rev-parse", "HEAD") == sha.encode())
    startup.require(not startup.git(root, env, "status", "--porcelain", "--untracked-files=all"))


def regenerate(source, engine, head, output):
    with startup.stage("model", "checkouts"):
        clean(source, head)
        clean(engine, overlay.ENGINE_SHA)
        startup.require(output.parent.resolve(strict=True) == output.parent and not os.path.lexists(output))
        startup.require(not any(output.is_relative_to(root) for root in (source, engine)))
        binary = engine / "engine/target/release/tandoor"
        startup.require(binary.resolve(strict=True) == binary and binary.is_file() and os.access(binary, os.X_OK))
        driver = startup.load_driver(engine)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work = Path(tmp)
        project = work / "project"
        with startup.stage("model", "fixture"):
            settings = {k: os.environ[k] for k in ("PATH", "JAVA_HOME", "ANDROID_HOME", "TANDOOR_CMDLINE_TOOLS")
                        if k in os.environ}
            settings["PATH"] = str(binary.parent) + os.pathsep + settings["PATH"]
            env = driver.environment(work, settings)
            startup.require(env.get("TANDOOR_STRICT_IMPORT") == "1")
            startup.require(shutil.which("tandoor", path=env["PATH"]) == str(binary))
            driver.checkout(source, project, env, None)
            startup.require(startup.git(project, env, "rev-parse", "HEAD") == head.encode())
            fixture = driver.prepare(project)
            startup.require(fixture and set(fixture) == set(driver.FIELDS.values()))
        with startup.stage("model", "strict import"):
            lock = driver.import_check(project, env, fixture)
            startup.require(driver.local_fields(project, fixture) == fixture)
            captured = startup.snapshot.imported(project, lock, fixture)
            files = overlay.encode(project, env, captured)
            startup.require(set(files) == OUTPUTS and all(files.values()))
            startup.require(all(value and value.encode() not in data
                                for value in fixture.values() for data in files.values()))
        with startup.stage("model", "export"):
            clean(source, head)
            clean(engine, overlay.ENGINE_SHA)
            startup.require(startup.git(project, env, "rev-parse", "HEAD") == head.encode())
            stage = work / "output"
            stage.mkdir(mode=0o700)
            for name in sorted(OUTPUTS):
                target = stage / name
                target.parent.mkdir(mode=0o700, exist_ok=True)
                with target.open("xb") as stream:
                    os.fchmod(stream.fileno(), 0o600)
                    startup.require(stream.write(files[name]) == len(files[name]))
                startup.require(target.read_bytes() == files[name])
            startup.require(not os.path.lexists(output))
            stage.rename(output)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--engine", type=Path, required=True, help=f"clean Tandoor checkout at {overlay.ENGINE_SHA}")
    parser.add_argument("--head", required=True, help="full commit ID of the clean HomeSafe checkout")
    parser.add_argument("--output", type=Path, required=True, help="new absolute directory outside both repositories")
    args = parser.parse_args(argv)
    try:
        with startup.private_logs():
            regenerate(Path.cwd(), args.engine, args.head, args.output)
    except Exception as error:
        label = str(error) if isinstance(error, startup.StageError) else "setup"
        print(f"Startup model generation failed ({label})", file=sys.stderr)
        return 1
    print(f"Generated {len(OUTPUTS)} files for review against {overlay.ROOT}. Both checkouts are unchanged.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
