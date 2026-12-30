"""Build a private pair of benchmarkRelease APKs for the existing cold-launch gate.

Each revision builds from its own tracked Tandoor model with the lock enforced.
The base may instead be the APK that main's run built and checked as its own
head, when ci.yml restored one for the same inputs, engine and builder. When
both revisions have the same inputs and there is no such APK, the head's is both.
A pull request may start from the outputs main compiled. main never does: its run
clears a release.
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
import time

if __package__:
    from .tandoor_benchmark_native import inventory
    from .tandoor_outputs import transfer
    from .tandoor_startup_inputs import fingerprint, prune
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        from tandoor_benchmark_native import inventory
        from tandoor_outputs import transfer
        from tandoor_startup_inputs import fingerprint, prune
    finally:
        sys.path.pop(0)


ENGINE_SHA = (Path(__file__).resolve().parents[2] / "tandoor.version").read_text().strip()
# Bases from before the tracked model held benchmarkRelease keep that model here.
OVERLAY = "ci/benchmarkRelease"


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
    except Exception as error:
        # The pinned driver summarizes errors and failed steps as counters.
        # Emit only known labels, even if the driver's format changes.
        if name == "locked build" and error.args and isinstance(error.args[0], str):
            detail = error.args[0]
            if detail.startswith("build: no valid JSON report"):
                name += " (missing or invalid report)"
            elif detail.startswith("build: gaps="):
                labels = [label for label in ("repository", "dependency", "lock", "ksp", "kotlin",
                                              "java", "resources", "dex", "r8", "package", "sign")
                          if f"'{label}': " in detail]
                name += " (" + (", ".join(labels) or "engine error") + ")"
        raise StageError(f"{side}: {name}") from None


WRAPPERS = ("gradlew", "gradlew.bat", "gradle/wrapper/gradle-wrapper.jar")


def check_isolation(project, env):
    home = Path(env["GRADLE_USER_HOME"])
    require(home.resolve(strict=True) == home and not any(home.iterdir()))
    require(not os.path.lexists(Path(env["HOME"]) / ".gradle"))
    require(not os.path.lexists(project.parent / "guard/invoked"))
    for name in (*WRAPPERS, ".gradle", ".tandoor/gradle.json"):
        require(not os.path.lexists(project / name))


def isolate(project, env):
    # Keep wrapper properties in place for an older base's import stamp.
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


def model(project):
    files = {path: path.read_bytes() for path in (project / "tandoor.lock", *project.rglob("tandoor.xdl"))}
    require(not any(path.is_symlink() for path in files))
    return files


def use_benchmark_model(project):
    for name in ("tandoor.xdl", "androidApp/tandoor.xdl", "baselineprofile/tandoor.xdl", "tandoor.lock"):
        if (project / OVERLAY).is_dir():
            shutil.copyfile(project / OVERLAY / f"{name}.snapshot", project / name)
    require(b"benchmarkRelease: {" in (project / "androidApp/tandoor.xdl").read_bytes())
    return model(project)


def build_one(driver, source, sha, work, env, dest, side, other_fixture, known, saved=None):
    project = work / "project"
    with stage(side, "checkout"):
        git(source, env, "clone", "--quiet", "--shared", "--no-checkout", "--", str(source), str(project))
        git(project, env, "checkout", "--quiet", "--detach", sha)
        require(git(project, env, "rev-parse", "HEAD") == sha.encode())
    with stage(side, "fixture"):
        # prepare validates the pinned fake login and public debug keystore.
        fixture = driver.prepare(project)
        require(fixture and other_fixture in (None, fixture))
        with (project / "local.properties").open("x") as out:
            out.writelines(f"{name}={value}\n" for name, value in fixture.items())
    with stage(side, "benchmark model"):
        tracked = use_benchmark_model(project)
        env = isolate(project, env)
        if known:
            # Nothing outside the fingerprint may reach the build.
            prune(project)
    if saved is not None:
        # Main's run, or this one for the head, inspected this APK with its R8 reports.
        with stage(side, "saved APK"):
            before = digest(saved)
            require(inventory(saved))
            with saved.open("rb") as src, dest.open("xb") as out:
                shutil.copyfileobj(src, out)
            require(digest(dest) == before == digest(saved))
        return fixture, before
    with stage(side, "locked build"):
        require(env.get("TANDOOR_STRICT_IMPORT") == "1")
        report = driver.tandoor(project, env, "build", "benchmarkRelease", ":androidApp", "--once", "--locked")
        check_isolation(project, env)
        require(model(project) == tracked)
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


def build_pair(source, engine, base, head, saved=None, outputs=None):
    require(all(re.fullmatch("[0-9a-f]{40}", sha) for sha in (base, head)) and base != head)
    require(source.resolve(strict=True) == source and engine.resolve(strict=True) == engine)
    binary = engine / "engine/target/release/tandoor"
    require(binary.resolve(strict=True) == binary and binary.is_file() and os.access(binary, os.X_OK))
    require(git(engine, {"PATH": os.environ["PATH"]}, "rev-parse", "HEAD") == ENGINE_SHA.encode())
    driver = load_driver(engine)
    build = source / "build"
    build.mkdir(mode=0o700, exist_ok=True)
    require(build.resolve(strict=True) == build)
    output = build / "startup-perf"
    require(not os.path.lexists(output))
    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory(dir=build) as stage:
        work = Path(tmp).resolve()
        require(not work.is_relative_to(source))
        # A single private store, and no inherited Gradle credentials or flags.
        settings = {k: os.environ[k] for k in ("PATH", "JAVA_HOME", "ANDROID_HOME", "TANDOOR_CMDLINE_TOOLS")
                    if k in os.environ}
        settings["PATH"] = str(binary.parent) + os.pathsep + settings["PATH"]
        env = driver.environment(work, settings)
        # The driver's 2 threads and 3g suit any machine. Hosted runners have four cores and
        # 16 GB, and paired hosted builds took 17 to 18 % less time with these, for the same bytes.
        env.update(TANDOOR_THREADS="4", TANDOOR_HEAP="6g")
        if outputs is not None:
            transfer(outputs, Path(env["TANDOOR_STORE"]) / "actions")
            env["TANDOOR_CACHE"] = "on"
        require(env.get("TANDOOR_STRICT_IMPORT") == "1")
        require(shutil.which("tandoor", path=env["PATH"]) == str(binary))
        require(git(source, env, "rev-parse", "HEAD") == head.encode())
        git(source, env, "merge-base", "--is-ancestor", base, head)
        inputs = {side: fingerprint(source, sha) for side, sha in (("base", base), ("head", head))}
        sides = [("base", base), ("head", head)]
        origin = {"base": "saved by main" if saved else "", "head": ""}
        if saved is None and inputs["head"] is not None and inputs["base"] == inputs["head"]:
            # One build is both: the base is still checked out and validated.
            sides.reverse()
            saved = Path(stage) / "head.apk"
            origin["base"] = "the head's, built from the same inputs"
        expected = {}
        fixture = None
        for side, sha in sides:
            started = time.monotonic()
            with tempfile.TemporaryDirectory(dir=work) as directory:
                dest = Path(stage) / f"{side}.apk"
                fixture, expected[dest] = build_one(
                    driver, source, sha, Path(directory), env, dest, side, fixture,
                    inputs[side] is not None, saved if side == "base" else None)
            origin[side] = origin[side] or f"built here in {time.monotonic() - started:.0f} s"
        require(git(source, env, "rev-parse", "HEAD") == head.encode())
        require(set(Path(stage).iterdir()) == set(expected))
        require(all(digest(path) == value for path, value in expected.items()))
        require(build.resolve(strict=True) == build and not os.path.lexists(output))
        Path(stage).rename(output)
    return origin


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
    parser.add_argument("--saved-base", type=Path, help="use this APK as the base if the file exists")
    parser.add_argument("--outputs", type=Path, help="start from what main compiled")
    args = parser.parse_args(argv)
    saved = args.saved_base if args.saved_base and os.path.lexists(args.saved_base) else None
    try:
        with private_logs():
            origin = build_pair(Path.cwd(), args.engine, args.base, args.head, saved, args.outputs)
    except Exception as error:
        context = str(error) if isinstance(error, StageError) else "pair setup or validation"
        print(f"Tandoor startup APK pair verification failed ({context})", file=sys.stderr)
        return 1
    print("Verified both locked benchmarkRelease APKs for cold-launch comparison "
          f"(base {origin['base']}; head {origin['head']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
