"""Allow startup model reuse only for edits to existing Android runtime Kotlin files."""
import hashlib
import re
import subprocess


# Reviewed at d5926e3f64190dbe136c164fd258bdc748cd0664. Check configuration-time
# source reads before updating this pin. The preview scanner runs as a task
# action, outside benchmarkRelease model extraction.
CONFIG_SHA256 = "f1597a1c1fd0f319f9c829bc7152e18c21bc1700166154a791730ed10a0562bb"

KMP = rb"(?:app|core-data|core-model|database|icons|kit|shared|features/(?:atlas|car3d|charging|finance|fitness|home|packages|weather))"
SOURCE = re.compile(
    rb"(?:androidApp/src/main|" + KMP + rb"/src/(?:commonMain|androidMain))"
    rb"/kotlin/(?:[A-Za-z0-9_]+/)*[A-Za-z0-9_]+(?:\.android)?\.kt"
)
MODIFIED = re.compile(rb":100644 100644 ([0-9a-f]{40}) ([0-9a-f]{40}) M")


def _git(source, env, *args):
    return subprocess.check_output(
        ["git", "--no-replace-objects", *args], cwd=source,
        env=dict(env, GIT_NO_LAZY_FETCH="1"), timeout=30,
        stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


def configuration(source, env, base):
    # Hash exact NUL-terminated records, including modes, object IDs and paths.
    records = _git(source, env, "ls-tree", "-r", "-z", base).split(b"\0")
    if records.pop() or not records:
        raise ValueError
    digest = hashlib.sha256()
    for record in records:
        meta, _, path = record.partition(b"\t")
        if not path:
            raise ValueError
        parts = path.split(b"/")
        if (parts[-1] in (b"gradlew", b"gradlew.bat", b"gradle.properties", b".gitattributes",
                          b"compose_stability_config.conf")
                or path.endswith((b".gradle", b".kts", b".versions.toml"))
                or any(part in (b"gradle", b"buildSrc", b"build-logic") for part in parts)):
            if not re.fullmatch(rb"100(?:644|755) blob [0-9a-f]{40}", meta):
                raise ValueError
            digest.update(record + b"\0")
    return digest.hexdigest()


def eligible(source, env, base, head):
    """Any uncertainty chooses independent imports, including missing Git history."""
    if base == head or not all(isinstance(sha, str) and re.fullmatch("[0-9a-f]{40}", sha)
                               for sha in (base, head)):
        return False
    try:
        raw = _git(source, env, "diff-tree", "--no-renames", "-r", "--raw", "-z",
                   "--no-abbrev", "--ignore-submodules=none", base, head, "--")
        records = raw.split(b"\0")
        if records.pop() or not records or len(records) % 2:
            return False
        for header, path in zip(records[::2], records[1::2]):
            match = MODIFIED.fullmatch(header)
            if (not match or match[1] == match[2] or b"0" * 40 in match.groups()
                    or not SOURCE.fullmatch(path)):
                return False
        return configuration(source, env, base) == CONFIG_SHA256
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
