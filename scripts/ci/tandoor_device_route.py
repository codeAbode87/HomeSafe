"""Limit full native device substitution to known source-only PR merge diffs."""
import re
import subprocess

# Only modules in the current Android runtime closure. Unknown source sets,
# fixtures and any device test changes retain Gradle assembly and Axiom.
KMP = rb"(?:app|core-data|core-model|database|icons|kit|shared|features/(?:atlas|car3d|charging|finance|fitness|home|packages|weather))"
SOURCE = re.compile(
    rb"(?:androidApp/src/main|" + KMP + rb"/src/(androidMain|commonMain|androidHostTest|commonTest))"
    rb"/(?:java|kotlin)/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+\.(?:kt|java)"
)
DOC = re.compile(rb"docs/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_.-]+\.md")


def eligible(raw):
    # Raw records preserve modes and both object IDs, without decoding or
    # splitting paths on whitespace. Never accept symlinks or mode changes.
    records = raw.split(b"\0")
    if records.pop() or len(records) % 2:
        return False
    production = False
    for header, path in zip(records[::2], records[1::2]):
        if not re.fullmatch(rb":(?:100644 100644 [0-9a-f]{40} [0-9a-f]{40} M|000000 100644 0{40} [0-9a-f]{40} A)", header):
            return False
        if DOC.fullmatch(path):
            continue
        match = SOURCE.fullmatch(path)
        if not match:
            return False
        production |= match[1] not in (b"androidHostTest", b"commonTest")
    return production


def route():
    try:
        def git(*args):
            return subprocess.check_output(["git", *args], stderr=subprocess.DEVNULL)

        parents = git("rev-list", "--parents", "-1", "HEAD").split()
        if len(parents) != 3 or len(set(parents)) != 3:
            return False
        diff = git("diff", "--raw", "--no-abbrev", "--no-renames", "--no-ext-diff",
                   "--ignore-submodules=none", "-z", "HEAD^1", "HEAD", "--")
        return eligible(diff) and git("rev-parse", "HEAD").strip() == parents[0]
    except (OSError, subprocess.SubprocessError):
        return False


if __name__ == "__main__":
    print("device-full=" + str(route()).lower())
