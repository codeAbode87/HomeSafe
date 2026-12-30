"""Build and check one benchmarkRelease APK. The same code makes the APKs the cold-launch job builds (tandoor_startup.py)
and the one main saves for it (tandoor_outputs_check.py), so both are the same build.

This file is part of the key of a saved APK (tandoor_startup_key.py): a change here makes every saved APK stale. Keep
out of it what can't change an APK.
"""
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

if __package__:
    from .tandoor_benchmark_native import inventory
    from .tandoor_startup_inputs import prune
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        from tandoor_benchmark_native import inventory
        from tandoor_startup_inputs import prune
    finally:
        sys.path.pop(0)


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


def environment(driver, work, engine):
    """The one set of settings. Its private store may hold only the actions/ entries a caller put there, before or after."""
    # No inherited Gradle credentials or flags.
    settings = {name: os.environ[name] for name in ("PATH", "JAVA_HOME", "ANDROID_HOME") if name in os.environ}
    settings.update(PATH=str(engine / "engine/target/release") + os.pathsep + settings["PATH"], TANDOOR_CMDLINE_TOOLS="24.0")
    env = driver.environment(work, settings)
    # The driver's 2 threads and 3g suit any machine. Hosted runners have four cores and
    # 16 GB, and paired hosted builds took 17 to 18 % less time with these, for the same bytes.
    # With the cache on, a second build in this store can reuse the steps of the first.
    env.update(TANDOOR_THREADS="4", TANDOOR_HEAP="6g", TANDOOR_CACHE="on")
    require(env.get("TANDOOR_STRICT_IMPORT") == "1" and Path(env["TANDOOR_STORE"]) == work / "store")
    store = work / "store"
    if os.path.lexists(store):
        require(store.is_dir() and not store.is_symlink() and {path.name for path in store.iterdir()} <= {"actions"})
    return env
