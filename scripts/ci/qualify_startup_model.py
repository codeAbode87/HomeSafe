"""Match the tracked benchmark model to independent imports before and after a Kotlin edit."""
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


GREETING = "shared/src/commonMain/kotlin/com/meticulouscreations/homesafe/Greeting.kt"
METHOD = b"    fun greet(): String = sayHello(platform.name)\n"


def edit(source, work, head, env):
    revision = work / "revision"
    startup.git(source, env, "clone", "--quiet", "--no-local", "--no-tags", "--depth=1", "--",
                str(source), str(revision))
    startup.require(startup.git(revision, env, "rev-parse", "HEAD") == head.encode())
    path = revision / GREETING
    startup.require(path.resolve(strict=True) == path and path.is_file() and path.stat().st_nlink == 1)
    data = path.read_bytes()
    startup.require(data.splitlines(keepends=True).count(METHOD) == 1)
    changed = data.replace(METHOD, METHOD[:-1] + b' + " updated"\n')
    path.write_bytes(changed)
    startup.git(revision, env, "-c", "user.name=Startup fixture", "-c", "user.email=startup@example.invalid",
                "commit", "--quiet", "-m", "Exercise benchmark model reuse", "--", GREETING)
    edited = startup.git(revision, env, "rev-parse", "HEAD").decode()
    startup.require(startup.git(revision, env, "rev-parse", "HEAD^") == head.encode())
    startup.require(startup.git(revision, env, "diff", "--name-only", head, edited) == GREETING.encode())
    startup.require(startup.model.eligible(revision, env, head, edited))
    return revision, edited, changed


def properties(project):
    path = project / "local.properties"
    startup.require(path.resolve(strict=True) == path and path.is_file() and path.stat().st_size > 0)
    return path.read_bytes()


def qualify(source, engine, head):
    startup.require(re.fullmatch("[a-f0-9]{40}", head) and engine.resolve(strict=True) == engine)
    binary = engine / "engine/target/release/tandoor"
    startup.require(binary.resolve(strict=True) == binary and binary.is_file() and os.access(binary, os.X_OK))
    driver = startup.load_driver(engine)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        startup.require(not work.is_relative_to(source))
        settings = {key: os.environ[key] for key in ("PATH", "JAVA_HOME", "ANDROID_HOME", "TANDOOR_CMDLINE_TOOLS")
                    if key in os.environ}
        settings["PATH"] = str(binary.parent) + os.pathsep + settings["PATH"]
        env = driver.environment(work, settings)
        startup.require(env.get("TANDOOR_STRICT_IMPORT") == "1")
        startup.require(shutil.which("tandoor", path=env["PATH"]) == str(binary))
        startup.require(startup.git(source, env, "rev-parse", "HEAD") == head.encode())

        def prepare(origin, project, sha):
            driver.checkout(origin, project, env, None)
            startup.require(startup.git(project, env, "rev-parse", "HEAD") == sha.encode())
            if sha != head:
                startup.require((project / GREETING).read_bytes() == changed)
            return driver.prepare(project)

        base, fresh, restored = (work / name for name in ("base", "fresh", "restored"))
        with startup.stage("base", "tracked model"):
            fixture = prepare(source, base, head)
            saved = overlay.load(base, env, fixture)
        with startup.stage("base", "strict import"):
            lock = driver.import_check(base, env, fixture)
        with startup.stage("base", "tracked model parity"):
            startup.require(startup.snapshot.imported(base, lock, fixture) == saved)
        with startup.stage("model", "controlled Kotlin edit"):
            revision, edited, changed = edit(source, work, head, env)
        with startup.stage("edited", "strict import"):
            fields = prepare(revision, fresh, edited)
            startup.require(fields == fixture)
            independent = driver.import_check(fresh, env, fields)
            expected = startup.snapshot.imported(fresh, independent, fields)
        with startup.stage("edited", "restore"):
            fields = prepare(revision, restored, edited)
            startup.require(fields == fixture)
            actual = startup.snapshot.restore(restored, saved, fields, driver)
        with startup.stage("edited", "model parity"):
            startup.require(not os.path.lexists(restored / ".tandoor"))
            startup.require(startup.snapshot.capture(restored, actual, fields) == expected)
            startup.require(properties(restored) == properties(fresh) == properties(base))
            startup.require(startup.git(source, env, "rev-parse", "HEAD") == head.encode())
            return len(expected.files)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--head", required=True)
    args = parser.parse_args(argv)
    try:
        with startup.private_logs():
            count = qualify(Path.cwd(), args.engine, args.head)
    except Exception as error:
        label = str(error) if isinstance(error, startup.StageError) else "setup"
        print(f"Startup model qualification failed ({label})", file=sys.stderr)
        return 1
    print(f"Matched {count} XDL files, lock and local properties against the tracked model and both independent imports")
    return 0


if __name__ == "__main__":
    sys.exit(main())
