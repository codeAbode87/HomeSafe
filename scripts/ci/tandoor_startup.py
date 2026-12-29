"""Build a private pair of benchmarkRelease APKs for the existing cold-launch gate.

Each revision supplies its own locked model. An isolated Gradle import qualifies
a base predating the overlay or rechecks a base with an older engine pin.
"""
import argparse
from contextlib import contextmanager, redirect_stderr, redirect_stdout
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

if __package__:
    from .tandoor_benchmark_native import inventory
    from . import tandoor_startup_overlay as overlay
    from . import tandoor_release as release
    from . import tandoor_startup_model as model, tandoor_startup_snapshot as snapshot
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        from tandoor_benchmark_native import inventory
        import tandoor_startup_overlay as overlay
        import tandoor_release as release
        import tandoor_startup_model as model
        import tandoor_startup_snapshot as snapshot
    finally:
        sys.path.pop(0)


def require(condition):
    if not condition:
        raise ValueError("Invalid startup build evidence")


def load_driver(engine):
    tests = engine / "engine/tests"
    sys.path.insert(0, str(tests))
    try:
        import homesafe_benchmark as driver
        require(Path(driver.__file__).resolve(strict=True) == tests / "homesafe_benchmark.py")
        return driver
    finally:
        sys.path.pop(0)


