"""Check local Axiom selection and mutate one disposable native checkout only."""
import hashlib
from collections import Counter
from pathlib import Path
import re
import sys

PACKAGE = "com.meticulouscreations.homesafe.domain.model"
EXPECTED = PACKAGE + ".ClipRangeTest#aDetectionIsHeldWithABeatEitherSide"
CONTROL_CLASS = EXPECTED.split("#")[0]
SOURCE = Path("core-model/src/commonMain/kotlin") / PACKAGE.replace(".", "/") / "ClipRange.kt"
TEST = Path("core-model/src/commonTest/kotlin") / PACKAGE.replace(".", "/") / "ClipRangeTest.kt"


def require(condition):
    if not condition:
        raise ValueError("Invalid Axiom control")


def edit(root):
    source = root / SOURCE
    test = root / TEST
    require(source.resolve(strict=True) == source and test.resolve(strict=True) == test)
    require(hashlib.sha256(source.read_bytes()).hexdigest() ==
            "0d81650f294375a83c6042365272bfcf243741ad533c415119753c317ee58c29")
    require(hashlib.sha256(test.read_bytes()).hexdigest() ==
            "84009f9aa14d33d6b68d94d5efd993dce59bc83748b67bc50c40de66c7ed4582")
    text = source.read_text()
    before = "val from = startEpochSeconds - ClipLimits.MOMENT_LEAD_IN_SECONDS"
    require(text.count(before) == 1)
    source.write_text(text.replace(before, before + " + 1.0"))


# Axiom 0.14 SelectionCosts assigns each selected ID one primary reason.
REASONS = ("code-change", "file-or-resource-change", "jar-change", "task-change",
           "discovery", "previous-failure", "empty-witness", "unsealed")


def lines(path):
    require(path.resolve(strict=True) == path and path.is_file() and path.stat().st_nlink == 1)
    return path.read_text().splitlines()


def reason_summary(path, count):
    header, *rows = lines(path)
    require(header == "tasks\treason\tlane\tselected\thistorical_us")
    totals = Counter()
    for row in rows:
        tasks, reason, lane, selected, duration = row.split("\t")
        require(tasks and reason in REASONS and lane in ("fast", "heavy"))
        require(re.fullmatch("[0-9]+", selected) and re.fullmatch("[0-9]+", duration))
        totals[reason] += int(selected)
    require(sum(totals.values()) == count)
    # Never emit task names, test IDs, raw fields or exception messages.
    return ", ".join(f"{reason}={totals[reason]}" for reason in REASONS if totals[reason])


def read_ids(path):
    ids = lines(path)
    require(len(ids) == len(set(ids)))
    for case in ids:
        require(case.isprintable() and case == case.strip())
        if case.startswith("[engine:"):
            require(re.fullmatch(r"\[engine:[\w.-]+\](?:/\[[\w.-]+:[^\[\]]+\])+", case))
        else:
            cls, _, method = case.partition("#")
            require(re.fullmatch(r"[\w$]+(?:\.[\w$]+)*", cls))
            require(method.strip() and method == method.strip() and "#" not in method)
    return set(ids)


def selection(scratch, edited):
    unchanged = read_ids(scratch / "unchanged.txt")
    require(all(CONTROL_CLASS not in case for case in unchanged))
    if edited:
        selected = read_ids(scratch / "edited.txt")
        require(unchanged < selected and EXPECTED in selected)
        summary = reason_summary(scratch / "edited.reasons.tsv", len(selected))
        print(f"Edited selection included the affected test ({len(selected)} selected, {summary})")
    else:
        summary = reason_summary(scratch / "unchanged.reasons.tsv", len(unchanged))
        if unchanged:
            print(f"::warning::{len(unchanged)} unrelated tests selected on unchanged inputs ({summary})")
        else:
            print("Unchanged selection was empty")


def main(argv):
    try:
        command, directory = argv
        scratch = Path(directory).resolve(strict=True)
        require(scratch.name.startswith("host-inventory.") and Path.cwd() == scratch / "native")
        if command == "edit":
            edit(Path.cwd())
        else:
            require(command in ("unchanged", "edited"))
            selection(scratch, command == "edited")
    except (OSError, ValueError, RuntimeError):
        print("Axiom selection control failed", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
