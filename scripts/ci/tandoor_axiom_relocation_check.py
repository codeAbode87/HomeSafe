"""Compare a fresh Axiom preparation and selection with the original capture."""
import os
from pathlib import Path
import re
import subprocess

if __package__:
    from . import tandoor_axiom_control as control, tandoor_axiom_inventory as inventory
    from .tandoor_axiom_execution import read
    from .tandoor_host_parity import read_json, require
else:
    import tandoor_axiom_control as control, tandoor_axiom_inventory as inventory
    from tandoor_axiom_execution import read
    from tandoor_host_parity import read_json, require


def checkout(root, sha):
    require(root.resolve(strict=True) == root)
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, stderr=subprocess.DEVNULL)
    require(head.strip() == sha.encode())
    lock = subprocess.check_output(["git", "show", "HEAD:tandoor.lock"], cwd=root, stderr=subprocess.DEVNULL)
    require(read(root / "tandoor.lock") == lock)
    return inventory.locked_tasks(root)


def classpath(root, other, raw):
    # Relative paths are exclusively checkout-local. External dependencies
    # must retain their absolute paths, even when their basenames coincide.
    entries = []
    for item in raw.split(":"):
        path = Path(item)
        require(path.is_absolute() and item == str(path) and ".." not in path.parts)
        actual = path.resolve(strict=True)
        require(path.is_file() or path.is_dir())
        if path.is_relative_to(root):
            require(path == actual)
            entries.append(path.relative_to(root))
        else:
            require(not path.is_relative_to(other) and not actual.is_relative_to(other)
                    and not actual.is_relative_to(root))
            entries.append(path)
    return entries


def manifest(root, other, path, tasks):
    sidecar = Path(str(path) + ".env")
    require(not sidecar.exists() and not sidecar.is_symlink())
    rows = {}
    for line in control.lines(path):
        module, task, project, cp, properties, heap, launch = line.split("\t")
        require(module not in rows and tasks.get(module) == task)
        directory = Path(project)
        require(directory in (root / module[1:], root / "features" / module[1:]))
        require(directory.is_dir() and directory.resolve() == directory and str(directory) == project)
        out = inventory.host_output(root, True) / (module[1:] + "@test")
        roots = [out / part for part in ("kotlin", "javac") if (out / part).is_dir()]
        entries = classpath(root, other, cp)
        require(roots and all(folder.relative_to(root) in entries for folder in roots))
        require(any(file.is_file() and file.resolve() == file for folder in roots for file in folder.rglob("*.class")))

        fields = inventory.decode(launch).split("\n")
        require(fields[0] == f"workingDir={directory}" and fields[2] == f"tmpDir={out}/tmp")
        require(fields[1].startswith("javaExecutable=/"))
        end = 3 + len(roots)
        require(fields[3:end] == [f"testClassesDir={folder}" for folder in roots])
        require(fields[end] == "testFramework=junit4" and re.fullmatch("forkEvery=[0-9]+", fields[end + 1]))
        require(all(value.startswith("jvmArg=") for value in fields[end + 2:]))
        require(re.fullmatch(r"[1-9][0-9]*[mMgG]?", heap))
        # Only java.io.tmpdir is checkout-specific in HomeSafe's system
        # properties. Do not replace arbitrary substrings in launch options.
        props = inventory.decode(properties).splitlines()
        tmp = f"java.io.tmpdir={out}/tmp"
        require([prop for prop in props if prop.startswith("java.io.tmpdir=")] == [tmp])
        props[props.index(tmp)] = "java.io.tmpdir"
        fixed = [fields[1], *fields[end:], *props]
        require(all(str(base) not in value for base in (root, other) for value in fixed))
        rows[module] = (directory.relative_to(root), entries, heap, fields[1], fields[end:], props,
                        [folder.name for folder in roots])
    require(rows.keys() == tasks.keys())
    return rows


def check(scratch: Path, phase: str) -> None:
    require(phase in ("unchanged", "edited"))
    original, relocated = scratch / "native", scratch / "relocated"
    sha = os.environ["sha"]
    require(re.fullmatch("[0-9a-f]{40}", sha))
    tasks = checkout(original, sha)
    require(checkout(relocated, sha) == tasks)
    baseline = scratch / "capture/classpaths.tsv"
    prepared, report = ("prepared.tsv", "prepare.json") if phase == "unchanged" else ("edited.tsv", "edited.json")
    require(read(baseline) == read(scratch / prepared))
    require(not os.path.lexists(scratch / (prepared + ".env")))
    prefix = f"relocated-{phase}"
    for path in (scratch / report, scratch / f"{prefix}.json"):
        require(path.resolve(strict=True) == path and path.is_file() and path.stat().st_nlink == 1)
        inventory.check_preparation(read_json(path), tasks)
    reference = manifest(original, relocated, baseline, tasks)
    require(manifest(relocated, original, scratch / f"{prefix}.tsv", tasks) == reference)

    expected = control.read_ids(scratch / f"{phase}.txt")
    actual = control.read_ids(scratch / f"{prefix}.txt")
    require(actual == expected)
    for label in (phase, prefix):
        control.reason_summary(scratch / f"{label}.reasons.tsv", len(actual))
    unchanged = control.read_ids(scratch / "unchanged.txt")
    require(all(control.CONTROL_CLASS not in key for key in unchanged))
    if phase == "edited":
        require(unchanged < actual and control.EXPECTED in actual)