def git(root, env, *args):
    return subprocess.run(["git", *args], cwd=root, env=env, check=True, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout.strip()


def digest(apk):
    require(apk.is_file() and apk.resolve(strict=True) == apk and apk.stat().st_size)
    with apk.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


class StageError(Exception):
    """Only fixed labels, never a tool's output or exception text."""


@contextmanager
def stage(side, name):
    try:
        yield
    except overlay.EngineMismatch:
        raise StageError(f"{side}: engine upgrade changed the committed model") from None
    except Exception as error:
        labels = release.model_failure(error)
        detail = "" if labels == ["model.blocked"] else f" [{', '.join(labels)}]"
        raise StageError(f"{side}: {name}{detail}") from None


WRAPPERS = ("gradlew", "gradlew.bat", "gradle/wrapper/gradle-wrapper.jar")


def check_isolation(project, env):
    home = Path(env["GRADLE_USER_HOME"])
    require(home.resolve(strict=True) == home and not any(home.iterdir()))
    require(not os.path.lexists(Path(env["HOME"]) / ".gradle"))
    require(not os.path.lexists(project.parent / "guard/invoked"))
    for name in (*WRAPPERS, ".gradle", ".tandoor/gradle.json", ".tandoor/import-pending"):
        require(not os.path.lexists(project / name))


def isolate(project, env):
    # Keep wrapper properties in place for the import stamp. Neither the
    # Gradle distribution nor any user state from a base import can be used.
    work = project.parent
    for name in WRAPPERS:
        path = project / name
        require(path.resolve(strict=True) == path and path.is_file())
        path.unlink()
    guard = work / "guard"
    home = work / "home"
    gradle = work / "gradle-home"
    for directory in (guard, home, gradle):
        directory.mkdir(mode=0o700)
    for name in ("gradle", "gradle.bat", "gradlew", "gradlew.bat"):
        tool = guard / name
        tool.write_text('#!/bin/sh\n: > "${0%/*}/invoked"\nexit 127\n')
        tool.chmod(0o700)
    isolated = dict(env, PATH=str(guard) + os.pathsep + env["PATH"], HOME=str(home),
                    GRADLE_USER_HOME=str(gradle), JAVA_TOOL_OPTIONS=f'-Duser.home="{home}"')
    check_isolation(project, isolated)
    return isolated


def historical_base(source, env, base):
    if git(source, env, "--no-replace-objects", "ls-tree", "-z", base, "--", overlay.ROOT):
        return False
    require(git(source, env, "rev-parse", "--is-shallow-repository") == b"false")
    require(not git(source, env, "--no-replace-objects", "rev-list", "--full-history",
                    "-1", base, "--", overlay.ROOT))
    return True


def build_one(driver, source, sha, work, env, dest, side, *, historical, base_fixture):
    with stage(side, "checkout"):
        # The pinned checkout helper clones HEAD and removes only the tracked
        # debug model. Select the commit in a separate clone before calling it.
        revision = work / "revision"
        project = work / "project"
        git(source, env, "clone", "--quiet", "--shared", "--no-checkout", "--", str(source), str(revision))
        git(revision, env, "checkout", "--quiet", "--detach", sha)
        driver.checkout(revision, project, env, None)
        require(git(project, env, "rev-parse", "HEAD") == sha.encode())
    with stage(side, "fixture"):
        # prepare validates the pinned fake login and public debug keystore.
        fixture = driver.prepare(project)
        require(fixture and (side == "base" or fixture == base_fixture))

    def import_base():
        require(side == "base" and env.get("TANDOOR_STRICT_IMPORT") == "1")
        imported = work / "import"
        driver.checkout(revision, imported, env, None)
        require(git(imported, env, "rev-parse", "HEAD") == sha.encode())
        require(driver.prepare(imported) == fixture)
        lock = driver.import_check(imported, env, fixture)
        require(git(imported, env, "rev-parse", "HEAD") == sha.encode())
        return snapshot.imported(imported, lock, fixture)

    if historical:
        with stage(side, "historical import and check"):
            saved = import_base()
    else:
        with stage(side, "committed model"):
            if side == "base":
                saved = overlay.load(project, env, fixture, base=True, reimport=import_base)
            else:
                saved = overlay.load(project, env, fixture)
    with stage(side, "model restore and check"):
        lock = snapshot.restore(project, saved, fixture, driver)
        env = isolate(project, env)
    with stage(side, "locked build"):
        tracked = project / "tandoor.lock"
        require(env.get("TANDOOR_STRICT_IMPORT") == "1")
        require(lock and tracked.resolve(strict=True) == tracked and tracked.read_bytes() == lock)
        report = driver.tandoor(project, env, "build", "benchmarkRelease", ":androidApp", "--once", "--locked")
        check_isolation(project, env)
        require(snapshot.capture(project, lock, fixture) == saved)
        apk = project / ".tandoor/benchmarkRelease/androidApp/androidApp-benchmarkRelease.apk"
        require(report.get("signed") is True and project / report["apk"] == apk)
        before = digest(apk)
    with stage(side, "APK inspection"):
        # Inspect each build independently. A PR may legitimately change native
        # library hashes, R8 classes and resources between the two revisions.
        driver.inspect(apk, apk.parent, env, fixture)
        require(inventory(apk))
        require(git(project, env, "rev-parse", "HEAD") == sha.encode())
    with stage(side, "staging"):
        with apk.open("rb") as src, dest.open("xb") as out:
            shutil.copyfileobj(src, out)
        require(digest(dest) == before == digest(apk))
    return fixture, before


def build_pair(source, engine, base, head):
    require(all(re.fullmatch("[0-9a-f]{40}", sha) for sha in (base, head)) and base != head)
    require(source.resolve(strict=True) == source and engine.resolve(strict=True) == engine)
    binary = engine / "engine/target/release/tandoor"
    require(binary.resolve(strict=True) == binary and binary.is_file() and os.access(binary, os.X_OK))
    require(git(engine, {"PATH": os.environ["PATH"]}, "rev-parse", "HEAD") == overlay.ENGINE_SHA.encode())
    driver = load_driver(engine)
    build = source / "build"
    build.mkdir(mode=0o700, exist_ok=True)
    require(build.resolve(strict=True) == build)
    output = build / "startup-perf"
    require(not os.path.lexists(output))
    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory(dir=build) as stage:
        work = Path(tmp).resolve()
        require(not work.is_relative_to(source))
        # A single private store, no inherited Gradle credentials or override
        # flags. Only a validated model can cross the checkout boundary.
        settings = {k: os.environ[k] for k in ("PATH", "JAVA_HOME", "ANDROID_HOME", "TANDOOR_CMDLINE_TOOLS")
                    if k in os.environ}
        settings["PATH"] = str(binary.parent) + os.pathsep + settings["PATH"]
        env = driver.environment(work, settings)
        require(env.get("TANDOOR_STRICT_IMPORT") == "1")
        require(shutil.which("tandoor", path=env["PATH"]) == str(binary))
        require(git(source, env, "rev-parse", "HEAD") == head.encode())
        git(source, env, "merge-base", "--is-ancestor", base, head)
        require(git(source, env, "--no-replace-objects", "ls-tree", "-z", head, "--", overlay.ROOT))
        historical = historical_base(source, env, base)
        expected = {}
        base_fixture = None
        for side, sha in (("base", base), ("head", head)):
            with tempfile.TemporaryDirectory(dir=work) as directory:
                dest = Path(stage) / f"{side}.apk"
                fixture, expected[dest] = build_one(
                    driver, source, sha, Path(directory), env, dest, side,
                    historical=historical and side == "base", base_fixture=base_fixture)
                if side == "base":
                    base_fixture = fixture
        require(git(source, env, "rev-parse", "HEAD") == head.encode())
        require(set(Path(stage).iterdir()) == set(expected))
        require(all(digest(path) == value for path, value in expected.items()))
        require(build.resolve(strict=True) == build and not os.path.lexists(output))
        Path(stage).rename(output)
    return historical


@contextmanager
def private_logs():
    # Python redirection alone misses child processes inheriting descriptors.
    with open(os.devnull, "w") as sink, redirect_stdout(sink), redirect_stderr(sink):
        stdout, stderr = os.dup(1), os.dup(2)
        try:
            os.dup2(sink.fileno(), 1)
            os.dup2(sink.fileno(), 2)
            yield
        finally:
            os.dup2(stdout, 1)
            os.dup2(stderr, 2)
            os.close(stdout)
            os.close(stderr)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", required=True)
    args = parser.parse_args(argv)
    try:
        with private_logs():
            historical = build_pair(Path.cwd(), args.engine, args.base, args.head)
    except Exception as error:
        context = str(error) if isinstance(error, StageError) else "pair setup or validation"
        print(f"Tandoor startup APK pair verification failed ({context})", file=sys.stderr)
        return 1
    print("Imported the historical base model" if historical else "Restored both committed benchmark models")
    print("Verified both locked benchmarkRelease APKs for cold-launch comparison")
    return 0


if __name__ == "__main__":
    sys.exit(main())
