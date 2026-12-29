"""Limit full native device substitution to supported Android sources, icons, text and Compose assets."""
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys

if __package__:
    from .tandoor_compose_values import encode
    from .tandoor_device_icons import ICON
    from .tandoor_device_strings import FILES, STRING
    from .tandoor_string_link import validate
    from .tandoor_device_sources import PARAMETER_ARITY, SOURCE_PATH, parse
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        from tandoor_compose_values import encode
        from tandoor_device_icons import ICON
        from tandoor_device_strings import FILES, STRING
        from tandoor_string_link import validate
        from tandoor_device_sources import PARAMETER_ARITY, SOURCE_PATH, parse
    finally:
        sys.path.pop(0)

# Only modules in the current Android runtime closure. Unknown source sets,
# fixtures and unsupported device tests retain Gradle assembly and Axiom.
KMP = rb"(?:app|core-data|core-model|database|icons|kit|shared|features/(?:atlas|car3d|charging|finance|fitness|home|packages|weather))"
SOURCE = re.compile(
    rb"(?:androidApp/src/main|" + KMP + rb"/src/(androidMain|commonMain|androidHostTest|commonTest))"
    rb"/(?:java|kotlin)/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+\.(?:kt|java)"
)
DOC = re.compile(rb"docs/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_.-]+\.md")


RESOURCE_ROOT = b"resources/src/commonMain/composeResources"
RESOURCE = re.compile(
    RESOURCE_ROOT + rb"/(?:(?:values|values-es)/[A-Za-z0-9_-]+\.xml"
    rb"|drawable/[A-Za-z0-9_-]+\.(?:xml|jpg)"
    rb"|font/[A-Za-z0-9_-]+\.ttf"
    rb"|files/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+\.(?:bin|car|env|json|txt|webp))"
)


INNER_APP = "shared/src/commonMain/kotlin/com/meticulouscreations/homesafe/ui/screens/InnerApp.kt"


def checked_source(name, oid, limit):
    # Check raw bytes against the merge tree even if the index hides a local edit.
    path = Path.cwd() / name
    if path.resolve(strict=True) != path or not path.is_file():
        raise ValueError
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit or hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest().encode() != oid:
        raise ValueError
    return data


def read_test(name, oid):
    return parse(name, checked_source(name, oid, 256 * 1024))


def inner_apps() -> tuple[str, ...]:
    """Use only the simple enum at the exact revision that supplied the test."""
    sha = os.environ.get("GITHUB_SHA", "")
    if not re.fullmatch("[0-9a-f]{40}", sha) or git("rev-parse", "HEAD").strip() != sha.encode():
        raise ValueError("Unexpected InnerApp revision")
    entry = git("ls-tree", "-z", sha, "--", INNER_APP)
    blob = re.fullmatch(rb"100644 blob ([0-9a-f]{40})\t" + re.escape(INNER_APP.encode()) + rb"\0", entry)
    if not blob:
        raise ValueError("Missing or unsupported InnerApp source")
    data = checked_source(INNER_APP, blob[1], 4096)
    match = re.fullmatch(
        rb"\s*package[ \t]+com\.meticulouscreations\.homesafe\.ui\.screens[ \t]*\r?\n"
        rb"\s*enum\s+class\s+InnerApp\s*\{\s*([A-Z][A-Z0-9_]*(?:\s*,\s*[A-Z][A-Z0-9_]*){1,15})\s*\}\s*",
        data,
    )
    if not match:
        raise ValueError("Unsupported InnerApp declaration")
    names = tuple(name.strip() for name in match[1].decode("ascii").split(","))
    if len(names) != len(set(names)):
        raise ValueError("Duplicate InnerApp entry")
    return names


def eligible(raw, tests=None):
    # Raw records preserve modes and both object IDs, without decoding or
    # splitting paths on whitespace. Never accept symlinks or mode changes.
    records = raw.split(b"\0")
    if records.pop() or len(records) % 2:
        return False
    required = False
    changed = []
    for header, path in zip(records[::2], records[1::2]):
        if not re.fullmatch(rb":(?:100644 100644 [0-9a-f]{40} [0-9a-f]{40} M|000000 100644 0{40} [0-9a-f]{40} A)", header):
            return False
        if DOC.fullmatch(path):
            continue
        if RESOURCE.fullmatch(path) or ICON.fullmatch(path) or STRING.fullmatch(path):
            required = True
            continue
        match = SOURCE.fullmatch(path)
        if match:
            required |= match[1] not in (b"androidHostTest", b"commonTest")
            continue
        if not path.isascii() or not SOURCE_PATH.fullmatch(path.decode()) or len(changed) >= 64:
            return False
        changed.append((path.decode(), header.split()[3]))
    try:
        parsed = [read_test(name, oid) for name, oid in changed]
        if any(cls in PARAMETER_ARITY for _, cls, _ in parsed):
            inner_apps()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):  # symlink loops on Python 3.11
        return False
    if len({cls for _, cls, _ in parsed}) != len(parsed):
        return False
    if tests is not None:
        tests.extend(parsed)
    return required or bool(parsed)


QUALIFY = re.compile(
    rb"(?:\.github/workflows/tandoor-native\.yml|scripts/ci/(?:test_)?tandoor_"
    rb"(?:device_route(?:_workflow)?|device_resources|compose_values)\.py)"
)

