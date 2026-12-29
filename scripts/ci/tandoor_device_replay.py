"""Check a private native selected replay against the full run in the same checkout."""
import argparse
from collections import Counter
from contextlib import redirect_stdout
import io
from pathlib import Path
import re
import subprocess
import sys

from scripts.ci import tandoor_device_parity as parity
from scripts.ci.tandoor_host_parity import read_json, require


def regular(path):
    require(path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1)


def scope(names, requested, baseline):
    # The native runner reads the actual bytecode to decide whether a renamed
    # method needs a class filter, a whole suite, or a conservative full run.
    inputs = [(name, "", "", []) for name in names]
    with redirect_stdout(io.StringIO()):
        chosen, _ = parity.runner.only_selected(inputs, requested, baseline, native=True)
    filters = {}
    for name, _, _, args in chosen:
        require(name in names and name not in filters)
        tokens = set()
        if args:
            require(args[:2] == ["-e", "class"] and args[2])
            parts = re.findall(r"(?:\\.|[^,\\])+", args[2])
            require(",".join(parts) == args[2])
            tokens = {parity.digest(re.sub(r"\\([,\\])", r"\1", part)) for part in parts}
            require(len(tokens) == len(parts))
        filters[name] = tokens
    require(filters.get("e2e") == set())
    return filters


def expected_cases(full, plan):
    requested, baseline = plan / "selected.txt", plan / "suites.tsv"
    regular(requested)
    regular(baseline)
    raw = requested.read_text(encoding="utf-8").splitlines()
    require(len(set(raw)) == len(raw) and all(test.strip() for test in raw))
    selected = {parity.digest(test) for test in raw}
    witnessed = set()
    for line in baseline.read_text(encoding="utf-8").splitlines():
        test, suite, kind = line.split("\t")
        if kind == "witness":
            witnessed.add((suite, parity.digest(test)))
    filters = scope(full["inventory"], requested, baseline)
    expected = {}
    for name, rows in full["reports"].items():
        tokens = filters.get(name)
        chosen = []
        seen = set()
        for cls, key, first, retry in rows:
            included = tokens is not None and (not tokens or cls in tokens or key in tokens)
            # Independently enforce the minimum safety set. A baseline cannot
            # excuse a new test or a test that changed suites.
            if name == "e2e" or key in selected or (name, key) not in witnessed:
                require(included)
            if included:
                seen.update((cls, key))
                chosen.append((cls, key, first, retry))
        if tokens is not None:
            require(chosen and tokens <= seen)
            expected[name] = Counter(chosen)
    return expected


def verify(plan, results, sha):
    require(re.fullmatch("[a-f0-9]{40}", sha))
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], stderr=subprocess.DEVNULL, text=True)
    require(head.strip() == sha)
    reference = Path.cwd() / "apksim-results"
    folders = [reference, plan.absolute(), results.absolute()]
    for folder in folders:
        require(folder.resolve(strict=True) == folder and folder.is_dir())
        require(sum(folder.is_relative_to(other) for other in folders) == 1)
    for folder in (reference, results):
        regular(folder / "results.json")
        for path in folder.glob("*.xml"):
            regular(path)

    full = parity.collect("native", sha, reference)
    parity.validate(full, sha, ("native",))
    expected = expected_cases(full, plan)
    summary, files = {}, set()
    for name, wanted in expected.items():
        path = results / f"{name}.xml"
        files.add(path)
        rows = parity.read_suite(path)
        failures = [key for _, key, failed, _ in rows if failed]
        reruns = {}
        if failures:
            retry = results / f"{name}-rerun.xml"
            files.add(retry)
            repeated = parity.read_suite(retry)
            require(Counter(key for _, key, *_ in repeated) == Counter(failures))
            for _, key, failed, attempts in repeated:
                require(not failed and key not in reruns)
                reruns[key] = attempts
        observed = Counter()
        for cls, key, failed, attempts in rows:
            summary[key] = "flaky" if failed else "passed"
            observed[parity.digest(cls), parity.digest(key), attempts, reruns[key] if failed else None] += 1
        require(observed == wanted)
    require(files == set(results.glob("*.xml")) and read_json(results / "results.json") == summary)
    total = sum(map(len, full["reports"].values()))
    return sum(counts.total() for counts in expected.values()), total


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--sha", required=True)
    args = parser.parse_args(argv)
    try:
        executed, total = verify(args.plan, args.results, args.sha)
    except (Exception, SystemExit):
        print("Native device replay verification failed", file=sys.stderr)
        return 1
    mode = "narrowed" if executed < total else "full coverage, no narrowing"
    print(f"Verified {executed} of {total} native device cases including all E2Es ({mode})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
