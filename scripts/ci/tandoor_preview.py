"""Build HomeSafe's preview APK from the tracked Tandoor model and check what is in it.

The delivered APK is the `preview` build type of the committed tandoor.xdl and tandoor.lock,
built without Gradle in its own clone. The build has no release signing keys, Play
credentials or Firebase configuration, and nothing here publishes. The hosted gate also opts
into headless first-frame and offline notification checks after the static ones.

- package `com.meticulouscreations.homesafe.preview`
- `versionName` `<appVersionBase>.<PR>-preview`, or `<appVersionBase>-preview` without a PR
- `androidApp/src/preview/res`: "HomeSafe Preview" and the violet launcher icon
- signed with the committed public `androidApp/debug-signing.ks`

Unverified runtime limits:
- Device installation, on-device launch, UI flows, crash symbolication, live push
  delivery, and backend/Firebase integrations are not verified.
- Passing this check does not publish, distribute, or authorize any release.
"""

import argparse
from collections import Counter
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile
import zlib

if __package__:
    from . import release_manifest
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import release_manifest

APKSIM_IMAGE = "ghcr.io/aglose/apksim:0.104.0"
# apksim Host marks the first render on stderr before --exit-after-first-frame.
# Timing.mark without verbose CPU counters uses "[apksim] %-20s %6d ms".
FIRST_FRAME = re.compile(rb"^\[apksim\] +first-frame +[0-9]+ ms$", re.MULTILINE)

DEFAULT_PREVIEW_PACKAGE = "com.meticulouscreations.homesafe.preview"
# Public Play upload certificate fingerprint from .github/workflows/ci.yml.
# Preview builds are credential-free and must NEVER be signed with this upload key.
PLAY_UPLOAD_CERT_SHA256 = "f2fe3d2ca80efeb11dcb1bc82dc3e014c84272e411f4863949423f5287cdcfa0"

PUBLIC_DEBUG_CERT_SHA256 = "331b24685b4c1f409e201e87e714d5804aee82abb55715f8f84f867e6ff9f8d3"
DEBUG_KEYSTORE_REL = Path("androidApp/debug-signing.ks")
DEBUG_KEY_ALIAS = "androiddebugkey"
DEBUG_KEY_PASSWORD = "android"
PREVIEW_STRINGS_REL = Path("androidApp/src/preview/res/values/strings.xml")
PREVIEW_ICON_BG_REL = Path("androidApp/src/preview/res/drawable/ic_launcher_background.xml")
MAIN_STRINGS_REL = Path("androidApp/src/main/res/values/strings.xml")
MAIN_ICON_BG_REL = Path("androidApp/src/main/res/drawable/ic_launcher_background.xml")

FORBIDDEN_CHECKOUT_ENTRIES = (
    "keystore.properties",
    "local.credentials.properties",
    "local.properties",
    "androidApp/google-services.json",
    "androidApp/keystore",
    ".tandoor",
)
ALLOWED_PREVIEW_ENV_KEYS = frozenset({
    "ORG_GRADLE_PROJECT_versionCode",
    "ORG_GRADLE_PROJECT_appVersionBase",
})
SAFE_BASE_ENV_KEYS = (
    "PATH",
    "JAVA_HOME",
    "ANDROID_HOME",
    "ANDROID_SDK_ROOT",
    "LANG",
    "TANDOOR_CMDLINE_TOOLS",
)

