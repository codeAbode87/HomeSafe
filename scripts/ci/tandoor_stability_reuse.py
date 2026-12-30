"""Use main's stability reports for the modules that a change can't have affected.

The entry of compiled outputs that main saves (docs/ci-compiled-outputs.md) also holds the reports the analyzer made
from the same commit. A check that starts from it runs the analyzer only where something changed:

    plan      before the build, picks the modules whose sources, and those of all they use, are main's
    restore   after it, takes their reports, but only if the build proves that they are main's results

The proof has two parts. The engine must have restored the module's Kotlin step, so its key, which covers sources, options,
libraries, compilers and the JDK, is the one main had. And every project module it compiles against must hold the same
class files as main's, byte for byte. The analyzer saw nothing else on main. A wrong plan therefore costs time, never a report.
"""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess

from scripts.ci import tandoor_stability as gate
from scripts.ci import tandoor_stability_classes as classes

FOLDER = "stability"
INDEX = "modules.json"
RESTORED = "restored from the action cache"
# What every report depends on beside the modules. The scripts are here because no key of the engine covers how the
# analyzer is set up.
SHARED = ("tandoor.xdl", "tandoor.lock", "compose_stability_config.conf",
          "scripts/ci/tandoor_stability_native.py", "scripts/ci/tandoor_stability_reuse.py")
# Not compiled into the Android library. If this were wrong, the engine's key would differ and the proof fail.
ELSEWHERE = re.compile(r"src/(ios\w*|desktop\w*|\w*Test)/|stability/|.*\.md$")


class Stale(Exception):
    """The build did not prove that main's reports fit it."""


def models(root):
    """The modules, by folder, and the folders of those each one names."""
    folders = {Path(path).parent.as_posix() for path in gate._inventory(root, source=True)
               if path.name == "tandoor.xdl" and path.parent != Path(".")}
    names = {Path(folder).name: folder for folder in folders}
    if len(names) != len(folders) or not folders.issuperset(gate.MODULES):
        raise ValueError("unexpected modules")
    return {folder: {names[name] for name in
                     re.findall(r":projects\.([\w-]+)", (root / folder / "tandoor.xdl").read_text(encoding="utf-8"))}
            for folder in folders}


def closure(uses, module):
    """A module and all it uses, directly or not."""
    seen, left = {module}, [module]
    while left:
        new = uses[left.pop()] - seen
        seen |= new
        left += new
    return seen


def sources(root):
    """For each analyzed module, a digest of what is tracked at HEAD in its closure and in SHARED."""
    tree = subprocess.run(["git", "ls-tree", "-r", "-z", "--full-tree", "HEAD"], cwd=root, check=True,
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE).stdout.decode()
    entries = [(entry.split("\t", 1)[1], entry) for entry in tree.split("\0")[:-1]]
    uses, found = models(root), {}
    for module in gate.MODULES:
        folders = tuple(folder + "/" for folder in closure(uses, module))
        mine = [entry for path, entry in entries if path in SHARED or any(
            path.startswith(folder) and not ELSEWHERE.match(path[len(folder):]) for folder in folders)]
        found[module] = hashlib.sha256("\0".join(sorted(mine)).encode()).hexdigest()
    return found


def fingerprints(checkout):
    """A digest of the class files of every module after a build, by folder. None for one that wasn't built."""
    return {folder: classes.module(checkout, Path(folder).name) for folder in sorted(models(checkout))}


def record(target, root, compiled, reports):
    """Keep the reports of a build that analyzed every module, with what restore() needs."""
    target.mkdir()
    for module in gate.MODULES:
        path = target / "reports" / module / "stability-info.json"
        path.parent.mkdir(parents=True)
        shutil.copyfile(reports / module / path.name, path)
    (target / INDEX).write_text(json.dumps({"sources": sources(root), "classes": compiled}, sort_keys=True))


def load(saved):
    """What record() kept, or ValueError."""
    try:
        index = json.loads((saved / INDEX).read_text(encoding="utf-8"), object_pairs_hook=gate.unique_keys)
        if index.keys() != {"sources", "classes"} or index["sources"].keys() != set(gate.MODULES):
            raise ValueError
        reports = {module: (saved / "reports" / module / "stability-info.json").read_bytes() for module in gate.MODULES}
        for data in reports.values():
            gate.report(data.decode("utf-8"))
        return index["sources"], dict(index["classes"]), reports
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        raise ValueError("unusable saved stability reports") from error


def plan(saved, root):
    """The modules whose reports may come from `saved`. None of them uses one that must be analyzed."""
    if saved is None or not saved.is_dir():
        return ()
    try:
        before, now = load(saved)[0], sources(root)
    except (OSError, ValueError, KeyError):
        # Nothing to reuse, so everything is analyzed.
        return ()
    return tuple(module for module in gate.MODULES if before[module] == now[module])


def restore(saved, checkout, steps, modules, reports):
    """Put main's reports of these modules beside the new ones, or raise Stale."""
    _, before, contents = load(saved)
    now, uses = fingerprints(checkout), models(checkout)
    for module in modules:
        why = [step["why"] for step in steps if step["step"] == f":{Path(module).name} kotlin"]
        if why != [RESTORED] or now[module] is None:
            raise Stale(f"{module} was compiled again")
        # Modules used by tests alone aren't part of the app, so neither build has them.
        for used in closure(uses, module):
            if used not in before or before[used] != now[used]:
                raise Stale(f"{module} uses other classes of {used}")
    for module in modules:
        path = reports / module / "stability-info.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        # The analyzer must not have run in this module.
        with path.open("xb") as file:
            file.write(contents[module])
