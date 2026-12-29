"""Compare fresh full sharded and one-process apksim result directories."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

if __package__:
    from .tandoor_device_parity import inventory, read_suite
    from .tandoor_host_parity import read_json, require
else:
    from tandoor_device_parity import inventory, read_suite
    from tandoor_host_parity import read_json, require


def check_summary(path, sizes, one_process):
    # The runner counts unique class/method pairs within each suite. Only XML
    # preserves repeated executions. A selected run also adds a footer.
    lines = path.read_text().splitlines()
    heading = "### Device tests on apksim" + (", each suite in one process" if one_process else "")
    require(lines[:4] == [
        heading, "",
        "| Suite | Tests | Passed | Failed | Flaky (passed on a rerun) | Skipped | Wall time |",
        "|---|---|---|---|---|---|---|",
    ])
    rows = []
    for line in lines[4:]:
        row, elapsed = line.rsplit(" | ", 1)
        require(re.fullmatch(r"[0-9]+ s \|", elapsed))
        rows.append(row)
    require(rows and rows[-1] == f"| **all** | {sum(sizes.values())} | | 0 | 0 |")
    require(sorted(rows[:-1]) == sorted(f"| {name} | {n} | {n} | 0 | 0 | 0" for name, n in sizes.items()))


def collect(folder, names, one_process):
    require(folder.is_dir() and not folder.is_symlink())
    expected = {"results.json", "summary.md"} | {f"{name}.xml" for name in names}
    allowed = expected | {f"{name}.log" for name in names}
    files = list(folder.iterdir())
    require(all(not path.is_symlink() and path.is_file() for path in files))
    require(expected <= {path.name for path in files} <= allowed)

    cases = Counter()
    outcomes = {}
    sizes = {}
    for name in names:
        rows = read_suite(folder / f"{name}.xml")
        sizes[name] = len({key for _, key, _, _ in rows})
        # Only the sharded run splits :app's integration package out.
        suite = "app" if name == "journeys" else name
        for _, key, failed, retries in rows:
            require(not failed and not retries)
            cases[suite, key] += 1
            outcomes[key] = "passed"
    require(read_json(folder / "results.json") == outcomes)
    check_summary(folder / "summary.md", sizes, one_process)
    return cases


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sharded", type=Path, required=True)
    parser.add_argument("--one-process", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        names = set(inventory())
        sharded = collect(args.sharded, names, False)
        single = collect(args.one_process, names - {"journeys"}, True)
    except (OSError, ET.ParseError, ValueError, LookupError, RecursionError):
        print("Nightly comparison blocked by invalid or incomplete evidence", file=sys.stderr)
        return 1
    counts = dict(suites=len(names) - 1, matched=sum((sharded & single).values()),
                  missing=sum((sharded - single).values()), extra=sum((single - sharded).values()))
    print(json.dumps(counts, sort_keys=True))
    return int(sharded != single)


if __name__ == "__main__":
    sys.exit(main())
