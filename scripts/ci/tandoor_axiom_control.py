"""Check local Axiom selection and mutate one disposable native checkout only."""
import hashlib
from pathlib import Path
import sys

PACKAGE = "com.meticulouscreations.homesafe.domain.model"
EXPECTED = PACKAGE + ".ClipRangeTest#aDetectionIsHeldWithABeatEitherSide"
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


def selection(path, edited):
    require(path.is_file() and not path.is_symlink())
    ids = path.read_text().splitlines()
    for case in ids:
        cls, _, method = case.partition("#")
        require((cls.strip() and method.strip()) or case.startswith("[engine:"))
    if edited:
        require(EXPECTED in ids)
        print(f"Edited selection included the affected test ({len(ids)} selected)")
    elif ids:
        print(f"::warning::{len(ids)} tests selected on unchanged inputs")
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
            selection(scratch / (command + ".txt"), command == "edited")
    except (OSError, ValueError, RuntimeError):
        print("Axiom selection control failed", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
