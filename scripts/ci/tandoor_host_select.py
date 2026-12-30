"""Run only the host tests a pull request can reach, against the newest recording from main.

Exit 0: every selected test ran and passed, or a successful selection was empty.
Exit FAILED: a selected test failed. Any other exit: nothing is proven, so run every test.
The last line of the output says what happened, without test names, paths or messages.
"""
from collections import Counter
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys

if __package__:
    from . import tandoor_axiom_control as control, tandoor_axiom_inventory as inventory
    from . import tandoor_axiom_relocation as tools, tandoor_axiom_relocation_check as evidence
    from . import tandoor_checks as checks, tandoor_host_failure as failure, tandoor_host_methods as methods
    from . import tandoor_host_record_cache as storage, tandoor_hosts as hosts
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import tandoor_axiom_control as control, tandoor_axiom_inventory as inventory
    import tandoor_axiom_relocation as tools, tandoor_axiom_relocation_check as evidence
    import tandoor_checks as checks, tandoor_host_failure as failure, tandoor_host_methods as methods
    import tandoor_host_record_cache as storage, tandoor_hosts as hosts


require = control.require
FLAGS = ["--variant", "debug", "--locked", "--once", "--json"]
FAILED, ALL = 10, 11


class Full(Exception):
    """Why every test has to run. The message is printed, so it holds no names from the code."""


class Failed(Exception):
    """A selected test failed. The message is printed too."""


def selects_all(path):
    """Whether a change to this file can alter what is built, recorded or selected as a whole."""
    file = PurePosixPath(path)
    return (checks.checks([path])[2]
            or file.name in ("tandoor.version", "tandoor.lock")
            or file.name.endswith((".kts", ".gradle", ".versions.toml"))
            or path.startswith((".github/actions/", ".github/workflows/tandoor-", "gradle/"))
            or path == ".github/workflows/build-runner.yml"
            or (path.startswith("scripts/ci/") and re.fullmatch(
                r"(test_)?tandoor_(hosts?|host_\w+|axiom\w*|checks|downloads|device_methods)\.py", file.name) is not None))