PACKAGE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+$")
COLOR_HEX_RE = re.compile(r"^#?(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
APK_DEX_RE = re.compile(r"^classes(?:([2-9]|[1-9][0-9]+))?\.dex$")
APK_LIB_RE = re.compile(r"^lib/([^/]+)/[^/]+\.so$")
APK_SERVICE_RE = re.compile(r"^META-INF/services/([^/]+)$")
PROFILE_ENTRY = "assets/dexopt/baseline.prof"
PROFILE_META_ENTRY = "assets/dexopt/baseline.profm"

FRAMEWORK_COMPONENT_PREFIXES = ("android.", "com.android.internal.")
ABIS = {"arm64-v8a", "armeabi-v7a", "x86", "x86_64"}

UNVERIFIED_RUNTIME_LIMITS = (
    "Device installation, on-device launch, UI flows, release crash symbolication, live push delivery, and backend/Firebase integrations are not verified.",
    "Preview builds use the repository's public debug signing key and never exercise Play upload signing, Play App Signing, or AAB split delivery.",
    "No release artifact is published or distributed; passing this check does not authorize publication.",
)

MAX_VERSION_CODE = 2147483647


class Blocked(Exception):
    """A refusal with redacted fixed labels and counts."""


# ---- Validation & property parsing ----

def normalize_preview_colors(colors):
    normalized = [color.lstrip("#").lower() for color in colors]
    return tuple(dict.fromkeys(color if len(color) == 8 else f"ff{color}" for color in normalized))


def validate_version_inputs(version_code=1, release_pr=None):
    if isinstance(version_code, bool) or not isinstance(version_code, int) or not (1 <= version_code <= MAX_VERSION_CODE):
        raise Blocked("invalid preview versionCode")
    if release_pr is not None:
        if isinstance(release_pr, bool) or not isinstance(release_pr, int) or release_pr < 1:
            raise Blocked("invalid preview releasePr")
    return version_code, release_pr


def parse_java_properties(text):
    props = {}
    lines = text.splitlines()
    idx = 0
    while idx < len(lines):
        line = lines[idx].lstrip()
        idx += 1
        if not line or line[0] in ("#", "!"):
            continue
        while (len(line) - len(line.rstrip("\\"))) % 2 == 1:
            line = line[:-1]
            if idx < len(lines):
                line += lines[idx].lstrip()
                idx += 1
            else:
                break
        escaped = False
        split_at = len(line)
        for pos, ch in enumerate(line):
            if not escaped and (ch in ("=", ":") or ch.isspace()):
                split_at = pos
                break
            escaped = ch == "\\" and not escaped
        key = line[:split_at].strip()
        val = line[split_at:].lstrip()
        if val and val[0] in ("=", ":"):
            val = val[1:].lstrip()
        if key:
            props[key] = val
    return props


def _read_app_name_from_strings_xml(path, label):
    if not path.is_file() or path.is_symlink():
        raise Blocked(f"missing {label} strings.xml")
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        raise Blocked(f"unreadable {label} strings.xml") from None
    for elem in root.findall("string"):
        if elem.get("name") == "app_name":
            text = (elem.text or "").strip()
            if text:
                return text
    raise Blocked(f"missing app_name in {label} strings.xml")


def _read_colors_from_drawable_xml(path, label):
    if not path.is_file() or path.is_symlink():
        raise Blocked(f"missing {label} launcher background drawable")
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        raise Blocked(f"unreadable {label} launcher background drawable") from None
    colors = []
    for elem in root.iter():
        for attr_name, attr_val in elem.attrib.items():
            if attr_name.endswith("}color") or attr_name == "color":
                if COLOR_HEX_RE.fullmatch(attr_val.strip()):
                    colors.append(attr_val.strip())
    if not colors:
        raise Blocked(f"missing color definitions in {label} launcher background drawable")
    return normalize_preview_colors(colors)


def read_preview_spec(project, *, version_code=1, release_pr=None):
    """Derive actual HomeSafe preview release expectations from the checkout."""
    version_code, release_pr = validate_version_inputs(version_code, release_pr)
    props_path = project / "gradle.properties"
    if not props_path.is_file() or props_path.is_symlink():
        raise Blocked("missing gradle.properties in checkout")
    try:
        props = parse_java_properties(props_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        raise Blocked("unreadable gradle.properties in checkout") from None
    app_version_base = props.get("appVersionBase", "").strip()
    if not app_version_base or "\r" in app_version_base or "\n" in app_version_base:
        raise Blocked("missing appVersionBase in gradle.properties")

    version_name = (
        f"{app_version_base}.{release_pr}-preview"
        if release_pr is not None
        else f"{app_version_base}-preview"
    )
    preview_label = _read_app_name_from_strings_xml(project / PREVIEW_STRINGS_REL, "preview")
    main_label = _read_app_name_from_strings_xml(project / MAIN_STRINGS_REL, "main")
    if preview_label == main_label:
        raise Blocked("preview app_name does not differ from main app_name")

    preview_colors = _read_colors_from_drawable_xml(project / PREVIEW_ICON_BG_REL, "preview")
    main_colors = _read_colors_from_drawable_xml(project / MAIN_ICON_BG_REL, "main")
    if preview_colors == main_colors:
        raise Blocked("preview launcher icon colors do not differ from main")

    debug_keystore = project / DEBUG_KEYSTORE_REL
    if not debug_keystore.is_file() or debug_keystore.is_symlink():
        raise Blocked("missing public androidApp/debug-signing.ks")

    # The model has no property for the PR number, so Tandoor takes the version up to the suffix.
    tandoor_env = {
        "ORG_GRADLE_PROJECT_versionCode": str(version_code),
        "ORG_GRADLE_PROJECT_appVersionBase": version_name.removesuffix("-preview"),
    }
    return {
        "package": DEFAULT_PREVIEW_PACKAGE,
        "app_version_base": app_version_base,
        "version_code": version_code,
        "release_pr": release_pr,
        "version_name": version_name,
        "label": preview_label,
        "preview_colors": preview_colors,
        "debug_keystore": debug_keystore,
        "tandoor_env": tandoor_env,
    }


# ---- Subprocess execution & sanitized environment ----

def run(root, env, args, stage):
    try:
        result = subprocess.run(
            [str(a) for a in args],
            cwd=root,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
    except FileNotFoundError:
        raise Blocked(f"{stage}: executable not found") from None
    if result.returncode:
        raise Blocked(f"{stage} (exit={result.returncode})")
    return result.stdout


def sanitized_env(work, *, base_env=None, preview_env=None):
    """Build an isolated, credential-free environment with clean HOME/TMPDIR/caches."""
    source_env = os.environ if base_env is None else base_env
    env = {k: source_env[k] for k in SAFE_BASE_ENV_KEYS if k in source_env}
    if "ANDROID_HOME" not in env and "ANDROID_SDK_ROOT" in env:
        env["ANDROID_HOME"] = env["ANDROID_SDK_ROOT"]
    if "JAVA_HOME" in env:
        java_bin = str(Path(env["JAVA_HOME"]) / "bin")
        path_entries = env.get("PATH", "").split(os.pathsep) if env.get("PATH") else []
        if path_entries[:1] != [java_bin]:
            env["PATH"] = os.pathsep.join([java_bin, *path_entries]) if path_entries else java_bin

    for dirname, var in (
        ("home", "HOME"),
        ("tmp", "TMPDIR"),
        ("android-home", "ANDROID_USER_HOME"),
        ("gradle-home", "GRADLE_USER_HOME"),
        ("store", "TANDOOR_STORE"),
    ):
        path = work / dirname
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        env[var] = str(path)

    env.update(
        TANDOOR_STRICT_IMPORT="1",
        TANDOOR_CACHE="off",
        GRADLE_OPTS="-Dorg.gradle.daemon=false",
    )
    if preview_env is not None:
        unexpected = set(preview_env.keys()) - ALLOWED_PREVIEW_ENV_KEYS
        if unexpected:
            raise Blocked("unsupported preview property override")
        for key, value in preview_env.items():
            if not isinstance(value, str) or not value.strip() or "\r" in value or "\n" in value:
                raise Blocked("invalid preview property value")
            env[key] = value
    return env


def _version_sort_key(name):
    parts = []
    for token in re.split(r"[.-]", name):
        parts.append((0, int(token)) if token.isdigit() else (1, token))
    return tuple(parts)


def find_build_tools(env, preferred=None):
    sdk = env.get("ANDROID_HOME") or env.get("ANDROID_SDK_ROOT")
    if not sdk:
        raise Blocked("ANDROID_HOME is not set")
    root = Path(sdk) / "build-tools"
    if not root.is_dir():
        raise Blocked("Android SDK build-tools directory not found")

    def has_tools(folder):
        return all((folder / tool).is_file() for tool in ("aapt2", "apksigner", "zipalign"))

    if preferred is not None:
        if not preferred or "/" in preferred or "\\" in preferred or preferred in (".", ".."):
            raise Blocked("invalid Android SDK build-tools version")
        candidate = root / preferred
        if not candidate.is_dir() or not has_tools(candidate):
            raise Blocked("requested Android SDK build-tools version not found")
        return candidate

    candidates = [p for p in root.iterdir() if p.is_dir() and has_tools(p)]
    if not candidates:
        raise Blocked("no usable Android SDK build-tools version found")
    candidates.sort(key=lambda p: _version_sort_key(p.name), reverse=True)
    return candidates[0]


def export_debug_keystore_sha256(keystore_path, env):
    """Export SHA-256 certificate digest from the committed public debug keystore."""
    java_home = env.get("JAVA_HOME")
    if not java_home:
        raise Blocked("JAVA_HOME is not set")
    keytool = Path(java_home) / "bin/keytool"
    if not keystore_path.is_file() or keystore_path.is_symlink():
        raise Blocked("missing public debug keystore")
    cert = run(
        keystore_path.parent,
        dict(env, STORE_PASS=DEBUG_KEY_PASSWORD),
        [
            keytool,
            "-exportcert",
            "-alias",
            DEBUG_KEY_ALIAS,
            "-keystore",
            keystore_path,
            "-storepass:env",
            "STORE_PASS",
        ],
        "debug certificate",
    )
    if not cert:
        raise Blocked("empty debug keystore certificate")
    digest = hashlib.sha256(cert).hexdigest()
    if hmac.compare_digest(digest, PLAY_UPLOAD_CERT_SHA256):
        raise Blocked("refusing Play upload certificate in credential-free preview mode")
    return digest


# ---- Disposable checkouts & Tandoor build ----

def head_commit(root, env):
    return run(root, env, ["git", "rev-parse", "HEAD"], "commit")


def checkout(source, dest, env, commit):
    # A local clone of HEAD excludes untracked files, gitignored secrets, and build outputs.
    run(source, env, ["git", "clone", "--quiet", "--local", "--shared", "--", str(source), str(dest)], "clone")
    if head_commit(dest, env) != commit:
        raise Blocked("checkout is not the requested commit")
    for rel in FORBIDDEN_CHECKOUT_ENTRIES:
        entry = dest / rel
        if entry.exists() or entry.is_symlink():
            raise Blocked("unexpected credential or local configuration file in checkout")


def classify_message(message):
    for needle, label in (
        ("unknown option", "cli"),
        ("Compose", "compose"),
        ("Room", "room"),
        ("Metro", "metro"),
        ("KMP", "multiplatform"),
        ("KSP", "processor"),
        ("kapt", "processor"),
        ("processor", "processor"),
        ("source set", "sources"),
        ("signing", "signing"),
        ("keystore", "signing"),
        ("plugin", "plugin"),
        ("class path", "classpath"),
        ("tandoor.lock", "lock"),
        ("TANDOOR_STRICT_IMPORT", "strict-import"),
        ("repository", "repository"),
        ("dependency", "dependency"),
        ("variant", "variant"),
    ):
        if needle in message:
            return label
    return "other"


def classify_step(step):
    lower = step.lower()
    for needle, label in (
        ("ksp", "ksp"),
        ("compose", "compose"),
        ("manifest", "manifest"),
        ("aapt", "resources"),
        ("resource", "resources"),
        ("kotlin", "kotlin"),
        ("javac", "java"),
        ("java", "java"),
        ("d8", "dex"),
        ("dex", "dex"),
        ("r8", "r8"),
        ("package", "package"),
        ("apk", "package"),
        ("sign", "sign"),
    ):
        if needle in lower:
            return label
    return "other"


def build_preview(root, env, tandoor_bin):
    """Build the locked preview build type. Errors carry only fixed labels and counts."""
    try:
        result = subprocess.run(
            [str(tandoor_bin), "build", ":androidApp", "--once", "--locked", "--variant", "preview", "--json"],
            cwd=root,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
    except FileNotFoundError:
        raise Blocked("build: tandoor executable not found") from None
    try:
        report = json.loads(result.stdout)
    except ValueError:
        report = None
    if not isinstance(report, dict):
        raise Blocked(f"build: no valid JSON report (exit={result.returncode})")
    if result.returncode or report.get("ok") is not True or report.get("gaps") or report.get("order"):
        def messages(errors):
            return [str(e.get("message", "")) if isinstance(e, dict) else "" for e in errors or ()]

        failures = report.get("failed")
        failures = [f if isinstance(f, dict) else {} for f in failures] if isinstance(failures, list) else []
        errors = Counter(classify_message(m) for m in messages(report.get("errors")))
        for item in failures:
            errors.update(classify_message(m) for m in messages(item.get("errors")))
        detail = f"build: errors={dict(errors)}"
        if failures:
            detail += f" failed={dict(Counter(classify_step(str(item.get('step', ''))) for item in failures))}"
        raise Blocked(detail)
    return report


# ---- Pure-Python DEX, binary XML, baseline profile, and R8 parsers ----

def _read_uleb128(data, pos, side):
    value = 0
    shift = 0
    length = len(data)
    for _ in range(5):
        if pos >= length:
            raise Blocked(f"corrupted DEX structure in {side} APK")
        byte = data[pos]
        pos += 1
        value |= (byte & 0x7F) << shift
        if byte < 0x80:
            return value, pos
        shift += 7
    raise Blocked(f"corrupted DEX structure in {side} APK")


def parse_dex_bytes(data, side):
    if len(data) < 0x70 or not data.startswith(b"dex\n") or data[7:8] != b"\0":
        raise Blocked(f"invalid DEX header in {side} APK")
    version = data[4:7]
    if not version.isdigit():
        raise Blocked(f"invalid DEX version in {side} APK")
    file_size, header_size = struct.unpack_from("<II", data, 32)
    string_ids_size, string_ids_off, type_ids_size, type_ids_off = struct.unpack_from("<IIII", data, 56)
    method_ids_size, = struct.unpack_from("<I", data, 88)
    class_defs_size, class_defs_off = struct.unpack_from("<II", data, 96)
    if file_size != len(data) or header_size != 0x70 or class_defs_size == 0:
        raise Blocked(f"corrupted DEX structure in {side} APK")
    if (
        string_ids_off + string_ids_size * 4 > file_size
        or type_ids_off + type_ids_size * 4 > file_size
        or class_defs_off + class_defs_size * 32 > file_size
    ):
        raise Blocked(f"corrupted DEX structure in {side} APK")

    classes = set()
    for idx in range(class_defs_size):
        type_idx, = struct.unpack_from("<I", data, class_defs_off + idx * 32)
        if type_idx >= type_ids_size:
            raise Blocked(f"corrupted DEX structure in {side} APK")
        desc_idx, = struct.unpack_from("<I", data, type_ids_off + type_idx * 4)
        if desc_idx >= string_ids_size:
            raise Blocked(f"corrupted DEX structure in {side} APK")
        str_off, = struct.unpack_from("<I", data, string_ids_off + desc_idx * 4)
        if str_off >= file_size:
            raise Blocked(f"corrupted DEX structure in {side} APK")
        _, start = _read_uleb128(data, str_off, side)
        end = data.find(b"\0", start)
        if end < 0:
            raise Blocked(f"corrupted DEX structure in {side} APK")
        try:
            desc = data[start:end].decode("utf-8")
        except UnicodeDecodeError:
            raise Blocked(f"corrupted DEX structure in {side} APK") from None
        if not (desc.startswith("L") and desc.endswith(";") and len(desc) > 2):
            raise Blocked(f"corrupted DEX structure in {side} APK")
        cls_name = desc[1:-1].replace("/", ".")
        if cls_name in classes:
            raise Blocked(f"duplicate class definition in {side} DEX")
        classes.add(cls_name)

    return {
        "version": version.decode("ascii"),
        "class_defs_size": class_defs_size,
        "method_ids_size": method_ids_size,
        "size": file_size,
        "crc32": zlib.crc32(data) & 0xFFFFFFFF,
        "sha256": hashlib.sha256(data).hexdigest(),
        "classes": frozenset(classes),
    }


def validate_baseline_profile(prof_bytes, profm_bytes, dex_meta, side):
    if (
        len(prof_bytes) < 8
        or not prof_bytes.startswith(b"pro\0")
        or not prof_bytes[4:7].isdigit()
        or prof_bytes[7:8] != b"\0"
    ):
        raise Blocked(f"invalid baseline profile header in {side} APK")
    if prof_bytes[4:8] != b"010\0":
        raise Blocked(f"unexpected baseline profile format in {side} APK")
    if (
        len(profm_bytes) < 8
        or not profm_bytes.startswith(b"prm\0")
        or not profm_bytes[4:7].isdigit()
        or profm_bytes[7:8] != b"\0"
    ):
        raise Blocked(f"invalid baseline profile metadata header in {side} APK")

    if len(prof_bytes) < 17:
        raise Blocked(f"corrupted baseline profile payload in {side} APK")
    num_dex, uncomp_size, comp_size = struct.unpack_from("<BII", prof_bytes, 8)
    if num_dex == 0 or 17 + comp_size != len(prof_bytes):
        raise Blocked(f"corrupted baseline profile payload in {side} APK")
    try:
        body = zlib.decompress(prof_bytes[17:])
    except zlib.error:
        raise Blocked(f"corrupted baseline profile payload in {side} APK") from None
    if len(body) != uncomp_size:
        raise Blocked(f"corrupted baseline profile payload in {side} APK")
    off = 0
    prof_dex = {}
    size = 0
    for _ in range(num_dex):
        if off + 16 > len(body):
            raise Blocked(f"corrupted baseline profile payload in {side} APK")
        pk_sz, classes, methods, dex_crc32, num_mids = struct.unpack_from("<HHIII", body, off)
        off += 16
        if off + pk_sz > len(body):
            raise Blocked(f"corrupted baseline profile payload in {side} APK")
        try:
            pk = body[off:off + pk_sz].decode("utf-8")
        except UnicodeDecodeError:
            raise Blocked(f"corrupted baseline profile payload in {side} APK") from None
        off += pk_sz
        if pk in prof_dex:
            raise Blocked(f"duplicate DEX entry in {side} baseline profile")
        prof_dex[pk] = (dex_crc32, num_mids)
        size += classes + methods
    expected_dex = {
        dex_name: (info["crc32"], info["method_ids_size"])
        for dex_name, info in dex_meta.items()
    }
    if prof_dex != expected_dex:
        raise Blocked(f"baseline profile does not match DEX checksums in {side} APK")
    if not size:
        raise Blocked(f"empty baseline profile in {side} APK")

    if profm_bytes[4:8] == b"002\0":
        if len(profm_bytes) < 18:
            raise Blocked(f"corrupted baseline profile metadata in {side} APK")
        num_dex, uncomp_size, comp_size = struct.unpack_from("<HII", profm_bytes, 8)
        if num_dex != len(dex_meta) or 18 + comp_size != len(profm_bytes):
            raise Blocked(f"corrupted baseline profile metadata in {side} APK")
        try:
            body = zlib.decompress(profm_bytes[18:])
        except zlib.error:
            raise Blocked(f"corrupted baseline profile metadata in {side} APK") from None
        if len(body) != uncomp_size:
            raise Blocked(f"corrupted baseline profile metadata in {side} APK")


def parse_mapping(directory, side):
    """R8's ID for this mapping and the original name of every class it renamed."""
    try:
        text = (directory / "mapping.txt").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        raise Blocked(f"missing or unreadable R8 mapping.txt for {side}") from None
    ids = re.findall(r"^# pg_map_id: ([0-9a-f]{64})$", text, re.M)
    names = re.findall(r"^(\S+) -> (\S+):$", text, re.M)
    if len(ids) != 1 or not names:
        raise Blocked(f"empty or invalid R8 mapping.txt for {side}")
    return ids[0], {renamed: original for original, renamed in names if renamed != original}


# ---- Manifest, badging, resources & preview overlay parsing ----

def _resolve_component(package, name):
    if name.startswith("."):
        return package + name
    if "." not in name:
        return f"{package}.{name}"
    return name


def _parse_xmltree_attr_value(raw_val):
    raw_match = re.search(r'\(Raw:\s*"([^"]*)"\)\s*$', raw_val)
    if raw_match:
        return raw_match.group(1)
    stripped = raw_val.strip()
    if len(stripped) >= 2 and stripped[0] == '"' and stripped[-1] == '"':
        return stripped[1:-1]
    return stripped


def _attr_value_is_true(raw_val):
    val = _parse_xmltree_attr_value(raw_val).strip().lower()
    typed_bool = re.fullmatch(r"\(type 0x12\)0x([0-9a-f]+)", val)
    if typed_bool:
        return int(typed_bool.group(1), 16) != 0
    if val in ("true", "1", "-1", "0x1", "0xffffffff"):
        return True
    if val in ("false", "0", "0x0", ""):
        return False
    raise Blocked("unrecognized boolean value in APK manifest attribute")


def parse_manifest_xmltree(tree_bytes, side):
    """Parse normalized `aapt2 dump xmltree --file AndroidManifest.xml` output."""
    try:
        text = tree_bytes.decode("utf-8")
    except UnicodeDecodeError:
        raise Blocked(f"invalid UTF-8 in {side} AndroidManifest xmltree") from None

    tree = ET.Element("root")
    stack = []
    manifest_seen = False
    app_count = 0
    package = None
    components = {
        "application": set(),
        "activity": set(),
        "service": set(),
        "receiver": set(),
        "provider": set(),
        "activity_alias_target": set(),
    }

    for line in text.splitlines():
        elem_match = re.match(r"^( *)E:\s+(\S+)", line)
        if elem_match:
            indent = len(elem_match.group(1))
            tag = elem_match.group(2)
            while stack and stack[-1][0] >= indent:
                stack.pop()
            node = ET.SubElement(stack[-1][2] if stack else tree, tag)
            stack.append((indent, tag, node))
            if len(stack) == 1:
                if tag != "manifest":
                    raise Blocked(f"{side} AndroidManifest root element is not manifest")
                manifest_seen = True
            elif tag == "application" and len(stack) == 2 and stack[0][1] == "manifest":
                app_count += 1
            continue

        attr_match = re.match(r"^( *)A:\s+([^\s=(]+)(?:\([^)]*\))?=(.*)$", line)
        if not attr_match or not stack:
            continue
        indent = len(attr_match.group(1))
        while stack and stack[-1][0] >= indent:
            stack.pop()
        if not stack:
            continue
        raw_name = attr_match.group(2)
        raw_val = attr_match.group(3)
        attr_name = raw_name.rsplit(":", 1)[-1]
        stack[-1][2].set(attr_name, _parse_xmltree_attr_value(raw_val))
        current_tag = stack[-1][1]
        parent_tag = stack[-2][1] if len(stack) >= 2 else None

        if current_tag == "manifest" and len(stack) == 1 and attr_name == "package":
            package = _parse_xmltree_attr_value(raw_val)
        elif current_tag == "application" and parent_tag == "manifest":
            if attr_name == "debuggable" and _attr_value_is_true(raw_val):
                raise Blocked(f"{side} preview release APK has android:debuggable=true")
            if attr_name == "testOnly" and _attr_value_is_true(raw_val):
                raise Blocked(f"{side} preview release APK has android:testOnly=true")
            if attr_name == "name" and package:
                resolved = _resolve_component(package, _parse_xmltree_attr_value(raw_val))
                if not resolved.startswith(FRAMEWORK_COMPONENT_PREFIXES):
                    components["application"].add(resolved)
        elif parent_tag == "application" and package:
            if current_tag in ("activity", "service", "receiver", "provider") and attr_name == "name":
                resolved = _resolve_component(package, _parse_xmltree_attr_value(raw_val))
                if not resolved.startswith(FRAMEWORK_COMPONENT_PREFIXES):
                    components[current_tag].add(resolved)
            elif current_tag == "activity-alias" and attr_name == "targetActivity":
                resolved = _resolve_component(package, _parse_xmltree_attr_value(raw_val))
                if not resolved.startswith(FRAMEWORK_COMPONENT_PREFIXES):
                    components["activity_alias_target"].add(resolved)

    if not manifest_seen or app_count != 1 or not package:
        raise Blocked(f"incomplete AndroidManifest.xml in {side} APK")
    # aapt2 badging omits launchable-activity for HomeSafe's icon aliases.
    launchers = []
    for alias in tree.findall("manifest/application/activity-alias"):
        if not _attr_value_is_true(alias.get("enabled", "true")) or not _attr_value_is_true(alias.get("exported", "false")):
            continue
        for intent in alias.findall("intent-filter"):
            if (intent.find("action[@name='android.intent.action.MAIN']") is not None
                    and intent.find("category[@name='android.intent.category.LAUNCHER']") is not None):
                if not alias.get("name") or _resolve_component(package, alias.get("targetActivity", "")) not in components["activity"]:
                    raise Blocked(f"invalid launcher alias in {side} APK")
                launchers.append(_resolve_component(package, alias.get("name")))
    if len(launchers) != 1:
        raise Blocked(f"expected one enabled launcher alias in {side} APK")
    return {
        "package": package,
        "launcher": launchers[0],
        "tree": tree.find("manifest"),
        "components": {tag: tuple(sorted(names)) for tag, names in components.items()},
    }


def parse_signer(output, side):
    # Build Tools 37 labels certificates by signature scheme instead of index.
    counts = re.findall(rb"^Number of signers: (.*)$", output, re.M)
    rows = [line for line in output.splitlines() if b"certificate SHA-256 digest:" in line]
    if counts != [b"1"] or not rows:
        raise Blocked(f"{side} preview APK must have exactly one signer")
    fingerprints = set()
    for row in rows:
        match = re.fullmatch(
            rb"(?:Signer #1|V[1-4](?:\.\d+)? Signer:) certificate SHA-256 digest: ([a-fA-F0-9]{64})", row
        )
        if not match:
            raise Blocked(f"unexpected {side} signer certificate format")
        fingerprints.add(match[1].decode("ascii").lower())
    if len(fingerprints) != 1:
        raise Blocked(f"conflicting {side} signer certificates")
    return fingerprints.pop()


def parse_badging(badging_bytes, side):
    try:
        text = badging_bytes.decode("utf-8")
    except UnicodeDecodeError:
        raise Blocked(f"invalid UTF-8 in {side} aapt2 badging") from None
    pkg_match = re.search(
        r"^package:\s+name='([^']+)'\s+versionCode='([^']+)'\s+versionName='([^']*)'",
        text,
        re.M,
    )
    if not pkg_match:
        raise Blocked(f"missing package identity in {side} APK badging")
    package, code_str, version_name = pkg_match.groups()
    if not PACKAGE_RE.fullmatch(package):
        raise Blocked(f"invalid package name in {side} APK")
    try:
        version_code = int(code_str)
    except ValueError:
        raise Blocked(f"invalid versionCode in {side} APK") from None
    if version_code < 1:
        raise Blocked(f"invalid versionCode in {side} APK")
    if not version_name:
        raise Blocked(f"missing versionName in {side} APK")
    min_match = re.search(r"^(?:minSdkVersion|sdkVersion):'(\d+)'", text, re.M)
    target_match = re.search(r"^targetSdkVersion:'(\d+)'", text, re.M)
    if not min_match or not target_match:
        raise Blocked(f"missing SDK levels in {side} APK")
    min_sdk, target_sdk = int(min_match.group(1)), int(target_match.group(1))
    if min_sdk < 1 or target_sdk < min_sdk:
        raise Blocked(f"invalid SDK levels in {side} APK")
    label_match = re.search(r"^application-label:'([^']*)'", text, re.M)
    label = label_match.group(1) if label_match else ""
    if not label:
        raise Blocked(f"missing application-label in {side} APK")
    launcher_match = re.search(r"^launchable-activity:\s+name='([\w.$]+)'", text, re.M)
    launcher = _resolve_component(package, launcher_match.group(1)) if launcher_match else None
    return {
        "package": package,
        "version_code": version_code,
        "version_name": version_name,
        "min_sdk": min_sdk,
        "target_sdk": target_sdk,
        "label": label,
        "launcher": launcher,
    }


def extract_resource_xml_paths(resources_bytes, resource_names):
    """Find packaged XML file paths for named drawable resources in aapt2 dump resources."""
    try:
        text = resources_bytes.decode("utf-8", "replace")
    except Exception:
        return []
    paths = []
    active = False
    for line in text.splitlines():
        res_match = re.match(r"^\s*resource\s+0x[0-9a-fA-F]+\s+(\S+)", line)
        if res_match:
            res_name = res_match.group(1)
            # Strip optional package prefix (e.g. com.example:drawable/foo -> drawable/foo)
            res_short = res_name.split(":", 1)[-1]
            active = any(
                res_short == name or res_short.startswith(f"drawable/${name.split('/', 1)[1]}__")
                for name in resource_names
            )
            continue
        if active:
            file_match = re.search(r"\(file\)\s+(\S+)\s+type=XML\b", line)
            if file_match:
                paths.append(file_match.group(1))
    return list(dict.fromkeys(paths))


def verify_preview_overlay(apk, resources_bytes, xml_tree_fn, *, expected_label, expected_preview_colors, side):
    if expected_label is not None:
        # Confirm string/app_name carries the preview label in resources.arsc too.
        text = resources_bytes.decode("utf-8", "replace")
        in_app_name = False
        found_label = False
        for line in text.splitlines():
            res_match = re.match(r"^\s*resource\s+0x[0-9a-fA-F]+\s+(\S+)", line)
            if res_match:
                in_app_name = res_match.group(1).split(":", 1)[-1] == "string/app_name"
                continue
            if in_app_name and re.match(r"^\s*\(\)\s+", line) and f'"{expected_label}"' in line:
                found_label = True
                break
        if not found_label:
            raise Blocked(f"preview app_name resource missing from {side} APK")

    if expected_preview_colors:
        xml_paths = extract_resource_xml_paths(resources_bytes, ("drawable/ic_launcher_background",))
        if not xml_paths:
            raise Blocked(f"missing launcher background drawable in {side} APK")
        combined = "\n".join(
            xml_tree_fn(apk, rel_path).decode("utf-8", "replace").lower()
            for rel_path in xml_paths
        )
        for color in expected_preview_colors:
            if not re.search(rf":color(?:\(0x[0-9a-f]+\))?=(?:\(type 0x1c\))?(?:0x|#){color}\b", combined):
                raise Blocked(f"preview launcher icon overlay missing from {side} APK")


def resource_names(dump, side):
    names = set(re.findall(rb"^ *resource 0x[0-9a-f]+ (?:\S+:)?(\S+)", dump, re.M))
    if not names:
        raise Blocked(f"incomplete resource table in {side} APK")
    return names


def check_preview_apk(apk, *, package, version_code, version_name, label, colors, cert_sha256,
                      build_tools_version=None, env):
    """Check one finished preview APK, next to the files its build left behind."""
    side = "candidate"
    tools = find_build_tools(env, preferred=build_tools_version)

    def sdk_tool(apk, *args):
        return run(apk.parent, env, [tools / args[0], *args[1:]], args[0])

    def xml_tree(apk, name):
        tree = sdk_tool(apk, "aapt2", "dump", "xmltree", apk, "--file", name)
        if not re.search(rb"^ *E: ", tree, re.M):
            raise Blocked("incomplete APK XML inspection")
        return tree

    # Alignment and signature
    sdk_tool(apk, "zipalign", "-c", "-P", "16", "4", apk)
    signer = parse_signer(sdk_tool(apk, "apksigner", "verify", "--verbose", "--print-certs", apk), side)
    if hmac.compare_digest(signer, PLAY_UPLOAD_CERT_SHA256):
        raise Blocked("preview APK is signed with Play upload certificate")
    if not hmac.compare_digest(signer, cert_sha256):
        raise Blocked("preview APK signer does not match expected debug certificate")

    # Identity and manifest
    badging = parse_badging(sdk_tool(apk, "aapt2", "dump", "badging", apk), side)
    for field, expected in (("package", package), ("version_code", version_code),
                            ("version_name", version_name), ("label", label)):
        if badging[field] != expected:
            raise Blocked(f"preview APK {field} does not match expected value")
    manifest = parse_manifest_xmltree(xml_tree(apk, "AndroidManifest.xml"), side)
    if badging["launcher"] not in (None, manifest["launcher"]):
        raise Blocked("launcher disagrees with manifest")
    if manifest["package"] != badging["package"]:
        raise Blocked("preview APK manifest package disagrees with badging")
    changes = release_manifest.differences(manifest["tree"])
    if changes:
        # On stderr, because the workflow keeps the report private.
        print("androidApp/release-manifest.txt doesn't describe this APK:", *changes, sep="\n", file=sys.stderr)
        raise Blocked("preview APK manifest does not match release-manifest.txt")

    # Resources: the preview overlay, and less than R8 was given
    resources = sdk_tool(apk, "aapt2", "dump", "resources", apk)
    verify_preview_overlay(apk, resources, xml_tree, expected_label=label, expected_preview_colors=colors, side=side)
    linked = resource_names(sdk_tool(apk, "aapt2", "dump", "resources", apk.with_name("linked.ap_")), "linked")
    if not resource_names(resources, side) < linked:
        raise Blocked("preview APK resources are not shrunk")

    map_id, renamed = parse_mapping(apk.parent, side)
    try:
        with ZipFile(apk) as archive:
            names = [name for name in archive.namelist() if not name.endswith("/")]
            if len(names) != len(set(names)):
                raise Blocked("duplicate ZIP entries in preview APK")

            dex, classes = {}, set()
            for name in names:
                if not name.endswith(".dex") or "/" in name:
                    continue
                if not APK_DEX_RE.fullmatch(name):
                    raise Blocked("unexpected DEX entry layout in preview APK")
                data = archive.read(name)
                dex[name] = parse_dex_bytes(data, side)
                if f"r8-map-id-{map_id}".encode() not in data:
                    raise Blocked("R8 mapping.txt does not belong to the DEX files")
                if classes & dex[name]["classes"]:
                    raise Blocked("duplicate class definition across DEX files")
                classes |= dex[name]["classes"]
            indices = {int(APK_DEX_RE.fullmatch(name)[1] or 1) for name in dex}
            if not dex or indices != set(range(1, len(dex) + 1)):
                raise Blocked("missing or non-contiguous DEX files in preview APK")
            if not classes & renamed.keys():
                raise Blocked("preview APK does not show R8 obfuscated classes in DEX")
            missing = {tag: count for tag, components in manifest["components"].items()
                       if (count := len(set(components) - classes))}
            if missing:
                raise Blocked(f"missing manifest component classes in DEX ({missing})")

            if PROFILE_ENTRY not in names or PROFILE_META_ENTRY not in names:
                raise Blocked("missing baseline profile in preview APK")
            validate_baseline_profile(archive.read(PROFILE_ENTRY), archive.read(PROFILE_META_ENTRY), dex, side)

            libraries = [APK_LIB_RE.fullmatch(name) for name in names if name.startswith("lib/")]
            if not all(libraries):
                raise Blocked("malformed native library path in preview APK")
            if {library[1] for library in libraries} != ABIS:
                raise Blocked("preview APK ABIs do not match expected")

            services = [name for name in names if APK_SERVICE_RE.fullmatch(name)]
            for name in services:
                lines = (line.split("#", 1)[0].strip() for line in archive.read(name).decode().splitlines())
                providers = {line for line in lines if line}
                if not providers or not providers <= classes:
                    raise Blocked("service loader provider missing from DEX")
    except (BadZipFile, OSError, UnicodeDecodeError):
        raise Blocked("invalid or unreadable preview APK") from None

    return {
        "ok": True,
        "scope": "static-preview-apk",
        "credential_free": True,
        "checks": {
            "debug_signing_verified": True,
            "play_upload_cert_rejected": True,
            "resources_shrunk": True,
            "version_code": version_code,
            "version_name": version_name,
            "abis": sorted(ABIS),
            "native_libraries": len(libraries),
            "services": len(services),
            "dex_files": len(dex),
            "r8_renamed_classes": len(classes & renamed.keys()),
        },
        "unverified_limits": list(UNVERIFIED_RUNTIME_LIMITS),
    }


# ---- Runtime checks, export and the gate ----

def check_first_frame(apk, side, env):
    check_container(apk, side, env, notifications=False)


def check_container(apk, side, env, *, notifications):
    """Run only the verified APK in a fresh offline container. Keep its output private."""
    if any(c in str(apk) for c in ',"\r\n'):
        raise Blocked(f"{side} preview APK mount path unsupported")

    def docker(*args, timeout, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL):
        try:
            result = subprocess.run(
                ["docker", *args], env=env, timeout=timeout, stdin=subprocess.DEVNULL,
                stdout=stdout, stderr=stderr,
            )
        except subprocess.TimeoutExpired:
            raise Blocked(f"{side} preview container {args[0]} timed out") from None
        except OSError:
            raise Blocked(f"{side} preview container {args[0]} unavailable") from None
        if result.returncode:
            raise Blocked(f"{side} preview container {args[0]} failed")
        return result

    # Create separately so even a killed attach client leaves a known ID to remove.
    command = [
        "create", "--network", "none", "--log-driver", "none",
        "--mount", f"type=bind,src={apk},dst=/work/preview.apk,readonly",
    ]
    if notifications:
        helper = Path(__file__).resolve().with_name("preview_notifications.py")
        if any(c in str(helper) for c in ',"\r\n') or not helper.is_file() or helper.is_symlink():
            raise Blocked("invalid preview notification helper")
        command.extend([
            "--mount", f"type=bind,src={helper},dst=/work/check.py,readonly",
            "--entrypoint", "python3", APKSIM_IMAGE, "-I", "-B", "/work/check.py",
        ])
    else:
        command.extend([APKSIM_IMAGE, "--headless", "--fresh", "--exit-after-first-frame", "/work/preview.apk"])
    container = docker(*command, timeout=300, stdout=subprocess.PIPE).stdout.strip()
    if not re.fullmatch(rb"[0-9a-f]{64}", container):
        raise Blocked(f"{side} preview container ID missing")
    container = container.decode("ascii")
    try:
        if notifications:
            result = docker("start", "--attach", container, timeout=180, stdout=subprocess.PIPE)
            if result.stdout.strip() != b"offline notifications passed":
                raise Blocked(f"{side} preview offline notification check incomplete")
            return
        # The marker immediately precedes exit. Inspect only the tail of an
        # anonymous file so a noisy startup cannot exhaust memory or leak logs.
        with tempfile.TemporaryFile(dir=env["TMPDIR"]) as log:
            docker("start", "--attach", container, timeout=180, stderr=log)
            if log.tell() > 65536:
                log.seek(-65536, os.SEEK_END)
                log.readline(65536)  # discard the partial first line
            else:
                log.seek(0)
            if not FIRST_FRAME.search(log.read(65536)):
                raise Blocked(f"{side} preview first frame missing")
    finally:
        docker("rm", "--force", container, timeout=30)


def _validate_export(destination, work):
    try:
        valid = (
            destination.is_absolute() and destination.suffix == ".apk"
            and destination.parent.resolve(strict=True) == destination.parent
            and destination.parent.is_dir() and not destination.is_relative_to(work.resolve())
            and not os.path.lexists(destination)
        )
    except (OSError, RuntimeError, ValueError):
        valid = False
    if not valid:
        raise Blocked("invalid preview APK export destination")


def _apk_snapshot(apk):
    # Preserve identity and change times too, so replacing or changing the file
    # and restoring its original bytes during a check still invalidates it.
    def identity(info):
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns

    try:
        before = apk.lstat()
        if (not stat.S_ISREG(before.st_mode) or not before.st_size or before.st_nlink != 1
                or apk.resolve(strict=True) != apk):
            raise Blocked("invalid preview APK export input")
        with apk.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
            if identity(before) != identity(os.fstat(stream.fileno())) or identity(before) != identity(apk.lstat()):
                raise Blocked("preview APK changed during verification")
        return digest, identity(before)
    except (OSError, RuntimeError):
        raise Blocked("cannot verify preview APK export input") from None


def _export_candidate(candidate, destination, snapshot):
    # Stage privately on the destination filesystem. link() publishes only a
    # complete APK and cannot replace a concurrent winner or a dangling symlink.
    staged = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".preview-") as tmp:
            with candidate.open("rb") as src:
                shutil.copyfileobj(src, tmp)
            tmp.flush()
            os.fsync(tmp.fileno())
            staged = os.fstat(tmp.fileno())
            if _apk_snapshot(Path(tmp.name))[0] != snapshot[0] or _apk_snapshot(candidate) != snapshot:
                raise Blocked("preview APK changed before export")
            os.link(tmp.name, destination, follow_symlinks=False)
        if (_apk_snapshot(destination)[0] != snapshot[0] or not os.path.samestat(staged, destination.lstat())
                or _apk_snapshot(candidate) != snapshot):
            raise Blocked("preview APK changed during export")
    except BaseException as error:
        # Roll back only our own inode, including an interruption at publication.
        if staged is not None:
            try:
                if os.path.samestat(staged, destination.lstat()):
                    destination.unlink()
            except FileNotFoundError:
                pass
        if isinstance(error, OSError):
            raise Blocked("preview APK export failed") from None
        raise


WRAPPERS = ("gradlew", "gradlew.bat", "gradle/wrapper/gradle-wrapper.jar")


def _tracked_model(root, env):
    """Read the committed XDL files and lock. Any other, missing or redirected model file blocks."""
    raw = run(root, env, ["git", "ls-files", "-z", "--", "tandoor.lock", "*.xdl"], "preview model inventory")
    expected = set(os.fsdecode(raw).split("\0")) - {""}

    def failed(error):
        raise error

    files = {}
    try:
        for folder, dirs, names in os.walk(root, onerror=failed):
            if Path(folder) == root:
                dirs.remove(".git")
            for name in (*dirs, *names):
                if name != "tandoor.lock" and not name.endswith(".xdl"):
                    continue
                path = Path(folder) / name
                relative = path.relative_to(root).as_posix()
                info = path.lstat()
                if (relative not in expected or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                        or path.resolve(strict=True) != path):
                    raise Blocked("unexpected preview model file")
                files[relative] = path.read_bytes()
    except (OSError, RuntimeError, ValueError):
        raise Blocked("cannot read preview model") from None
    if files.keys() != expected or not {"tandoor.lock", "tandoor.xdl", "androidApp/tandoor.xdl"} <= expected:
        raise Blocked("incomplete preview model")
    lock = files["tandoor.lock"]
    # An import record would tie the lock to a Gradle import of one variant.
    if b"[import]" in lock or b"[gaps]" in lock or b"\n[import scope]\nandroid\n" not in lock:
        raise Blocked("the tracked lock is not a hand-owned Android lock")
    return files


def _without_gradle(candidate, env):
    # Tandoor gets no wrapper, no Gradle caches and commands that record any attempt to run Gradle.
    guard = candidate.parent / "no-gradle"
    try:
        for name in (".gradle", "androidApp/build", "build"):
            if os.path.lexists(candidate / name):
                raise Blocked("unexpected preview build state")
        for name in WRAPPERS:
            path = candidate / name
            if path.resolve(strict=True) != path or not path.is_file():
                raise Blocked("invalid preview wrapper")
            path.unlink()
        guard.mkdir(mode=0o700)
        for name in ("gradle", "gradle.bat", "gradlew", "gradlew.bat"):
            tool = guard / name
            tool.write_text('#!/bin/sh\n: > "${0%/*}/invoked"\nexit 127\n')
            tool.chmod(0o700)
    except (OSError, RuntimeError):
        raise Blocked("cannot stage standalone preview") from None
    return dict(env, PATH=str(guard) + os.pathsep + env["PATH"],
                JAVA_TOOL_OPTIONS=f'-Duser.home="{env["HOME"]}" -Djava.io.tmpdir="{env["TMPDIR"]}"')


def _check_standalone(candidate, env, model, commit):
    home = Path(env["GRADLE_USER_HOME"])
    if (not home.is_dir() or home.resolve(strict=True) != home or any(home.iterdir())
            or os.path.lexists(Path(env["HOME"]) / ".gradle")
            or os.path.lexists(candidate.parent / "no-gradle/invoked")
            or any(os.path.lexists(candidate / name) for name in
                   (*WRAPPERS, ".gradle", ".tandoor/gradle.json", "androidApp/build", "build"))):
        raise Blocked("unexpected Gradle state in standalone preview")
    if _tracked_model(candidate, env) != model or head_commit(candidate, env) != commit:
        raise Blocked("standalone preview model changed")


def gate(
    source,
    work,
    *,
    version_code=1,
    release_pr=None,
    tandoor_bin="tandoor",
    build_tools_version=None,
    base_env=None,
    first_frame=False,
    offline_notifications=False,
    export_apk=None,
):
    """Build the committed HEAD's preview APK with Tandoor and check it."""
    version_code, release_pr = validate_version_inputs(version_code, release_pr)
    if export_apk is not None:
        if release_pr is None or offline_notifications is not True:
            raise Blocked("preview APK export requires --release-pr and --offline-notifications")
        _validate_export(export_apk, work)

    base = sanitized_env(work, base_env=base_env)
    # Fail fast if SDK build-tools or tandoor executable is unavailable.
    find_build_tools(base, preferred=build_tools_version)
    resolved_tandoor = str(tandoor_bin) if Path(str(tandoor_bin)).is_file() else shutil.which(str(tandoor_bin), path=base.get("PATH"))
    if not resolved_tandoor:
        raise Blocked("tandoor executable not found")

    source, candidate = Path(source), work / "candidate"
    if not source.is_dir():
        raise Blocked("source checkout not found")
    commit = head_commit(source, base)
    checkout(source, candidate, base, commit)
    spec = read_preview_spec(candidate, version_code=version_code, release_pr=release_pr)
    debug_cert_sha256 = export_debug_keystore_sha256(spec["debug_keystore"], base)
    if export_apk is not None and debug_cert_sha256 != PUBLIC_DEBUG_CERT_SHA256:
        raise Blocked("preview APK export requires the pinned public debug signer")

    # 1. Build the preview APK from the tracked model, without Gradle.
    model = _tracked_model(candidate, base)
    candidate_env = _without_gradle(candidate, sanitized_env(
        work / "candidate-env", base_env=base_env, preview_env=spec["tandoor_env"]))
    _check_standalone(candidate, candidate_env, model, commit)
    report = build_preview(candidate, candidate_env, resolved_tandoor)
    _check_standalone(candidate, candidate_env, model, commit)
    candidate_apk = candidate / ".tandoor/preview/androidApp/androidApp-preview.apk"
    if report.get("signed") is not True or report.get("apk") != str(candidate_apk):
        raise Blocked("invalid Tandoor preview APK output")
    snapshot = _apk_snapshot(candidate_apk)

    # 2. Check the APK itself.
    result = check_preview_apk(
        candidate_apk,
        package=spec["package"],
        version_code=spec["version_code"],
        version_name=spec["version_name"],
        label=spec["label"],
        colors=spec["preview_colors"],
        cert_sha256=debug_cert_sha256,
        build_tools_version=build_tools_version,
        env=base,
    )

    if export_apk is not None:
        if (not isinstance(result, dict) or result.get("ok") is not True
                or not isinstance(result.get("checks"), dict)
                or result["checks"].get("debug_signing_verified") is not True):
            raise Blocked("unverified preview APK export")
    if _apk_snapshot(candidate_apk) != snapshot:
        raise Blocked("preview APK changed during verification")

    if first_frame or offline_notifications:
        check_first_frame(candidate_apk, "Tandoor", base)
        result["scope"] = "preview-apk-and-first-frame"
        result["checks"]["apksim_first_frame"] = True
    if offline_notifications:
        check_container(candidate_apk, "Tandoor", base, notifications=True)
        result["scope"] = "preview-apk-first-frame-and-offline-notifications"
        result["checks"]["apksim_offline_notifications"] = True
    if export_apk is not None:
        _check_standalone(candidate, candidate_env, model, commit)
        _validate_export(export_apk, work)
        result["checks"]["exported_sha256"] = snapshot[0]
        _export_candidate(candidate_apk, export_apk, snapshot)
    return result


def _format_human_summary(result):
    checks = result["checks"]
    lines = [
        "The preview APK passed every check without release credentials",
        (
            f"Verified: versionCode={checks['version_code']} versionName={checks['version_name']} "
            f"signing=public-debug overlay=ok manifest=ok resources=shrunk abis={','.join(checks['abis'])} "
            f"native_libs={checks['native_libraries']} services={checks['services']} "
            f"dex_files={checks['dex_files']} r8_renamed={checks['r8_renamed_classes']}"
        ),
    ]
    if checks.get("apksim_first_frame"):
        lines.append("It rendered a first frame on headless apksim.")
    if checks.get("apksim_offline_notifications"):
        lines.append("It posted and replaced synthetic notifications and ignored a stale update offline.")
    lines.append("Unverified runtime limits:")
    lines.extend(f"- {limit}" for limit in result["unverified_limits"])
    return "\n".join(lines)


def _default_repo_root():
    return Path(__file__).resolve().parents[2]


def main(argv=None):
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    gate_parser = subparsers.add_parser(
        "gate",
        help="Build the committed HEAD's preview APK with Tandoor and check it.",
    )
    gate_parser.add_argument(
        "source",
        nargs="?",
        type=Path,
        default=_default_repo_root(),
        help="Trusted local HomeSafe Git checkout (default: repository root).",
    )
    gate_parser.add_argument(
        "--offline-notifications", action="store_true",
        help="After the first frame, test data-only pushes in an offline apksim container.",
    )
    gate_parser.add_argument(
        "--first-frame", action="store_true",
        help="After the static checks, require the preview APK to render on headless apksim in Docker.",
    )
    gate_parser.add_argument(
        "--version-code",
        type=int,
        default=1,
        help="Preview versionCode (default: 1, as in androidApp/tandoor.xdl).",
    )
    gate_parser.add_argument(
        "--release-pr",
        type=int,
        default=None,
        help="Optional PR number for the versionName (as set by preview-apk.yml).",
    )
    gate_parser.add_argument(
        "--tandoor",
        default="tandoor",
        help="Tandoor engine executable name or path (default: tandoor from PATH).",
    )
    gate_parser.add_argument(
        "--build-tools",
        default=None,
        help="Optional Android SDK build-tools version (default: highest installed with aapt2/apksigner/zipalign).",
    )
    gate_parser.add_argument(
        "--export-apk", type=Path, metavar="NEW_FILE",
        help="Write the verified Tandoor preview APK to a new absolute .apk path after offline notification checks.",
    )
    gate_parser.add_argument("--json", action="store_true", help="Emit structured JSON report.")

    args = parser.parse_args(argv)
    scope = "preview-apk-and-first-frame" if getattr(args, "first_frame", False) else "static-preview-apk"
    if getattr(args, "offline_notifications", False):
        scope = "preview-apk-first-frame-and-offline-notifications"
    try:
        temp_root = os.environ.get("RUNNER_TEMP") or None
        with tempfile.TemporaryDirectory(dir=temp_root) as tmp:
            result = gate(
                args.source.resolve(),
                Path(tmp).resolve(),
                first_frame=args.first_frame,
                offline_notifications=args.offline_notifications,
                export_apk=args.export_apk,
                version_code=args.version_code,
                release_pr=args.release_pr,
                tandoor_bin=args.tandoor,
                build_tools_version=args.build_tools,
            )
    except Blocked as exc:
        if args.json:
            print(json.dumps({
                "ok": False,
                "scope": scope,
                "credential_free": True,
                "error": str(exc),
                "unverified_limits": list(UNVERIFIED_RUNTIME_LIMITS),
            }))
            sys.exit(1)
        sys.exit(f"Blocked: {exc}")
    except Exception as exc:
        if args.json:
            print(json.dumps({
                "ok": False,
                "scope": scope,
                "credential_free": True,
                "error": f"Preview check failed ({type(exc).__name__})",
                "unverified_limits": list(UNVERIFIED_RUNTIME_LIMITS),
            }))
            sys.exit(1)
        sys.exit(f"Preview check failed ({type(exc).__name__})")

    if args.json:
        print(json.dumps(result))
    else:
        print(_format_human_summary(result))


if __name__ == "__main__":
    main()
