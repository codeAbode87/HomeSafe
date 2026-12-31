"""Lint the app from nothing on main, and keep the results for the lint gate of pull requests.

    python3 -B -m scripts.ci.tandoor_outputs_lint --output DIR [--restored DIR] [--full]
        --restored   entries main saved earlier: each one this run made too must be identical
        --full       also lint again from the saved results, unchanged and with an edit, and compare every report

Run it from the checkout in the lint job of .github/workflows/tandoor-outputs.yml. Lint reports name files with their full
path, so Tandoor finds a result only where the checkout, the store, the SDK, the JDK and the home folder are where they
were. That job and `checks` in tandoor-native.yml therefore have the same setup (test_tandoor_outputs_workflow.py).
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

from scripts.ci import tandoor_greenlight as greenlight
from scripts.ci import tandoor_outputs as outputs
from scripts.ci.tandoor_outputs_check import ADDED, Mismatch, compare, packed

# Compiles every host test and runs none, so that the gate finds those too.
HOSTS = ["tandoor", "prepare-axiom", "--variant", "debug", "--locked", "--once", "--json", "--output"]
EDITED = "features/atlas/src/commonMain/kotlin"


def compile_hosts(root):
    target = Path(os.environ["RUNNER_TEMP"]) / "classpaths.tsv"
    target.unlink(missing_ok=True)
    subprocess.run([*HOSTS, str(target)], cwd=root, check=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)


def forget(root):
    """Remove lint's results from the checkout, not what they were made from."""
    for folder in (root / ".tandoor/debug").glob("*/lint"):
        shutil.rmtree(folder)


def reports(root, result):
    """The SHA-256 of every report, after the gate's own checks of them."""
    greenlight.collect(root, result)
    return {path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in root.glob(".tandoor/debug/*/lint/results.*")}


def offline(root):
    """Lint as the gate does. A library only lint needs may be missing, and is then fetched first."""
    try:
        return greenlight.offline(root)
    except greenlight.Missing as error:
        print(f"Fetching what only lint needs: {error}", flush=True)
    # What lint hears from the network is part of the key, and the gate's runner has heard nothing. Leave none of it.
    heard, aside = Path.home() / ".android/cache", Path(os.environ["RUNNER_TEMP"]) / "android-cache"
    if heard.exists():
        shutil.copytree(heard, aside)
    greenlight.online(root, dict(os.environ, TANDOOR_CACHE="off"))
    shutil.rmtree(heard, ignore_errors=True)
    if aside.exists():
        shutil.move(aside, heard)
    forget(root)
    return greenlight.offline(root)


def check(root, store, output, restored=None, full=False, say=print):
    modules, actions = len(greenlight.MODULES), store / "actions"
    if os.path.lexists(actions) or os.path.lexists(root / ".tandoor"):
        raise ValueError("expected a clean checkout and a store without an action cache")

    def lint(name, run):
        started = time.monotonic()
        result = run(root)
        say(f"| {name} | {time.monotonic() - started:.0f} | {result['reused']} of {modules} |")
        for note in greenlight.unkept(result):
            print("Lint runs each time, because " + note, flush=True)
        return result["reused"], reports(root, result)

    say("### Tandoor outputs, lint\n\n| Lint | Seconds | Reports reused |\n|---|---:|---:|")
    compile_hosts(root)
    reused, clean = lint("Clean", offline)
    if reused:
        raise ValueError("a clean run reused results")
    kept = sum(result[0] == "lint" for result in outputs.results(actions).values())
    if kept < modules:
        raise ValueError(f"Tandoor kept only {kept} lint results")
    outputs.transfer(actions, output, limit=outputs.LIMIT)
    notes = []
    if restored is not None and any(outputs.entries(restored)):
        both, mine = compare(output, restored)
        notes.append(f"{both} of {mine} results were already saved by an earlier run of main, with identical files.")
    if full:
        # As on another runner: nothing but what was saved, and the downloads.
        shutil.rmtree(root / ".tandoor")
        shutil.rmtree(actions)
        outputs.transfer(output, actions)
        compile_hosts(root)
        reused, found = lint("From the saved results", greenlight.offline)
        if found != clean:
            raise Mismatch("restored lint reports differ from those of a clean run")
        if reused != modules:
            raise ValueError("not every lint result was found again")
        file = min((root / EDITED).rglob("*.kt"))
        before = file.read_bytes()
        try:
            file.write_bytes(before + f"\n{ADDED}\n".encode())
            reused, found = lint(f"One edit in {EDITED.split('/src')[0]}, from the saved results", greenlight.offline)
            forget(root)
            again, whole = lint("The same edit, without the cache",
                                lambda root: greenlight.offline(root, dict(os.environ, TANDOOR_CACHE="off")))
        finally:
            file.write_bytes(before)
        if found != whole:
            raise Mismatch("lint reports of an edit differ with and without the saved results")
        if again or not 0 < reused < modules:
            raise ValueError("the edit reused all or nothing, so nothing was compared")
        notes.append("All reports made with the saved results are identical to those made without.")
    count, size = len(list(outputs.entries(output))), sum((output / name).stat().st_size for name in outputs.entries(output))
    small = packed(output)
    notes.append(f"{count} files, {size / 1e6:.0f} MB" + (f", {small / 1e6:.0f} MB as a cache entry." if small else "."))
    say("\n" + "\n".join(notes) + "\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--restored", type=Path)
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args(argv)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")

    def say(text):
        print(text, flush=True)
        if summary:
            with open(summary, "a") as out:
                print(text, file=out)

    try:
        check(Path.cwd().resolve(), Path(os.environ["TANDOOR_STORE"]), args.output, args.restored, args.full, say)
    except subprocess.CalledProcessError as error:
        print(f"::error::Tandoor outputs, lint: {error.cmd[0]} {error.cmd[1]} failed (exit {error.returncode})", flush=True)
        return 1
    except (Mismatch, greenlight.Missing, ValueError, KeyError, OSError) as error:
        print(f"::error::Tandoor outputs, lint: {str(error).splitlines()[0]}", flush=True)
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