def git(root, *args):
    return subprocess.run(["git", *args], cwd=root, check=True, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout


def changed(root, sha):
    """Every path that differs from the recorded commit, which can be older than the pull request's base."""
    try:
        try:
            git(root, "cat-file", "-e", f"{sha}^{{commit}}")
        except subprocess.CalledProcessError:
            git(root, "fetch", "--quiet", "--no-tags", "--depth=1", "origin", sha)
        names = git(root, "diff", "--name-only", "--no-renames", "-z", sha, "HEAD", "--")
    except (OSError, subprocess.SubprocessError):
        raise Full("the recorded commit could not be compared with this one") from None
    return [os.fsdecode(name) for name in names.split(b"\0") if name]


def select(root, env, scratch, golden, tasks):
    """Compile every host test, as a full run does, and ask Axiomatic which ones the change can reach."""
    manifest, report, reasons, selected = [scratch / name for name in
                                           ("current.tsv", "prepare.json", "reasons.tsv", "selected.txt")]
    axiom = Path(env["AXIOM_HOME"]) / "bin/axiom"
    require(tools.command(root, env, [axiom, "--version"], subprocess.PIPE).split() == [b"axiom", storage.AXIOM.encode()])
    with report.open("xb") as output:
        tools.command(root, env, ["tandoor", "prepare-axiom", *FLAGS, "--output", manifest], output)
    inventory.check_preparation(inventory.parity.read_json(report), tasks)
    evidence.manifest(root, scratch / "capture", manifest, tasks)
    stamps = tools.fingerprint(manifest), tools.fingerprint(golden)
    tools.command(root, env, [axiom, "select", "--repo", ".", "--target", "android", "--manifest", manifest,
                              "--golden", golden, "--reasons-out", reasons, "--out", selected])
    require(stamps == (tools.fingerprint(manifest), tools.fingerprint(golden)))
    ids = control.read_ids(selected)
    return ids, control.reason_summary(reasons, len(ids))


def expand(ids, declared):
    """Map Axiomatic's IDs to the declared tests of each module. An ID names no module."""
    wanted = {}
    for case in ids:
        cls, _, method = case.partition("#")
        found = False
        for module, tests in declared.items():
            own = {test for test in tests if test[0] == cls}
            if own:
                found = True
                # A recorded test that is gone, for instance renamed: run its whole class instead.
                wanted.setdefault(module, set()).update({(cls, method)} & own or own)
        if not found:
            raise Full("a selected test is in no compiled test class")
    return wanted


def patterns(wanted, declared):
    """The --only names that match exactly the wanted tests, one per class where all of it runs."""
    names = {}
    for module, tests in declared.items():
        for cls, method in tests:
            names.setdefault(cls, {})[module, method] = (cls, method) in wanted.get(module, ())
    only = []
    for cls, tests in sorted(names.items()):
        run = {method for (_, method), chosen in tests.items() if chosen}
        if run:
            only += [cls] if all(tests.values()) else [f"{cls}.{method}" for method in sorted(run)]
    # Tandoor reads * as a wildcard and lets a name that starts with a capital match in any package.
    require(all("*" not in name and not name[0].isupper() for name in only))
    return only


def run(root, env, scratch, wanted, only):
    modules = sorted(wanted)
    report = scratch / "selected.json"
    args = ["tandoor", "test", *modules, *(part for name in only for part in ("--only", name)), "--again", *FLAGS]
    with report.open("xb") as output:
        status = subprocess.run(args, cwd=root, env=env, stdin=subprocess.DEVNULL, stdout=output,
                                stderr=subprocess.DEVNULL).returncode
    data = json.loads(report.read_text())
    if data["failed"] or data["broken"]:
        raise Failed(f"Native host tests failed: {failure.summary(report)}")
    require(status == 0)
    out = Path(env["TANDOOR_OUT"]) / "debug"
    total = hosts.verify(root, data, out=out, modules=set(modules))
    for module in modules:
        # Exactly the wanted tests, each once. Neither a missing nor an extra one is explained away.
        require(methods.executed(out / (module[1:] + "@test") / "results") == Counter(wanted[module]))
    require(total == sum(map(len, wanted.values())))


def execute(root, cache, scratch):
    if not cache.is_dir():
        raise Full("main has no recording for this engine, Axiomatic version and lock")
    env = dict(os.environ, TANDOOR_OUT=str(root / "build/classes/tandoor"))
    scratch.mkdir(mode=0o700)
    golden = scratch / "golden.axb"
    try:
        sha = storage.restore_for_selection(cache, golden, env["GITHUB_REPOSITORY"], env["TANDOOR_REV"])
    except (OSError, ValueError, LookupError, TypeError, subprocess.SubprocessError):
        raise Full("main's recording is unreadable or for other inputs") from None
    if any(map(selects_all, changed(root, sha))):
        raise Full(f"build definitions or this check changed since {sha[:7]}")
    # Axiomatic reads the whole checkout, so another build's output must not be in it yet.
    tools.absent(root / "build", root / ".tandoor")
    tasks = inventory.locked_tasks(root)
    ids, why = select(root, env, scratch, golden, tasks)
    out = Path(env["TANDOOR_OUT"]) / "debug"
    declared = {module: set(methods.compiled(out / (module[1:] + "@test"))) for module in tasks}
    total = sum(map(len, declared.values()))
    wanted = expand(ids, declared)
    count = sum(map(len, wanted.values()))
    label = f"{count} of {total}, for the changes since {sha[:7]} ({why or 'they reach no test'})"
    if wanted:
        try:
            run(root, env, scratch, wanted, patterns(wanted, declared))
        except Failed as error:
            raise Failed(f"{error}\nHost tests: selected, {label}") from None
    return f"Host tests: selected, {label}"


def main(args):
    try:
        cache, scratch = map(Path, args)
        print(execute(Path.cwd().resolve(strict=True), cache, scratch))
        return 0
    except Failed as error:
        print(error)
        return FAILED
    except Full as reason:
        print(reason)
        return ALL
    except Exception:
        # Paths, test names and messages can be private.
        print("the selection could not be completed")
        return ALL


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
