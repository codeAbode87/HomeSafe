"""Plan nonempty Android CLI shards and verify their reports before publishing."""
import json
from pathlib import Path
import re
import shutil
import sys

ROOT = Path("androidApp/src/journeysTest")
# Median agent seconds from 52701087609, 52584060353, 52142481599, 51976783550.
SECONDS = {"settings": 118, "moments": 96, "camera-detail": 94, "sign-in": 77, "wrong-password": 54}


def inventory(root=ROOT):
    names = []
    for path in sorted(root.rglob("*.journey.xml")):
        name = path.name.removesuffix(".journey.xml")
        if (path.parent != root or not path.is_file() or path.is_symlink()
                or not re.fullmatch(r"[A-Za-z0-9_-]+", name) or name == "summary"):
            raise ValueError(f"Unsupported journey path: {path}")
        names.append(name)
    if not names:
        raise ValueError("No Android CLI journeys found")
    return names


def plan(names):
    # Each runner pays the same CLI/image/server setup. Each journey also starts a fresh apksim.
    loads = [0] * 3
    groups = [[], [], []]
    for name in sorted(names, key=lambda n: (-SECONDS.get(n, 95), n)):
        index = loads.index(min(loads))
        groups[index].append(name)
        loads[index] += SECONDS.get(name, 95) + 4
    return [{"id": i, "names": group} for i, group in enumerate(groups, 1) if group]


def merge(shards, source, dest):
    dest.mkdir()
    rows = []
    complete = True
    for shard in shards:
        folder = source / f"journey-report-{shard['id']}"
        summary = folder / "summary.tsv"
        actual = []
        if summary.is_file():
            for line in summary.read_text().splitlines():
                fields = line.split("\t")
                if (len(fields) != 5 or fields[0] not in shard["names"]
                        or fields[1] not in ("pass", "fail") or not all(v.isdecimal() for v in fields[2:])):
                    raise ValueError("Invalid journey report")
                actual.append(fields[0])
                rows.append(fields)
                complete &= fields[1] == "pass" and fields[2] == fields[3]
        complete &= sorted(actual) == sorted(shard["names"])
        for name in shard["names"]:
            for suffix in (".md", ".log", ".logcat", ".apksim.log"):
                file = folder / (name + suffix)
                if file.is_file():
                    shutil.copyfile(file, dest / file.name)
    (dest / "summary.tsv").write_text("".join("\t".join(row) + "\n" for row in sorted(rows)))
    with (dest / "summary.md").open("w") as out:
        print("### Android CLI journeys on apksim\n", file=out)
        print("| Journey | Result | Actions | Seconds |\n|---|---|---|---|", file=out)
        for name, status, passed, total, seconds in sorted(rows):
            result = "✅" if status == "pass" else "❌"
            print(f"| {name} | {result} | {passed}/{total} | {seconds} |", file=out)
        if not complete:
            print("\nOne or more journeys failed or did not report exactly once.", file=out)
    if not complete:
        raise ValueError("Incomplete or failing journey results")


if __name__ == "__main__":
    shards = plan(inventory())
    if sys.argv[1:] == ["plan"]:
        print(json.dumps(shards))
    elif sys.argv[1:] == ["merge"]:
        merge(shards, Path("reports"), Path("results"))
    else:
        sys.exit("Expected plan or merge")
