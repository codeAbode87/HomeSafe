"""Match locked host suites to compiled JUnit 4 declarations after tandoor_hosts.verify."""
from collections import Counter
import os
from pathlib import Path
import re
import xml.etree.ElementTree as ET

if __package__:
    from . import tandoor_device_methods as methods
    from .tandoor_hosts import host_output
else:
    import tandoor_device_methods as methods
    from tandoor_hosts import host_output


def require(condition):
    if not condition:
        raise ValueError("Missing, ambiguous or inconsistent host method evidence")


def regular(path):
    require(not path.is_symlink() and path.is_file() and path.stat().st_nlink == 1)


def unreadable(error):
    raise error


def compiled(module):
    # A subclass with no @Test of its own has no JUnit descriptor. Track every
    # immediate parent so even a chain of subclasses cannot hide inherited tests.
    parents = set()
    test_classes = set()
    seen = set()
    expected = Counter()
    for kind in ("kotlin", "javac"):
        folder = module / kind
        require(not folder.is_symlink())
        if not folder.exists():
            continue
        require(folder.is_dir())
        for parent, dirs, files in os.walk(folder, onerror=unreadable):
            directory = Path(parent)
            for name in dirs:
                require(not (directory / name).is_symlink())
            for name in files:
                path = directory / name
                regular(path)
                if not name.endswith(".class"):
                    continue
                parts = path.relative_to(folder).with_suffix("").parts
                require(all("." not in part for part in parts))
                owner = ".".join(parts)
                require(owner not in seen)
                seen.add(owner)
                with path.open("rb") as stream:
                    data = stream.read(methods.MAX_CLASS + 1)
                require(len(data) <= methods.MAX_CLASS and data.startswith(b"\xca\xfe\xba\xbe"))
                reader = methods.Reader(data)
                reader.read(8)  # magic and version
                strings, classes = methods.constants(reader)
                reader.read(2)  # access
                binary = strings[classes[reader.number()]]
                require(binary == owner.replace(".", "/").encode("utf-8"))
                parents.add(strings[classes[reader.number()]])
                if methods.TEST in data:
                    test_classes.add(binary)
                    expected.update((owner, test) for test in methods.declared(path, owner, host=True))
    require(expected and parents.isdisjoint(test_classes))
    return expected


def executed(folder):
    actual = Counter()
    for path in folder.iterdir():
        regular(path)
        require(path.match("TEST-*.xml"))
        suite = ET.parse(path).getroot()
        owner = suite.get("name")
        cases = suite.findall("testcase")
        require(owner and path.name == f"TEST-{owner}.xml" and cases)
        require(len(cases) == len(suite.findall(".//testcase")))
        for case in cases:
            require(case.get("classname") == owner and case.get("name"))
            actual[owner, case.get("name")] += 1
    return actual


def verify(root: Path, report: dict) -> int:
    """Require one result per declared method in its own module, without loading classes."""
    try:
        root = root.resolve(strict=True)
        lock = root / "tandoor.lock"
        regular(lock)
        names = re.findall(r"^\[compile (:[^ ]+)@test(?: (?:\w+ )*debug(?: \w+)*)?\]$", lock.read_text(), re.M)
        pending = set(names)
        require(pending and len(names) == len(pending))
        total = 0
        for entry in report["modules"]:
            name = entry["module"]
            require(name in pending and re.fullmatch(r":[\w-]+", name))
            pending.remove(name)
            module = host_output(root, False) / (name[1:] + "@test")
            results = module / "results"
            require(root / entry["xml"] == results and results.resolve(strict=True) == results)
            expected = compiled(module)
            require(expected == executed(results) and len(expected) == entry["passed"])
            total += len(expected)
        require(not pending and total == report["passed"])
        return total
    except (OSError, ET.ParseError, TypeError, KeyError, RuntimeError):
        raise ValueError("Invalid host method evidence") from None
