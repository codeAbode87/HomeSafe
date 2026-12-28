"""Select PR-only Tandoor jobs from the merge tree relative to its base."""
import os
from pathlib import PurePosixPath
import subprocess


def checks(paths):
    native = preview = False
    for path in paths:
        name = PurePosixPath(path).name
        if path in (".github/workflows/ci.yml", "scripts/ci/tandoor_checks.py",
                    "scripts/ci/test_tandoor_checks.py", "androidApp/build.gradle.kts"):
            native = preview = True
        if (name == "tandoor.xdl" or name.endswith(".gradle.kts")
                or path in ("tandoor.lock", "gradle/libs.versions.toml",
                            ".github/workflows/tandoor-native.yml", ".github/workflows/build-runner.yml")
                or (path.startswith("scripts/ci/") and "tandoor" in name and name.endswith(".py"))):
            native = True
        if (path == ".github/workflows/tandoor-preview.yml" or path.startswith("androidApp/src/preview/")
                or (path.startswith("scripts/ci/") and name.endswith("tandoor_preview.py"))):
            preview = True
    return native, preview


if __name__ == "__main__":
    # Include both sides of renames, even beyond GitHub's PR file-list limit.
    diff = subprocess.check_output(["git", "diff", "--name-only", "--no-renames", "-z", "HEAD^1", "HEAD", "--"])
    native, preview = checks(os.fsdecode(name) for name in diff.split(b"\0") if name)
    print(f"native={str(native).lower()}")
    print(f"preview={str(preview).lower()}")
