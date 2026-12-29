"""Reprepare two Axiom selections in a second, previously unbuilt checkout."""
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys

if __package__:
    from . import tandoor_axiom_control as control
else:
    # The workflow invokes this adapter with -I from the audited native tree.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import tandoor_axiom_control as control

require = control.require
PHASES = ("unchanged", "edited")


def regular(path):
    require(path.resolve(strict=True) == path and path.is_file() and path.stat().st_nlink == 1)
    return path


def fingerprint(path):
    require(regular(path).stat().st_size > 0)
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def command(root, env, args, stdout=subprocess.DEVNULL):
    return subprocess.run(args, cwd=root, env=env, check=True, stdin=subprocess.DEVNULL,
                          stdout=stdout, stderr=subprocess.DEVNULL).stdout


def checkout(root, env, sha, expected=None):
    require(root.resolve(strict=True) == root and (root / ".git").is_dir() and not (root / ".git").is_symlink())
    require(command(root, env, ["git", "rev-parse", "HEAD"], subprocess.PIPE).strip() == sha.encode())
    args = ["git", "diff", "--quiet", sha, "--", "."]
    if expected is not None:
        require(regular(root / control.SOURCE).read_bytes() == expected)
        args.append(f":(exclude){control.SOURCE}")
    command(root, env, args)
    command(root, env, ["git", "diff", "--cached", "--quiet", sha, "--"])


def absent(*paths):
    require(all(not os.path.lexists(p) for p in paths))


def check(scratch, phase):
    if __package__:
        from . import tandoor_axiom_relocation_check as evidence
    else:
        import tandoor_axiom_relocation_check as evidence
    evidence.check(scratch, phase)


def select(scratch, env, phase, golden):
    root = scratch / "relocated"
    manifest, report, selected, reasons = [
        scratch / f"relocated-{phase}.{suffix}" for suffix in ("tsv", "json", "txt", "reasons.tsv")]
    absent(manifest, Path(f"{manifest}.env"), report, selected, reasons)
    with report.open("xb") as output:
        command(root, env, ["tandoor", "prepare-axiom", "--locked", "--once", "--variant", "debug",
                            "--json", "--output", manifest], output)
    stamps = fingerprint(manifest), fingerprint(report)
    out = Path(env["TANDOOR_OUT"])
    require(out.is_dir() and out.resolve() == out)
    absent(selected, reasons)
    packed = scratch / "golden.axb"
    require(fingerprint(packed) == golden)
    command(root, env, [Path(env["AXIOM_HOME"]) / "bin/axiom", "select", "--repo", ".", "--target", "android",
                        "--manifest", manifest, "--golden", packed, "--reasons-out", reasons, "--out", selected])
    require(stamps == (fingerprint(manifest), fingerprint(report)) and fingerprint(packed) == golden)
    require(regular(reasons).stat().st_size > 0)
    ids = control.read_ids(selected)
    check(scratch, phase)
    return len(ids)


def run(scratch):
    native = scratch / "native"
    root = scratch / "relocated"
    require(scratch.name.startswith("host-inventory.") and native == Path.cwd()
            and scratch.stat().st_mode & 0o077 == 0)
    require(os.environ["TANDOOR_OUT"] == str(native / "build/classes/tandoor"))
    sha = os.environ["sha"]
    require(re.fullmatch("[a-f0-9]{40}", sha))
    env = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "JAVA_HOME", "ANDROID_HOME", "JAVA_TOOL_OPTIONS",
                                      "GRADLE_USER_HOME", "GRADLE_OPTS", "AXIOM_HOME", "TANDOOR_STRICT_IMPORT",
                                      "TANDOOR_THREADS", "TANDOOR_HEAP", "TANDOOR_CMDLINE_TOOLS")}
    env.update(TANDOOR_OUT=str(root / "build/classes/tandoor"), TANDOOR_CACHE="off")
    checkout(native, env, sha)
    checkout(root, env, sha)
    require(not command(root, env, ["git", "status", "--porcelain", "--ignored", "-uall"], subprocess.PIPE))
    absent(root / "build", root / ".tandoor")
    selections = {phase: control.read_ids(scratch / f"{phase}.txt") for phase in PHASES}
    golden = fingerprint(scratch / "golden.axb")
    fingerprint(scratch / "clean.receipt")
    source = regular(root / control.SOURCE)
    regular(root / control.TEST)
    original = source.read_bytes()
    unchanged = select(scratch, env, "unchanged", golden)
    checkout(root, env, sha)
    try:
        control.edit(root)
        edited = regular(source).read_bytes()
        require(edited != original)
        changed = select(scratch, env, "edited", golden)
        checkout(root, env, sha, edited)
    finally:
        regular(source).write_bytes(original)
    checkout(root, env, sha)
    checkout(native, env, sha)
    for phase in PHASES:
        require(control.read_ids(scratch / f"relocated-{phase}.txt") == selections[phase]
                == control.read_ids(scratch / f"{phase}.txt"))
    return unchanged, changed


def main(args):
    try:
        directory, = args
        unchanged, edited = run(Path(directory))
    except Exception:
        print("Axiom golden relocation failed", file=sys.stderr)
        return 1
    print(f"Verified relocated selections unchanged={unchanged} edited={edited}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
