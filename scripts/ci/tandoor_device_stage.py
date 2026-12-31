"""Expose one completed native device build to Axiom 0.17.0 discovery.

After clean locked device assembly, use the directory yielded by stage(suite)
as --repo for the duration of the Axiom call. Use separate snapshots per suite.
Independent APKs can define different bytecode for the same class name.
Classes go under build/classes. Packaged resources retain their source paths.
This helper neither selects nor runs tests.
"""
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
import os
from pathlib import Path
import re
import shutil
import sys
import xml.etree.ElementTree as ET
from tempfile import TemporaryDirectory

from scripts.ci.tandoor_device_parity import collect, digest, inventory, runner


def require(condition):
    if not condition:
        raise ValueError("Invalid or incomplete native device inputs")


def runtime_modules(lock, module):
    # Locked runtime rows already list transitive project dependencies.
    # Instrumentation for an application excludes the separate target APK.
    sections = {}
    header = ""
    for line in lock.splitlines():
        if line.startswith("["):
            header = line
            kind, *names = line.strip("[]").split()
            # Build types with the same class path share one section.
            if "debug" in names:
                header = f"[{kind} {names[0]} debug]"
            if kind in ("runtime", "compile"):
                require(header not in sections)
                sections[header] = []
        elif header in sections and line.lstrip().startswith(":"):
            sections[header].append(line)

    def projects(name):
        rows = sections.get(f"[runtime :{name} debug]")
        require(rows is not None and len(rows) == len(set(rows)))
        require(all(re.fullmatch(r":[\w-]+", row) for row in rows))
        return {row[1:] for row in rows}

    modules = projects(module + "@androidTest")
    if module == "androidApp":
        modules.add(module)
        modules.update(projects(module))
    require(module in modules)
    for name in modules:
        # The JVM fixture is packaged into the test APK and has no variant.
        if name == "fake-frigate":
            require("[compile :fake-frigate]" in sections)
        else:
            require(f"[compile :{name} debug]" in sections)
            require(projects(name) <= modules)
    return modules


def production_classes(base):
    def failed(error):
        raise error

    found = False
    for compiler in ("kotlin", "javac"):
        folder = base / compiler
        require(not folder.is_symlink())
        if not folder.exists():
            continue
        require(folder.is_dir() and folder.resolve(strict=True) == folder)
        for directory, children, files in os.walk(folder, onerror=failed):
            require(not any((Path(directory) / child).is_symlink() for child in children))
            for file in files:
                if file.endswith(".class"):
                    path = Path(directory) / file
                    require(path.is_file() and not path.is_symlink())
                    with path.open("rb") as stream:
                        require(stream.read(4) == b"\xca\xfe\xba\xbe")
                    yield ".".join(path.relative_to(folder).with_suffix("").parts), path
                    found = True
    require(found)


def resource_files(root, name, tested):
    # AxiomCanonicalHasher.RepoWalk recognizes packaged inputs by source path.
    # DynamicAtoms also looks up Java resources and schemas by path suffix.
    require(name.lower() != "build")
    candidates = (root / name, root / "features" / name)
    require(not any(path.is_symlink() for path in candidates))
    module, = [path for path in candidates if path.is_dir()]
    model = module / "tandoor.xdl"
    require(module.resolve(strict=True) == module and model.is_file() and not model.is_symlink())

    def directory(path):
        require(not path.is_symlink())
        if not path.exists():
            return False
        require(path.is_dir())
        return True

    def files(path):
        for child in path.iterdir():
            require(not child.is_symlink())
            if child.is_dir():
                require(child.name.lower() not in {"build", ".gradle", ".tandoor", ".kiln"})
                yield from files(child)
            else:
                require(child.is_file() and child.suffix.lower() not in {".class", ".dex", ".apk", ".aar", ".jar"})
                yield child

    # shared's device tests use ../database/schemas as a resource directory.
    if directory(module / "schemas"):
        yield from files(module / "schemas")
    src = module / "src"
    if not directory(src):
        return
    sets = ["main"] if name == "fake-frigate" else ["main", "debug", "commonMain", "androidMain"]
    if tested:
        sets.extend(["commonTest", "androidDeviceTest", "androidTest", "androidTestDebug",
                     "uiTest", "integrationTest", "journeysTest"])
    for source_set in sets:
        base = src / source_set
        if not directory(base):
            continue
        manifest = base / "AndroidManifest.xml"
        require(not manifest.is_symlink())
        if manifest.exists():
            require(manifest.is_file())
            yield manifest
        for kind in ("assets", "res", "resources", "composeResources", "jniLibs"):
            if directory(base / kind):
                yield from files(base / kind)
        # Service descriptors below resources/ are already included above.
        meta = base / "META-INF"
        if directory(meta) and directory(meta / "services"):
            yield from files(meta / "services")


def copy_input(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as src, target.open("xb") as dst:
        shutil.copyfileobj(src, dst)


@contextmanager
def stage(suite):
    root = Path.cwd()
    lock = root / "tandoor.lock"
    require(not lock.is_symlink() and suite in inventory())
    # Both package filters execute the same APK and can use shared helpers.
    names = ["app", "journeys"] if suite in ("app", "journeys") else [suite]
    module = "androidApp" if suite == "e2e" else names[0]
    tests = runner.strict_compiled_classes(names, native=True)
    classes = {}
    for cls, owners in tests.items():
        # Exactly one APK was requested, including for app and journeys.
        path, = owners.values()
        classes[cls] = path
    # Engine::at uses the build variant for all dependencies, even the
    # JVM fixture whose lock section has no variant.
    modules = runtime_modules(lock.read_text(), module)
    for name in modules:
        for cls, path in production_classes(root / ".tandoor/debug" / name):
            require(cls not in classes)
            classes[cls] = path

    with TemporaryDirectory() as tmp:
        repo = Path(tmp).resolve()
        for cls, source in classes.items():
            parts = cls.split(".")
            require(all(parts))
            relative = Path(*parts).with_suffix(".class")
            require(source.is_relative_to(root) and source.parts[-len(parts):] == relative.parts)
            copy_input(source, repo / "build/classes" / relative)
        for name in modules:
            for source in resource_files(root, name, tested=name == module):
                copy_input(source, repo / source.relative_to(root))
        yield repo


def check_stage(suite, rows):
    with stage(suite) as repo:
        folder = repo / "build/classes"
        staged = {digest(".".join(path.relative_to(folder).with_suffix("").parts))
                  for path in folder.rglob("*.class")}
        require(all(row[0] in staged for row in rows))
        return len(staged)


def check_stages(reports):
    # Copying the classes takes one or two seconds per suite, and no suite needs another's.
    with ProcessPoolExecutor(min(4, len(reports))) as pool:
        return sum(pool.map(check_stage, reports, reports.values()))


def main():
    try:
        # collect verifies each executed class belongs only to its reported
        # suite, including the two logical suites sharing the app test APK.
        reports = collect("native", os.environ["GITHUB_SHA"], Path("apksim-results"))["reports"]
        total = check_stages(reports)
    except (OSError, RuntimeError, ET.ParseError, ValueError, TypeError, AttributeError, LookupError):
        print("Native device class staging check failed", file=sys.stderr)
        return 1
    print(f"Verified {len(reports)} suites and {total} staged class copies")
    return 0


if __name__ == "__main__":
    sys.exit(main())
