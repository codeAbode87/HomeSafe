"""Record or replay native host selections against an immutable packed Axiom golden."""
import os
from pathlib import Path
import re
import subprocess
import sys

if __package__:
    from . import tandoor_axiom_control as control, tandoor_axiom_inventory as inventory
    from . import tandoor_axiom_relocation as tools, tandoor_axiom_relocation_check as evidence
    from . import tandoor_hosts as hosts, tandoor_host_record_cache as storage
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import tandoor_axiom_control as control, tandoor_axiom_inventory as inventory
    import tandoor_axiom_relocation as tools, tandoor_axiom_relocation_check as evidence
    import tandoor_hosts as hosts, tandoor_host_record_cache as storage


require = control.require
FLAGS = ["--locked", "--once", "--variant", "debug", "--json"]
ENVIRONMENT = ("PATH", "HOME", "TMPDIR", "JAVA_HOME", "ANDROID_HOME", "JAVA_TOOL_OPTIONS", "GRADLE_USER_HOME",
               "GRADLE_OPTS", "AXIOM_HOME", "TANDOOR_STRICT_IMPORT", "TANDOOR_HEAP", "TANDOOR_THREADS",
               "TANDOOR_CMDLINE_TOOLS", "TANDOOR_OUT", "TANDOOR_STORE")


def report(root, env, path, args):
    with path.open("xb") as output:
        tools.command(root, env, ["tandoor", *args, *FLAGS], output)
    return inventory.parity.read_json(tools.regular(path))


def axiom(root, env, args):
    tools.command(root, env, [Path(env["AXIOM_HOME"]) / "bin/axiom", *args])


def capture(root, env, scratch, golden):
    folder = scratch / "capture"
    manifest = folder / "classpaths.tsv"
    witnesses = folder / "witnesses"
    snapshot = scratch / "golden.axg"
    tools.absent(folder, snapshot, golden)
    host = report(root, env, scratch / "host.json", [
        "test", "--capture-axiom", folder, "--axiom-home", env["AXIOM_HOME"], "--again"])
    passed = hosts.verify(root, host, capture=True)
    require(passed > 0 and witnesses.resolve(strict=True) == witnesses and witnesses.is_dir() and any(witnesses.iterdir()))
    inventory.check_manifest(root, tools.regular(manifest), capture=True)
    expected = tools.fingerprint(manifest)
    tools.absent(snapshot, golden)
    axiom(root, env, ["snapshot", "--repo", ".", "--target", "android", "--manifest", manifest,
                      "--witness-dir", witnesses, "--out", snapshot])
    tools.fingerprint(snapshot)
    tools.absent(golden)
    axiom(root, env, ["pack", "--golden", snapshot, "--out", golden])
    require(tools.fingerprint(manifest) == expected)
    return expected, passed


def prepare(root, env, scratch, phase, tasks, golden, packed, expected):
    manifest, result, reasons, selected = [scratch / f"{phase}.{suffix}"
                                          for suffix in ("tsv", "json", "reasons.tsv", "txt")]
    tools.absent(manifest, Path(f"{manifest}.env"), selected, reasons)
    data = report(root, env, result, ["prepare-axiom", "--output", manifest])
    inventory.check_preparation(data, tasks)
    # A replay does not have local capture XML. Check every task, class root
    # and launch descriptor without requiring a new recording.
    evidence.manifest(root, scratch / "capture", manifest, tasks)
    actual = tools.fingerprint(manifest)
    require(expected is None or expected == actual)
    require(tools.fingerprint(golden) == packed)
    tools.absent(selected, reasons)
    axiom(root, env, ["select", "--repo", ".", "--target", "android", "--manifest", manifest,
                      "--golden", golden, "--reasons-out", reasons, "--out", selected])
    require(tools.fingerprint(manifest) == actual and tools.fingerprint(golden) == packed)
    ids = control.read_ids(selected)
    control.reason_summary(reasons, len(ids))
    return actual, ids


def run(mode, scratch, cache):
    root = Path.cwd()
    sha = os.environ["GITHUB_SHA"]
    require(mode in ("record", "replay", "check") and re.fullmatch("[0-9a-f]{40}", sha))
    require(re.fullmatch("[0-9a-f]{40}", os.environ["TANDOOR_REV"])
            and re.fullmatch("[1-9][0-9]*", os.environ["GITHUB_RUN_ID"]))
    require(scratch.resolve(strict=True) == scratch and scratch.is_dir() and scratch.stat().st_mode & 0o077 == 0)
    require(not scratch.is_relative_to(root) and not root.is_relative_to(scratch))
    require(cache.is_absolute() and not cache.is_relative_to(root) and not cache.is_relative_to(scratch))
    env = {key: os.environ[key] for key in ENVIRONMENT if key in os.environ}
    require(env["TANDOOR_OUT"] == str(root / "build/classes/tandoor"))
    env["TANDOOR_CACHE"] = "off"
    tools.checkout(root, env, sha)
    require(not tools.command(root, env, ["git", "status", "--porcelain", "--ignored", "-uall"], subprocess.PIPE))
    tools.absent(root / "build", root / ".tandoor")
    tasks = inventory.locked_tasks(root)
    lock = tools.fingerprint(root / "tandoor.lock")
    source = tools.regular(root / control.SOURCE)
    tools.regular(root / control.TEST)
    pristine = source.read_bytes()
    golden = scratch / "golden.axb"
    tools.absent(golden)
    if mode == "replay":
        storage.restore(cache, golden)
        expected, passed = None, 0
    else:
        expected, passed = capture(root, env, scratch, golden)
    packed = tools.fingerprint(golden)
    baseline, unchanged = prepare(root, env, scratch, "unchanged", tasks, golden, packed, expected)
    require(all(control.CONTROL_CLASS not in name for name in unchanged))
    tools.checkout(root, env, sha)
    try:
        control.edit(root)
        edited = tools.regular(source).read_bytes()
        require(edited != pristine)
        _, changed = prepare(root, env, scratch, "edited", tasks, golden, packed, baseline)
        require(unchanged < changed and control.EXPECTED in changed)
        tools.checkout(root, env, sha, edited)
    finally:
        tools.regular(source).write_bytes(pristine)
    tools.checkout(root, env, sha)
    _, clean = prepare(root, env, scratch, "clean", tasks, golden, packed, baseline)
    require(clean == unchanged and tools.fingerprint(root / "tandoor.lock") == lock)
    tools.checkout(root, env, sha)
    if mode == "record":
        storage.save(cache, golden, unchanged, changed)
    elif mode == "replay":
        storage.compare(cache, unchanged, changed)
    return passed, len(unchanged), len(changed)


def main(args):
    try:
        mode, scratch, cache = args
        passed, unchanged, changed = run(mode, Path(scratch), Path(cache))
    except Exception:
        print("Native host golden verification failed", file=sys.stderr)
        return 1
    print(f"Verified host selections captured={passed} unchanged={unchanged} edited={changed}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
