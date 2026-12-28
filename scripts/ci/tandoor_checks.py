"""Select the Tandoor jobs a pull request or branch needs from what it changes."""
import os
from pathlib import PurePosixPath
import subprocess


def checks(paths):
    native = preview = False
    for path in paths:
        name = PurePosixPath(path).name
        if path in (".github/workflows/ci.yml", "scripts/ci/tandoor_checks.py",
                    "scripts/ci/test_tandoor_checks.py", "androidApp/build.gradle.kts",
                    "gradle/libs.versions.toml"):
            native = preview = True
        if (name == "tandoor.xdl" or name.endswith(".gradle.kts")
                or path.startswith("config/greenlight/")
                or path in ("tandoor.lock", "androidApp/lint-baseline.xml", "greenlight.toml",
                            ".github/workflows/tandoor-native.yml", ".github/workflows/build-runner.yml",
                            "scripts/ci/apksim-device-tests.py")
                or (path.startswith("scripts/ci/") and "tandoor" in name and name.endswith(".py"))):
            native = True
        if (path in (".github/workflows/tandoor-preview.yml", "androidApp/proguard-rules.pro")
                or path.startswith("androidApp/src/preview/")
                or (path.startswith("scripts/ci/") and name.endswith("tandoor_preview.py"))):
            preview = True
    return native, preview


def base(event):
    # A pull request's checkout is its merge with main. A run started on a branch is only the branch.
    if event == "pull_request":
        return "HEAD^1"
    return subprocess.check_output(["git", "merge-base", "origin/main", "HEAD"], text=True).strip()


if __name__ == "__main__":
    # Include both sides of renames, even beyond GitHub's PR file-list limit.
    diff = subprocess.check_output(["git", "diff", "--name-only", "--no-renames", "-z",
                                    base(os.environ["GITHUB_EVENT_NAME"]), "HEAD", "--"])
    native, preview = checks(os.fsdecode(name) for name in diff.split(b"\0") if name)
    print(f"native={str(native).lower()}")
    print(f"preview={str(preview).lower()}")
