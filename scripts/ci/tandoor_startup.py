"""Build a private pair of benchmarkRelease APKs for the existing cold-launch gate.

Each revision builds from its own tracked Tandoor model with the lock enforced
(tandoor_startup_build.py). As few as possible are built:

- The base may be an APK that main built and checked from the same inputs, engine
  and builder, when ci.yml restored one.
- When both revisions have the same inputs, one APK is both. A pull request then
  needs no build if main saved it. main always builds its head.
- The head is built first. A base that is still missing reuses the steps the
  change left alone.

A pull request may start from the outputs main compiled. main never does: its run
clears a release, so its head is compiled from nothing.
"""
import argparse
from contextlib import contextmanager, redirect_stderr, redirect_stdout
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

if __package__:
    from .tandoor_outputs import transfer
    from .tandoor_startup_build import StageError, build_one, digest, environment, git, load_driver, require
    from .tandoor_startup_inputs import fingerprint
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        from tandoor_outputs import transfer
        from tandoor_startup_build import StageError, build_one, digest, environment, git, load_driver, require
        from tandoor_startup_inputs import fingerprint
    finally:
        sys.path.pop(0)


ENGINE_SHA = (Path(__file__).resolve().parents[2] / "tandoor.version").read_text().strip()


def build_pair(source, engine, base, head, saved=None, outputs=None, reuse_head=False):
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
        env = environment(driver, work, engine)
        store = Path(env["TANDOOR_STORE"])
        if outputs is not None:
            transfer(outputs, store / "actions")
        require(shutil.which("tandoor", path=env["PATH"]) == str(binary))
        require(git(source, env, "rev-parse", "HEAD") == head.encode())
        git(source, env, "merge-base", "--is-ancestor", base, head)
        inputs = {side: fingerprint(source, sha) for side, sha in (("base", base), ("head", head))}
        same = inputs["head"] is not None and inputs["base"] == inputs["head"]
        origin = dict.fromkeys(inputs, "")
        use = dict.fromkeys(inputs)
        if saved is not None:
            use["base"], origin["base"] = saved, "saved by main"
            if same and reuse_head:
                use["head"], origin["head"] = saved, "the same APK, saved by main from the same inputs"
        elif same:
            # One build is both: the base is still checked out and validated.
            use["base"], origin["base"] = Path(stage) / "head.apk", "the head's, built from the same inputs"
        expected = {}
        fixture = None
        for side, sha in (("head", head), ("base", base)):
            started = time.monotonic()
            with tempfile.TemporaryDirectory(dir=work) as directory:
                dest = Path(stage) / f"{side}.apk"
                fixture, expected[dest] = build_one(
                    driver, source, sha, Path(directory), env, dest, side, fixture,
                    inputs[side] is not None, use[side])
            origin[side] = origin[side] or f"built here in {time.monotonic() - started:.0f} s"
            # Tandoor checks what it reads from actions/, and nothing checks an incremental seed.
            if os.path.lexists(store / "seeds"):
                shutil.rmtree(store / "seeds")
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
    parser.add_argument("--reuse-head", action="store_true", help="also use it as the head if the inputs are the same")
    parser.add_argument("--outputs", type=Path, help="start from what main compiled")
    args = parser.parse_args(argv)
    saved = args.saved_base if args.saved_base and os.path.lexists(args.saved_base) else None
    try:
        with private_logs():
            origin = build_pair(Path.cwd(), args.engine, args.base, args.head, saved, args.outputs, args.reuse_head)
    except Exception as error:
        context = str(error) if isinstance(error, StageError) else "pair setup or validation"
        print(f"Tandoor startup APK pair verification failed ({context})", file=sys.stderr)
        return 1
    print("Verified both locked benchmarkRelease APKs for cold-launch comparison "
          f"(base {origin['base']}; head {origin['head']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