QUALIFY_ICONS = re.compile(
    rb"(?:\.github/workflows/tandoor-native\.yml|scripts/ci/(?:test_)?tandoor_"
    rb"(?:device_route(?:_workflow)?|device_icons|icon_link)\.py)"
)


QUALIFY_STRINGS = re.compile(
    rb"(?:\.github/workflows/(?:ci|tandoor-native)\.yml|scripts/ci/(?:test_)?tandoor_"
    rb"(?:device_route(?:_workflow)?|device_strings|string_link)\.py)"
)


def git(*args, data=None):
    return subprocess.check_output(["git", "--no-replace-objects", *args], input=data, stderr=subprocess.DEVNULL,
                                   env=dict(os.environ, GIT_NO_LAZY_FETCH="1"), timeout=30)


def resources_supported(sha):
    # The selector has a sparse checkout. Enumerate every path in Git, but
    # inspect only the values XML blobs materialized by both checkouts.
    tree = git("ls-tree", "-rz", sha, "--", RESOURCE_ROOT)
    entries = tree.split(b"\0")
    if entries.pop() or not 0 < len(entries) <= 4096:
        return False
    values = []
    for entry in entries:
        meta, _, path = entry.partition(b"\t")
        if not re.fullmatch(rb"100644 blob [a-f0-9]{40}", meta) or not RESOURCE.fullmatch(path):
            return False
        if path.startswith(RESOURCE_ROOT + b"/values"):
            values.append(meta.split()[2])
    if not values:
        return True
    request = b"".join(oid + b"\n" for oid in values)
    headers = git("cat-file", "--batch-check", data=request).splitlines()
    sizes = []
    for oid, header in zip(values, headers, strict=True):
        if not header.startswith(oid + b" blob "):
            return False
        size = int(header.split()[2])
        if not 0 < size <= 4 * 1024 * 1024:
            return False
        sizes.append(size)
    if sum(sizes) > 16 * 1024 * 1024:
        return False
    blobs = git("cat-file", "--batch", data=request)
    pos = 0
    for header, size in zip(headers, sizes, strict=True):
        if not blobs.startswith(header + b"\n", pos):
            return False
        pos += len(header) + 1
        if blobs[pos + size:pos + size + 1] != b"\n":
            return False
        try:
            encode(blobs[pos:pos + size])
        except ValueError:
            return False
        pos += size + 1
    return pos == len(blobs)


def strings_supported(sha):
    # Check all five inputs against the merge tree in both the sparse selector
    # and full workspace. Debug overlays can hide values in another file.
    try:
        files = {}
        for entry in git("ls-tree", "-z", sha, "--", *sorted(FILES)).split(b"\0")[:-1]:
            meta, name = entry.split(b"\t", 1)
            key = name.decode("ascii")
            if key not in FILES or not re.fullmatch(rb"100644 blob [0-9a-f]{40}", meta):
                return False
            files[key] = checked_source(key, meta.split()[2], 256 * 1024)
        return files.keys() == FILES and bool(validate(files))
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return False


def decisions(tests=None, expected=None):
    parents = git("rev-list", "--parents", "-1", "HEAD").split()
    if len(parents) != 3 or len(set(parents)) != 3:
        raise ValueError("Expected a PR merge commit")
    if expected is not None and parents[0] != expected:
        raise ValueError("Unexpected PR merge revision")
    diff = git("diff", "--raw", "--no-abbrev", "--no-renames", "--no-ext-diff",
               "--ignore-submodules=none", "-z", "HEAD^1", "HEAD", "--")
    full = eligible(diff, tests)
    paths = diff.split(b"\0")[1::2]
    text = any(STRING.fullmatch(path) for path in paths)
    if full and text and not strings_supported(parents[0]):
        full = False
    changed = any(path.startswith(RESOURCE_ROOT + b"/") for path in paths)
    wiring = any(QUALIFY.fullmatch(path) for path in paths)
    verify = (full and changed) or wiring
    if verify and not resources_supported(parents[0]):
        full = verify = False
    icons = any(QUALIFY_ICONS.fullmatch(path) or (full and ICON.fullmatch(path)) for path in paths)
    strings = (full and text) or any(QUALIFY_STRINGS.fullmatch(path) for path in paths)
    if git("rev-parse", "HEAD").strip() != parents[0]:
        raise ValueError
    return full, verify, icons, strings


def changed_tests():
    """Recheck the exact merge and test sources before granting full device proof."""
    sha = os.environ.get("GITHUB_SHA", "")
    tests = []
    if not re.fullmatch("[0-9a-f]{40}", sha) or not decisions(tests, sha.encode())[0]:
        raise ValueError("Unverified native device test route")
    return tests


def route():
    try:
        return decisions()[0]
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


if __name__ == "__main__":
    if len(sys.argv) == 1:
        print("device-full=" + str(route()).lower())
    elif sys.argv[1:] in (["--resources", "true"], ["--resources", "false"]):
        try:
            full, compose, icons, strings = decisions(expected=os.environ.get("GITHUB_SHA", "").encode())
        except (OSError, ValueError, subprocess.SubprocessError):
            sys.exit("Native device routing could not be confirmed")
        if full != (sys.argv[2] == "true"):
            sys.exit("Native device routing changed")
        checks = (("compose", compose), ("icons", icons), ("strings", strings))
        print("+".join(name for name, needed in checks if needed) or "none")
    else:
        sys.exit("Invalid routing arguments")
