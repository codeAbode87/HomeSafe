"""Select the Tandoor jobs a pull request or branch needs from what it changes."""
import os
from pathlib import PurePosixPath
import subprocess


def build_logic(path):
    # A root or module's build logic can itself contain src/. Stop at ordinary
    # application sources before mistaking a package named plugins for a build.
    for directory in path.parts[:-1]:
        if directory == "src":
            break
        if directory in ("gradle", "buildSrc", "build-logic", "build-plugin", "plugins"):
            return True
    return False


def checks(paths):
    native = preview = model = False
    for path in paths:
        file = PurePosixPath(path)
        name = file.name
        wiring = path in (".github/workflows/ci.yml", "scripts/ci/tandoor_checks.py",
                          "scripts/ci/test_tandoor_checks.py")
        if wiring or path in ("androidApp/build.gradle.kts", "gradle/libs.versions.toml"):
            preview = True
        # Gradle configures the whole build before the Android graph is selected.
        if (wiring or path in (".github/workflows/tandoor-native.yml", "gradlew", "gradlew.bat", "tandoor.lock")
                or name in ("tandoor.xdl", "gradle.properties", "gradle.lockfile", "versions.properties",
                            "refreshVersions-extra-rules.txt")
                or name.endswith((".gradle", ".gradle.kts"))
                or build_logic(file)):
            model = True
        if (path.startswith("config/greenlight/")
                or path in ("androidApp/lint-baseline.xml", "greenlight.toml",
                            ".github/workflows/build-runner.yml",
                            "scripts/ci/apksim-device-tests.py")
                or (path.startswith("scripts/ci/") and "tandoor" in name and name.endswith(".py"))):
            native = True
        if (path in (".github/workflows/tandoor-preview.yml", "androidApp/proguard-rules.pro")
                or path.startswith("androidApp/src/preview/")
                or (path.startswith("scripts/ci/") and name.endswith("tandoor_preview.py"))):
            preview = True
    return native or model, preview, model


def base(event):
    # A pull request's checkout is its merge with main. A run started on a branch is only the branch.
    if event == "pull_request":
        return "HEAD^1"
    return subprocess.check_output(["git", "merge-base", "origin/main", "HEAD"], text=True).strip()


if __name__ == "__main__":
    # Include both sides of renames, even beyond GitHub's PR file-list limit.
    diff = subprocess.check_output(["git", "diff", "--name-only", "--no-renames", "-z",
                                    base(os.environ["GITHUB_EVENT_NAME"]), "HEAD", "--"])
    native, preview, model = checks(os.fsdecode(name) for name in diff.split(b"\0") if name)
    print(f"native={str(native).lower()}")
    print(f"preview={str(preview).lower()}")
    print(f"model={str(model).lower()}")
