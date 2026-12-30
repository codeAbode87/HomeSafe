"""Install the verified locked fake Frigate for Nines and cold-launch timing."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile


LAUNCHER = Path("fake-frigate/build/install/fake-frigate/bin/fake-frigate")
MAIN = "com.meticulouscreations.homesafe.fakefrigate.MainKt"


def require(ok):
    if not ok:
        raise ValueError


def run(root, env, *args, data=None):
    return subprocess.run(args, cwd=root, env=env, input=data if data is not None else b"",
                          check=True, timeout=600, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout


def environment(temp):
    home = temp / "home"
    home.mkdir(mode=0o700)
    safe = {k: os.environ[k] for k in ("PATH", "JAVA_HOME", "ANDROID_HOME")}
    if os.environ.get("RUNNER_OS") == "Linux":
        safe["RUNNER_OS"] = "Linux"
    return dict(safe, HOME=str(home), TMPDIR=str(temp), GRADLE_USER_HOME=str(temp / "gradle"),
                JAVA_TOOL_OPTIONS=f'-Duser.home="{home}" -Djava.io.tmpdir="{temp}"',
                TANDOOR_STORE=str(temp / "store"), TANDOOR_CACHE="off", TANDOOR_STRICT_IMPORT="1",
                TANDOOR_THREADS="2", TANDOOR_HEAP="3g", TANDOOR_CMDLINE_TOOLS="24.0")


def check_revision(root, env, head):
    require(run(root, env, "git", "rev-parse", "HEAD").strip() == head.encode())
    run(root, env, "git", "diff", "--quiet", head, "--")
    for name in ("tandoor.lock", "fake-frigate/tandoor.xdl",
                 "fake-frigate/src/main/resources/fake-frigate/two-seconds.mp4"):
        path = root / name
        require(path.is_file() and path.resolve() == path)
    require("[runtime :fake-frigate]" in (root / "tandoor.lock").read_text().splitlines())


def digest(path):
    require(path.is_file() and path.resolve() == path and path.stat().st_size > 0)
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def install(entries, runtime, launcher):
    # Numbered paths preserve classpath order even for duplicate JAR basenames.
    # The executable is the last thing published and must never replace a file.
    runtime.mkdir(mode=0o700)
    try:
        jars = []
        for index, path in enumerate(entries):
            target = runtime / f"{index:04}.jar"
            before = digest(path)
            with path.open("rb") as src, target.open("xb") as dest:
                os.fchmod(dest.fileno(), 0o600)
                shutil.copyfileobj(src, dest)
            require(digest(path) == before == digest(target))
            jars.append(str(target))
        cp = shlex.quote(os.pathsep.join(jars))
        require(launcher.parent.resolve() == launcher.parent)
        launcher.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        require(launcher.parent.resolve(strict=True) == launcher.parent)
        with tempfile.NamedTemporaryFile("w", dir=launcher.parent) as staged:
            staged.write(f'#!/bin/sh\nset -eu\nexec "$JAVA_HOME/bin/java" -cp {cp} {MAIN} "$@"\n')
            staged.flush()
            os.fchmod(staged.fileno(), 0o700)
            os.link(staged.name, launcher)
    except BaseException:
        shutil.rmtree(runtime, ignore_errors=True)
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--head", required=True)
    parser.add_argument("--runtime", required=True, type=Path)
    args = parser.parse_args(argv)
    stage = "inputs"
    try:
        source = Path.cwd()
        launcher = source / LAUNCHER
        runtime = args.runtime
        temp = Path(os.environ["TMPDIR"]).resolve(strict=True)
        binary = args.engine / "engine/target/release/tandoor"
        require(re.fullmatch(r"[a-f0-9]{40}", args.head))
        require(binary.is_file() and binary.resolve() == binary and os.access(binary, os.X_OK))
        require(runtime.parent == Path(os.environ["RUNNER_TEMP"]).resolve(strict=True))
        require(runtime.resolve() == runtime and str(runtime).isprintable() and os.pathsep not in str(runtime))
        require(not runtime.is_relative_to(source) and not temp.is_relative_to(source)
                and not runtime.is_relative_to(temp) and not os.path.lexists(runtime))
        require(launcher.parent.resolve() == launcher.parent and not os.path.lexists(launcher))
        validator = Path(__file__).resolve().with_name("tandoor_benchmark_server.py")
        require(validator.is_file() and validator.resolve() == validator)
        with tempfile.TemporaryDirectory(dir=temp) as scratch:
            work = Path(scratch)
            env = environment(work)
            project = work / "server"
            stage = "checkout"
            require(run(source, env, "git", "rev-parse", "HEAD").strip() == args.head.encode())
            run(source, env, "git", "clone", "--quiet", "--no-local", "--no-tags", "--depth=1",
                "--", str(source), str(project))
            check_revision(project, env, args.head)
            require(not os.path.lexists(project / ".tandoor"))
            stage = "locked build"
            report = run(project, env, binary, "build", ":fake-frigate", "--runtime-classpath",
                         "--locked", "--json", "--once")
            check_revision(project, env, args.head)
            stage = "runtime verification"
            require(len(report) <= 1024 * 1024)
            raw = run(project, env, sys.executable, "-I", "-B", validator, data=report)
            entries = [Path(name) for name in raw.decode().removesuffix("\n").split(os.pathsep)]
            require(len(entries) >= 2 and entries[0] == project / ".tandoor/main/fake-frigate/fake-frigate.jar")
            roots = (work / "store/files", work / "gradle/caches/modules-2/files-2.1")
            require(all(any(jar.is_relative_to(root) for root in roots) for jar in entries[1:]))
            require(run(source, env, "git", "rev-parse", "HEAD").strip() == args.head.encode())
            stage = "runtime installation"
            install(entries, runtime, launcher)
    except Exception as error:
        if isinstance(error, subprocess.TimeoutExpired):
            stage += " (timeout)"
        elif isinstance(error, subprocess.CalledProcessError) and stage == "locked build":
            # Keep tool output private, including paths and repository URLs.
            output = (error.stdout or b"").lower()
            if error.returncode < 0:
                stage += " (signal)"
            elif re.search(rb'"message"\s*:\s*"[^"]*\b(repository|dependency|download)\b', output):
                stage += " (dependency resolution)"
            elif re.search(rb'"step"\s*:\s*"[^"]* kotlin"', output):
                stage += " (Kotlin)"
            else:
                stage += " (engine error)"
        print(f"Locked startup server failed during {stage}", file=sys.stderr)
        return 1
    print(f"Verified locked startup server with {len(entries)} runtime JARs")
    return 0


if __name__ == "__main__":
    sys.exit(main())
