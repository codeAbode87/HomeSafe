"""Credential-free HomeSafe preview release APK Gradle vs Tandoor parity driver.

Drives and qualifies a Tandoor-built preview release APK against the Gradle
reference preview release APK (`:androidApp:assembleRelease -PpreviewBuild=true`)
without accessing any release signing keys, Play credentials, or Firebase
configs, and without publishing or uploading. The hosted gate also opts into
headless first-frame and offline notification checks after static comparison.

Respects HomeSafe's actual preview build properties from
`androidApp/build.gradle.kts`, `gradle.properties`, and
`.github/workflows/preview-apk.yml`:
- `-PpreviewBuild=true` (`ORG_GRADLE_PROJECT_previewBuild=true`)
  -> `applicationId` = `com.meticulouscreations.homesafe.preview`
  -> `versionName` suffix = `-preview`
  -> `release` source set overlay `androidApp/src/preview/res`
     (`app_name` = "HomeSafe Preview", violet `ic_launcher_background`)
- `-PversionCode=<N>` (`ORG_GRADLE_PROJECT_versionCode=<N>`, default `1`)
- optional `-PreleasePr=<PR>` (`ORG_GRADLE_PROJECT_releasePr=<PR>`)
  -> `versionName` = `<appVersionBase>.<PR>-preview` (or `<appVersionBase>-preview`)
- credential-free signing via committed public `androidApp/debug-signing.ks`

Fails closed on unsupported Tandoor behavior (such as unmodeled AGP Variant API
static resource overlays, import gaps, classpath order drift, missing preview
overlay resources, missing R8/profile evidence, or wrong signer identity).

Unverified runtime limits:
- Static structural, signing, resource-overlay, ABI, baseline-profile, and R8
  parity does not prove bytecode or runtime execution equivalence.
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

APKSIM_IMAGE = "ghcr.io/aglose/apksim:0.104.0"
# apksim Host marks the first render on stderr before --exit-after-first-frame.
# Timing.mark without verbose CPU counters uses "[apksim] %-20s %6d ms".
FIRST_FRAME = re.compile(rb"^\[apksim\] +first-frame +[0-9]+ ms$", re.MULTILINE)

DEFAULT_PREVIEW_PACKAGE = "com.meticulouscreations.homesafe.preview"
DEFAULT_PREVIEW_LABEL = "HomeSafe Preview"
DEFAULT_PREVIEW_COLORS = ("7b4fd6", "2a1458")
# Public Play upload certificate fingerprint from .github/workflows/tandoor-release.yml.
# Preview builds are credential-free and must NEVER be signed with this upload key.
PLAY_UPLOAD_CERT_SHA256 = "f2fe3d2ca80efeb11dcb1bc82dc3e014c84272e411f4863949423f5287cdcfa0"

PUBLIC_DEBUG_CERT_SHA256 = "331b24685b4c1f409e201e87e714d5804aee82abb55715f8f84f867e6ff9f8d3"
DEBUG_KEYSTORE_REL = Path("androidApp/debug-signing.ks")
DEBUG_KEY_ALIAS = "androiddebugkey"
DEBUG_KEY_PASSWORD = "android"
PREVIEW_RES_REL = "androidApp/src/preview/res"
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
    "ORG_GRADLE_PROJECT_previewBuild",
    "ORG_GRADLE_PROJECT_versionCode",
    "ORG_GRADLE_PROJECT_releasePr",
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
HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")
COLON_HEX64_RE = re.compile(r"^[0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){31}$")
COLOR_HEX_RE = re.compile(r"^#?(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
APK_DEX_RE = re.compile(r"^classes(?:([2-9]|[1-9][0-9]+))?\.dex$")
APK_LIB_RE = re.compile(r"^lib/([^/]+)/[^/]+\.so$")
APK_SERVICE_RE = re.compile(r"^META-INF/services/([^/]+)$")
SIG_SF_RE = re.compile(r"^META-INF/[^/]+\.SF$", re.IGNORECASE)
SIG_BLOCK_RE = re.compile(r"^META-INF/[^/]+\.(?:RSA|DSA|EC)$", re.IGNORECASE)

APP_METADATA_ENTRY = "META-INF/com/android/build/gradle/app-metadata.properties"
PROFILE_ENTRY = "assets/dexopt/baseline.prof"
PROFILE_META_ENTRY = "assets/dexopt/baseline.profm"

FRAMEWORK_COMPONENT_PREFIXES = ("android.", "com.android.internal.")
KNOWN_ABIS = frozenset({
    "armeabi",
    "armeabi-v7a",
    "arm64-v8a",
    "x86",
    "x86_64",
    "mips",
    "mips64",
    "riscv64",
})

UNVERIFIED_RUNTIME_LIMITS = (
    "Bytecode and runtime execution equivalence are not verified (static preview APK structural, signing, overlay, ABI, profile, and R8 parity only).",
    "Device installation, on-device launch, UI flows, release crash symbolication, live push delivery, and backend/Firebase integrations are not verified.",
    "Preview builds use the repository's public debug signing key and never exercise Play upload signing, Play App Signing, or AAB split delivery.",
    "No release artifact is published or distributed; passing this check does not authorize publication.",
)

MAX_VERSION_CODE = 2147483647


class Blocked(Exception):
    """Fail-closed parity block with redacted fixed labels, standard ABIs, and counts."""


# ---- Validation & property parsing ----

def normalize_fingerprint(value):
    if not isinstance(value, str):
        raise Blocked("invalid expected signing certificate SHA-256 fingerprint")
    cleaned = value.strip()
    for prefix in ("sha256:", "sha-256:"):
        if cleaned.lower().startswith(prefix):
            cleaned = cleaned[len(prefix):].strip()
            break
    if COLON_HEX64_RE.fullmatch(cleaned):
        return cleaned.replace(":", "").lower()
    if HEX64_RE.fullmatch(cleaned):
        return cleaned.lower()
    raise Blocked("invalid expected signing certificate SHA-256 fingerprint")


def normalize_expected_abis(abis):
    if abis is None:
        return None
    raw = [part.strip() for part in abis.split(",")] if isinstance(abis, str) else [str(part).strip() for part in abis]
    if not raw or any(not item for item in raw):
        raise Blocked("invalid expected ABI list")
    unknown = sorted(set(raw) - KNOWN_ABIS)
    if unknown:
        raise Blocked(f"unknown expected ABI count={len(unknown)}")
    return frozenset(raw)


def normalize_preview_colors(colors):
    if colors is None:
        return None
    raw = [part.strip() for part in colors.split(",")] if isinstance(colors, str) else [str(part).strip() for part in colors]
    if not raw or any(not item for item in raw):
        raise Blocked("invalid expected preview color list")
    normalized = []
    for item in raw:
        if not COLOR_HEX_RE.fullmatch(item):
            raise Blocked("invalid expected preview color format")
        hex_part = item.lstrip("#").lower()
        normalized.append(hex_part if len(hex_part) == 8 else f"ff{hex_part}")
    return tuple(dict.fromkeys(normalized))


def validate_version_inputs(version_code=1, release_pr=None):
    if isinstance(version_code, bool) or not isinstance(version_code, int) or not (1 <= version_code <= MAX_VERSION_CODE):
        raise Blocked("invalid preview versionCode")
    if release_pr is not None:
        if isinstance(release_pr, bool) or not isinstance(release_pr, int) or release_pr < 1:
            raise Blocked("invalid preview releasePr")
    return version_code, release_pr


def validate_preview_identity(
    *,
    expected_package=DEFAULT_PREVIEW_PACKAGE,
    expected_version_code=None,
    expected_version_name=None,
    expected_label=DEFAULT_PREVIEW_LABEL,
):
    if not isinstance(expected_package, str) or not PACKAGE_RE.fullmatch(expected_package):
        raise Blocked("invalid expected preview package name")
    if not expected_package.endswith(".preview") or expected_package.endswith(".debug"):
        raise Blocked("expected preview package must use .preview suffix")
    if expected_version_code is not None:
        if (
            isinstance(expected_version_code, bool)
            or not isinstance(expected_version_code, int)
            or not (1 <= expected_version_code <= MAX_VERSION_CODE)
        ):
            raise Blocked("invalid expected preview versionCode")
    if expected_version_name is not None:
        if (
            not isinstance(expected_version_name, str)
            or not expected_version_name.strip()
            or "\r" in expected_version_name
            or "\n" in expected_version_name
        ):
            raise Blocked("invalid expected preview versionName")
        if not expected_version_name.endswith("-preview") or expected_version_name.endswith("-debug"):
            raise Blocked("expected preview versionName must use -preview suffix")
    if expected_label is not None:
        if (
            not isinstance(expected_label, str)
            or not expected_label.strip()
            or "\r" in expected_label
            or "\n" in expected_label
        ):
            raise Blocked("invalid expected preview application label")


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

    validate_preview_identity(
        expected_package=DEFAULT_PREVIEW_PACKAGE,
        expected_version_code=version_code,
        expected_version_name=version_name,
        expected_label=preview_label,
    )

    org_env = {
        "ORG_GRADLE_PROJECT_previewBuild": "true",
        "ORG_GRADLE_PROJECT_versionCode": str(version_code),
    }
    gradle_props = [
        "-PpreviewBuild=true",
        f"-PversionCode={version_code}",
    ]
    if release_pr is not None:
        org_env["ORG_GRADLE_PROJECT_releasePr"] = str(release_pr)
        gradle_props.append(f"-PreleasePr={release_pr}")

    return {
        "package": DEFAULT_PREVIEW_PACKAGE,
        "app_version_base": app_version_base,
        "version_code": version_code,
        "release_pr": release_pr,
        "version_name": version_name,
        "label": preview_label,
        "preview_colors": preview_colors,
        "preview_res_rel": PREVIEW_RES_REL,
        "debug_keystore": debug_keystore,
        "org_gradle_project_env": org_env,
        "gradle_property_args": tuple(gradle_props),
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
            raise Blocked("unsupported preview Gradle property override")
        for key, value in preview_env.items():
            if not isinstance(value, str) or not value.strip() or "\r" in value or "\n" in value:
                raise Blocked("invalid preview Gradle property value")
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


# ---- Disposable checkout & Tandoor model execution ----

def checkout(source, dest, env):
    if not source.is_dir():
        raise Blocked("source checkout not found")
    # A local clone of HEAD excludes untracked files, gitignored secrets, and build outputs.
    run(source, env, ["git", "clone", "--quiet", "--local", "--shared", "--", str(source), str(dest)], "clone")
    for rel in FORBIDDEN_CHECKOUT_ENTRIES:
        entry = dest / rel
        if entry.exists() or entry.is_symlink():
            raise Blocked("unexpected credential or local configuration file in checkout")

    # HomeSafe may carry a committed Android debug Tandoor model alongside Gradle.
    # Mirror Tandoor's own homesafe.py: unlink the disposable copy of that debug
    # model in this scratch clone so preview release imports independently.
    lock = dest / "tandoor.lock"
    model = dest / "tandoor.xdl"
    if lock.is_file() and model.is_file() and not lock.is_symlink() and not model.is_symlink():
        data = lock.read_bytes()
        if b"\n[import]\ndebug\n" in data and b"\n[import scope]\nandroid\n" in data:
            files = list(dest.rglob("tandoor.xdl"))
            if any(path.is_symlink() or not path.is_file() for path in files):
                raise Blocked("expected regular Android debug model files")
            for path in files:
                path.unlink()
            lock.unlink()

    if (
        (dest / "tandoor.lock").exists()
        or (dest / "tandoor.lock").is_symlink()
        or (dest / "tandoor.xdl").exists()
        or (dest / "tandoor.xdl").is_symlink()
        or any(dest.rglob("tandoor.xdl"))
    ):
        raise Blocked("expected a fresh Gradle checkout or committed Android debug model")


def classify_message(message):
    if "Gradle adds a source or generated directory" in message or "src/preview/res" in message:
        return "variant-source-overlay"
    for needle, label in (
        ("unknown option", "cli"),
        ("outside the Android import", "android-scope"),
        ("no Android targets", "android-scope"),
        ("Android import needs", "android-scope"),
        ("check scope differs", "android-scope"),
        ("devCompileOnly", "hot-reload"),
        ("Compose", "compose"),
        ("Room", "room"),
        ("Metro", "metro"),
        ("KMP", "multiplatform"),
        ("KSP", "processor"),
        ("kapt", "processor"),
        ("processor", "processor"),
        ("Tandoor cannot verify Gradle's", "gradle-task"),
        ("source or generated directory", "sources"),
        ("source set", "sources"),
        ("signing", "signing"),
        ("keystore", "signing"),
        ("plugin", "plugin"),
        ("class path", "classpath"),
        ("tandoor.lock", "lock"),
        ("TANDOOR_STRICT_IMPORT", "strict-import"),
        ("Gradle failed", "gradle"),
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


def run_tandoor(root, env, stage, variant, *args, tandoor_bin="tandoor"):
    try:
        result = subprocess.run(
            [str(tandoor_bin), stage, *args, "--variant", variant, "--json"],
            cwd=root,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
    except FileNotFoundError:
        raise Blocked(f"{stage}: tandoor executable not found") from None
    try:
        report = json.loads(result.stdout)
    except ValueError:
        raise Blocked(f"{stage}: no valid JSON report (exit={result.returncode})") from None
    if not isinstance(report, dict):
        raise Blocked(f"{stage}: no valid JSON report (exit={result.returncode})")
    gaps = report.get("gaps")
    order = report.get("order")
    if result.returncode or report.get("ok") is not True or gaps or order:
        counts = Counter()
        failed_steps = Counter()
        preview_overlay_gap = False
        for item in report.get("errors") or ():
            message = item.get("message", "") if isinstance(item, dict) else ""
            if message.startswith((
                "Tandoor would build",
                "Say it in",
                "Tandoor differs from",
                "Android-only import differs from",
            )):
                continue
            if PREVIEW_RES_REL in message:
                preview_overlay_gap = True
            counts[classify_message(message)] += 1
        failures = report.get("failed")
        for item in failures if isinstance(failures, list) else ():
            if not isinstance(item, dict):
                failed_steps["other"] += 1
                continue
            failed_steps[classify_step(str(item.get("step", "")))] += 1
            for err in item.get("errors") or ():
                message = err.get("message", "") if isinstance(err, dict) else ""
                if PREVIEW_RES_REL in message:
                    preview_overlay_gap = True
                counts[classify_message(message)] += 1
        if isinstance(gaps, list):
            for gap in gaps:
                text = str(gap)
                if PREVIEW_RES_REL in text:
                    preview_overlay_gap = True
                if not counts:
                    counts[classify_message(text)] += 1
        gap_count = len(gaps) if isinstance(gaps, list) else 0
        order_count = len(order) if isinstance(order, list) else 0
        detail = f"{stage}: gaps={gap_count} order={order_count} errors={dict(counts)}"
        if failed_steps:
            detail += f" failed={dict(failed_steps)}"
        if preview_overlay_gap:
            detail += f" unsupported_preview_overlay={PREVIEW_RES_REL}"
        raise Blocked(detail)
    if stage in ("import", "check") and (report.get("variant") != variant or gaps != [] or order != []):
        raise Blocked(f"{stage}: incomplete comparison")
    return report


def verify_imported_preview_model(project, spec):
    """Fail closed if the imported Gradle model or XDL dropped preview properties."""
    model_path = project / ".tandoor/gradle.json"
    if not model_path.is_file():
        raise Blocked("import: missing .tandoor/gradle.json")
    try:
        model = json.loads(model_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise Blocked("import: unreadable .tandoor/gradle.json") from None
    modules = model.get("modules")
    if not isinstance(modules, list):
        raise Blocked("import: missing modules in gradle.json")
    app_mod = next((m for m in modules if isinstance(m, dict) and m.get("path") == ":androidApp"), None)
    if app_mod is None:
        raise Blocked("import: missing :androidApp module in gradle.json")
    effective = app_mod.get("effective")
    if not isinstance(effective, dict):
        raise Blocked("import: missing effective variant data for :androidApp")
    if effective.get("applicationId") != spec["package"]:
        raise Blocked("import: Gradle preview applicationId does not match expected preview package")
    if effective.get("versionCode") != spec["version_code"]:
        raise Blocked("import: Gradle preview versionCode does not match expected versionCode")
    if effective.get("versionName") != spec["version_name"]:
        raise Blocked("import: Gradle preview versionName does not match expected versionName")
    if effective.get("minify") is not True:
        raise Blocked("import: Gradle preview release does not have R8 minification enabled")
    signing = effective.get("signing")
    if not isinstance(signing, dict):
        raise Blocked("import: missing signing config in preview release model")
    signing_file = str(signing.get("file") or "")
    if signing.get("alias") != DEBUG_KEY_ALIAS or Path(signing_file).name != DEBUG_KEYSTORE_REL.name:
        raise Blocked("import: preview release must use committed debug-signing.ks")

    variant_sources = app_mod.get("variantSources")
    res_dirs = variant_sources.get("res") if isinstance(variant_sources, dict) else None
    if not isinstance(res_dirs, list) or not any(
        isinstance(d, str) and d.replace("\\", "/").endswith(f"/{PREVIEW_RES_REL}")
        for d in res_dirs
    ):
        raise Blocked("import: Gradle preview model is missing androidApp/src/preview/res overlay")

    xdl_path = project / "androidApp/tandoor.xdl"
    if not xdl_path.is_file():
        raise Blocked("import: missing androidApp/tandoor.xdl")
    xdl_text = xdl_path.read_text(encoding="utf-8")
    base_version_name = spec["version_name"].removesuffix("-preview")
    for required in (
        'debugKeystore "debug-signing.ks"',
        'release: { res ["src/preview/res"] }',
        f"versionCode {spec['version_code']}",
        f'versionName "{base_version_name}"',
        'applicationIdSuffix ".preview"',
        'versionNameSuffix "-preview"',
        "minify true",
        "shrinkResources true",
        "signing :debug",
    ):
        if required not in xdl_text:
            raise Blocked("import: generated androidApp/tandoor.xdl does not match preview release settings")


# ---- Pure-Python DEX, binary XML, baseline profile, and R8 parsers ----

def xml_without_lines(data):
    """Zero ResXMLTree_node lineNumber fields in binary Android XML."""
    if len(data) < 8 or struct.unpack_from("<HHI", data) != (3, 8, len(data)):
        return None
    result = bytearray(data)
    offset = 8
    while offset < len(data):
        if offset + 8 > len(data):
            return None
        kind, header, size = struct.unpack_from("<HHI", data, offset)
        if not 8 <= header <= size <= len(data) - offset:
            return None
        if 0x100 <= kind <= 0x104:
            if header != 16:
                return None
            struct.pack_into("<I", result, offset + 8, 0)
        offset += size
    return bytes(result)


def normalize_resources(data):
    lines = data.splitlines()
    for i, line in enumerate(lines):
        if re.match(rb"^      \([^)]*\) \(attr\) ", line):
            end = i + 1
            while end < len(lines) and lines[end].startswith(b"        "):
                end += 1
            lines[i + 1:end] = sorted(lines[i + 1:end])
    return b"\n".join(lines)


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


def validate_baseline_profile(prof_bytes, profm_bytes, dex_meta, side, *, expected_prof_version=b"010\0"):
    if (
        len(prof_bytes) < 8
        or not prof_bytes.startswith(b"pro\0")
        or not prof_bytes[4:7].isdigit()
        or prof_bytes[7:8] != b"\0"
    ):
        raise Blocked(f"invalid baseline profile header in {side} APK")
    if expected_prof_version is not None and prof_bytes[4:8] != expected_prof_version:
        raise Blocked(f"unexpected baseline profile format in {side} APK")
    if (
        len(profm_bytes) < 8
        or not profm_bytes.startswith(b"prm\0")
        or not profm_bytes[4:7].isdigit()
        or profm_bytes[7:8] != b"\0"
    ):
        raise Blocked(f"invalid baseline profile metadata header in {side} APK")

    if prof_bytes[4:8] == b"010\0":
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
        for _ in range(num_dex):
            if off + 16 > len(body):
                raise Blocked(f"corrupted baseline profile payload in {side} APK")
            pk_sz, _type_cnt, _hot_sz, dex_crc32, num_mids = struct.unpack_from("<HHIII", body, off)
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
        expected_dex = {
            dex_name: (info["crc32"], info["method_ids_size"])
            for dex_name, info in dex_meta.items()
        }
        if prof_dex != expected_dex:
            raise Blocked(f"baseline profile does not match DEX checksums in {side} APK")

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


def parse_proguard_map_details(path, side):
    if not path.is_file():
        raise Blocked(f"missing R8 mapping.txt for {side}")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        raise Blocked(f"unreadable R8 mapping.txt for {side}") from None
    classes = set()
    compose = Counter()
    obf_to_orig = {}
    orig_to_obf = {}
    synth_classes = set()
    inlined_classes = set()
    current_orig = None
    in_compose = False
    seen_member = False

    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        if not line.startswith(" ") and " -> " in line and line.rstrip().endswith(":"):
            original, obfuscated = line.rstrip()[:-1].split(" -> ", 1)
            original, obfuscated = original.strip(), obfuscated.strip()
            if original and obfuscated:
                classes.add(original)
                orig_to_obf[original] = obfuscated
                if obfuscated in obf_to_orig and obf_to_orig[obfuscated] != original:
                    raise Blocked(f"ambiguous obfuscated class mapping in {side} mapping.txt")
                obf_to_orig[obfuscated] = original
                if "$$ExternalSynthetic" in original:
                    synth_classes.add(original)
            current_orig = original or None
            in_compose = line.strip() == "ComposeStackTrace -> $$compose:"
            seen_member = False
        elif current_orig is not None:
            if line.startswith("    #"):
                if (
                    not seen_member
                    and not line.startswith("      ")
                    and '"com.android.tools.r8.synthesized"' in line
                ):
                    synth_classes.add(current_orig)
            elif line.startswith(" ") and " -> " in line:
                seen_member = True
                if in_compose:
                    compose[line.strip()] += 1
                else:
                    left = line.split(" -> ", 1)[0].strip()
                    if "(" in left:
                        before_paren = left.split("(", 1)[0]
                        if " " in before_paren:
                            member_ref = before_paren.rsplit(" ", 1)[1]
                            if "." in member_ref:
                                inlined_classes.add(member_ref.rsplit(".", 1)[0])
    if not classes:
        raise Blocked(f"empty or invalid R8 mapping.txt for {side}")
    kept_classes = {
        orig
        for orig, obf in orig_to_obf.items()
        if orig == obf and orig not in synth_classes and orig != "ComposeStackTrace"
    }
    return {
        "classes": classes,
        "compose": compose,
        "obf_to_orig": obf_to_orig,
        "orig_to_obf": orig_to_obf,
        "synth_classes": synth_classes,
        "kept_classes": kept_classes,
        "inlined_classes": inlined_classes,
    }


def parse_r8_configuration(path, side):
    if not path.is_file():
        raise Blocked(f"missing R8 configuration.txt for {side}")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        raise Blocked(f"unreadable R8 configuration.txt for {side}") from None
    non_empty = [line.split("#", 1)[0].strip() for line in text.splitlines()]
    non_empty = [line for line in non_empty if line]
    if not non_empty:
        raise Blocked(f"empty R8 configuration.txt for {side}")
    chunks = re.split(r"\n(?=-)", "\n".join(non_empty))
    rules = Counter(" ".join(chunk.split()) for chunk in chunks if chunk.strip())
    if not rules:
        raise Blocked(f"empty R8 configuration.txt for {side}")
    return rules


def parse_r8_seeds(path, side):
    try:
        lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    except (OSError, UnicodeDecodeError):
        raise Blocked(f"unreadable R8 seeds.txt for {side}") from None
    if not lines:
        raise Blocked(f"empty R8 seeds.txt for {side}")
    return Counter(lines)


def locate_r8_reports(report_dir, side):
    base = Path(report_dir)
    if not base.is_dir():
        raise Blocked(f"missing {side} R8 report directory")
    mapping = base / "mapping.txt"
    config = base / "r8/configuration.txt" if (base / "r8/configuration.txt").is_file() else base / "configuration.txt"
    seeds = base / "r8/seeds.txt" if (base / "r8/seeds.txt").is_file() else base / "seeds.txt"
    if not mapping.is_file():
        raise Blocked(f"missing R8 mapping.txt for {side}")
    if not config.is_file():
        raise Blocked(f"missing R8 configuration.txt for {side}")
    return mapping, config, (seeds if seeds.is_file() else None)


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


def _parse_app_metadata(raw, side):
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise Blocked(f"invalid UTF-8 in {side} app-metadata.properties") from None
    props = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "!")):
            continue
        if "=" not in stripped:
            raise Blocked(f"malformed app-metadata.properties in {side} APK")
        key, val = stripped.split("=", 1)
        key = key.strip()
        if not key:
            raise Blocked(f"malformed app-metadata.properties in {side} APK")
        props[key] = val.strip()
    if not props:
        raise Blocked(f"empty app-metadata.properties in {side} APK")
    return props


def _parse_service_loader_entry(raw_iface, raw_bytes, obf_to_orig, dex_classes, side):
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        raise Blocked(f"invalid UTF-8 in {side} service loader entry") from None
    providers = []
    for line in text.splitlines():
        cleaned = line.split("#", 1)[0].strip()
        if not cleaned:
            continue
        if cleaned not in dex_classes:
            raise Blocked(f"service loader provider missing from {side} DEX")
        orig_impl = obf_to_orig.get(cleaned, cleaned)
        impl_obf = cleaned in obf_to_orig and obf_to_orig[cleaned] != cleaned
        providers.append((orig_impl, impl_obf))
    if not providers:
        raise Blocked(f"empty service loader entry in {side} APK")
    orig_iface = obf_to_orig.get(raw_iface, raw_iface)
    iface_obf = raw_iface in obf_to_orig and obf_to_orig[raw_iface] != raw_iface
    return orig_iface, (iface_obf, tuple(sorted(providers)))


def _is_signature_entry(name):
    return (
        name == "META-INF/MANIFEST.MF"
        or bool(SIG_SF_RE.fullmatch(name))
        or bool(SIG_BLOCK_RE.fullmatch(name))
    )


def _entry_bucket(name):
    if name.startswith("res/"):
        return "res"
    if name.startswith("assets/"):
        return "assets"
    if name.startswith("lib/"):
        return "lib"
    if name.startswith("META-INF/"):
        return "META-INF"
    return "other"


def _inspect_dm_sidecars(apk_path, dex_meta, side):
    """Locate and validate optional .dm baseline profile sidecars next to an APK."""
    found = {}
    meta_file = apk_path.parent / "output-metadata.json"
    if meta_file.is_file():
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise Blocked(f"unreadable output-metadata.json for {side} APK") from None
        for item in meta.get("baselineProfiles") or ():
            if not isinstance(item, dict):
                raise Blocked(f"malformed baselineProfiles metadata for {side} APK")
            api = item.get("minApi")
            profiles = item.get("baselineProfiles")
            if api not in (28, 31) or api in found or not isinstance(profiles, list) or len(profiles) != 1:
                raise Blocked(f"malformed .dm sidecar entry for {side} APK")
            dm_path = apk_path.parent / profiles[0]
            if not dm_path.is_file():
                raise Blocked(f"missing .dm sidecar for {side} APK")
            found[api] = dm_path
    else:
        profile_dir = apk_path.parent / "profile"
        if profile_dir.is_dir():
            for api in (28, 31):
                dm_path = profile_dir / str(api) / apk_path.with_suffix(".dm").name
                if dm_path.is_file():
                    found[api] = dm_path
            all_dms = set(profile_dir.rglob("*.dm"))
            if all_dms != set(found.values()):
                raise Blocked(f"unexpected .dm sidecar layout for {side} APK")

    for api, dm_path in found.items():
        expected_ver = b"010\0" if api == 28 else b"015\0"
        try:
            with ZipFile(dm_path) as dm_zip:
                dm_names = dm_zip.namelist()
                if set(dm_names) != {"primary.prof", "primary.profm"} or len(dm_names) != 2:
                    raise Blocked(f"invalid .dm sidecar contents in {side} APK")
                validate_baseline_profile(
                    dm_zip.read("primary.prof"),
                    dm_zip.read("primary.profm"),
                    dex_meta,
                    side,
                    expected_prof_version=expected_ver,
                )
        except BadZipFile:
            raise Blocked(f"invalid .dm sidecar archive for {side} APK") from None
        except OSError:
            raise Blocked(f"unreadable .dm sidecar for {side} APK") from None
    return tuple(sorted(found.keys()))


def _format_r8_class_diff(ref_pg, cand_pg):
    only_ref = ref_pg["classes"] - cand_pg["classes"]
    only_cand = cand_pg["classes"] - ref_pg["classes"]
    synth_ref = len(only_ref & ref_pg["synth_classes"])
    synth_cand = len(only_cand & cand_pg["synth_classes"])
    real_ref = only_ref - ref_pg["synth_classes"]
    real_cand = only_cand - cand_pg["synth_classes"]
    merged_ref = len(real_ref & cand_pg["inlined_classes"])
    merged_cand = len(real_cand & ref_pg["inlined_classes"])
    unmerged_ref = len(real_ref - cand_pg["inlined_classes"])
    unmerged_cand = len(real_cand - ref_pg["inlined_classes"])
    return (
        f"R8 mapping classes differ (only_gradle={len(only_ref)} only_tandoor={len(only_cand)}; "
        f"synth={synth_ref}/{synth_cand} merged={merged_ref}/{merged_cand} "
        f"unmerged={unmerged_ref}/{unmerged_cand})"
    )


def _compare_counter(ref_counter, cand_counter):
    return sum((ref_counter - cand_counter).values()), sum((cand_counter - ref_counter).values())


def compare_preview_apks(
    reference_apk,
    candidate_apk,
    *,
    reference_r8,
    candidate_r8,
    expected_package=DEFAULT_PREVIEW_PACKAGE,
    expected_version_code=None,
    expected_version_name=None,
    expected_label=DEFAULT_PREVIEW_LABEL,
    expected_preview_colors=DEFAULT_PREVIEW_COLORS,
    expected_cert_sha256=None,
    expected_abis=None,
    build_tools_version=None,
    env=None,
):
    """Run strict fail-closed static parity qualification of preview release APKs."""
    validate_preview_identity(
        expected_package=expected_package,
        expected_version_code=expected_version_code,
        expected_version_name=expected_version_name,
        expected_label=expected_label,
    )
    expected_abi_set = normalize_expected_abis(expected_abis)
    expected_colors = normalize_preview_colors(expected_preview_colors) if expected_preview_colors else None
    expected_fp = normalize_fingerprint(expected_cert_sha256) if expected_cert_sha256 is not None else None
    if expected_fp is not None and hmac.compare_digest(expected_fp, PLAY_UPLOAD_CERT_SHA256):
        raise Blocked("refusing Play upload certificate in credential-free preview mode")

    ref_path, cand_path = Path(reference_apk), Path(candidate_apk)
    if not ref_path.is_file():
        raise Blocked("missing reference preview APK")
    if not cand_path.is_file():
        raise Blocked("missing candidate preview APK")
    if reference_r8 is None:
        raise Blocked("missing reference R8 report directory")
    if candidate_r8 is None:
        raise Blocked("missing candidate R8 report directory")

    run_env = dict(os.environ if env is None else env)
    tools = find_build_tools(run_env, preferred=build_tools_version)

    def sdk_tool(apk, *args):
        return run(apk.parent, run_env, [tools / args[0], *args[1:]], args[0])

    def xml_tree(apk, name):
        tree = sdk_tool(apk, "aapt2", "dump", "xmltree", apk, "--file", name)
        if not re.search(rb"^ *E: ", tree, re.M):
            raise Blocked("incomplete APK XML inspection")
        return re.sub(rb"^( *[NE]: .*) \(line=\d+\)$", rb"\1", tree, flags=re.M)

    # 1. Locate & parse R8 reports first so service-loader deobfuscation can use mapping.txt.
    ref_map_path, ref_cfg_path, ref_seeds_path = locate_r8_reports(reference_r8, "reference")
    cand_map_path, cand_cfg_path, cand_seeds_path = locate_r8_reports(candidate_r8, "candidate")
    ref_pg = parse_proguard_map_details(ref_map_path, "reference")
    cand_pg = parse_proguard_map_details(cand_map_path, "candidate")
    ref_rules = parse_r8_configuration(ref_cfg_path, "reference")
    cand_rules = parse_r8_configuration(cand_cfg_path, "candidate")

    def inspect_one(apk, pg_details, side):
        # Alignment & APK signature verification
        sdk_tool(apk, "zipalign", "-c", "-P", "16", "4", apk)
        certs = sdk_tool(apk, "apksigner", "verify", "--verbose", "--print-certs", apk)
        signer_fp = parse_signer(certs, side)
        if hmac.compare_digest(signer_fp, PLAY_UPLOAD_CERT_SHA256):
            raise Blocked(f"{side} preview APK is signed with Play upload certificate")
        if expected_fp is not None and not hmac.compare_digest(signer_fp, expected_fp):
            raise Blocked(f"{side} preview APK signer does not match expected debug certificate")

        # Identity, manifest, resources, and preview overlay
        badging = parse_badging(sdk_tool(apk, "aapt2", "dump", "badging", apk), side)
        if badging["package"] != expected_package:
            raise Blocked(f"{side} preview APK package does not match expected preview package")
        if expected_version_code is not None and badging["version_code"] != expected_version_code:
            raise Blocked(f"{side} preview APK versionCode does not match expected versionCode")
        if expected_version_name is not None and badging["version_name"] != expected_version_name:
            raise Blocked(f"{side} preview APK versionName does not match expected versionName")
        if not badging["version_name"].endswith("-preview") or badging["version_name"].endswith("-debug"):
            raise Blocked(f"{side} preview APK versionName must use -preview suffix")
        if expected_label is not None and badging["label"] != expected_label:
            raise Blocked(f"{side} preview APK application label does not match expected preview label")

        manifest_tree = xml_tree(apk, "AndroidManifest.xml")
        manifest_info = parse_manifest_xmltree(manifest_tree, side)
        if badging["launcher"] not in (None, manifest_info["launcher"]):
            raise Blocked(f"{side} launcher disagrees with manifest")
        badging["launcher"] = manifest_info["launcher"]
        if manifest_info["package"] != badging["package"]:
            raise Blocked(f"{side} preview APK manifest package disagrees with badging")

        resources = normalize_resources(sdk_tool(apk, "aapt2", "dump", "resources", apk))
        if b"resource 0x" not in resources:
            raise Blocked(f"incomplete resource table in {side} APK")
        verify_preview_overlay(
            apk,
            resources,
            xml_tree,
            expected_label=expected_label,
            expected_preview_colors=expected_colors,
            side=side,
        )

        # Archive structure, DEX, native libs, baseline profile, services, payload
        try:
            with ZipFile(apk) as archive:
                names = archive.namelist()
                if len(names) != len(set(names)):
                    raise Blocked(f"duplicate ZIP entries in {side} APK")
                file_names = [n for n in names if not n.endswith("/")]
                name_set = set(file_names)
                if "AndroidManifest.xml" not in name_set or "resources.arsc" not in name_set:
                    raise Blocked(f"missing AndroidManifest.xml or resources.arsc in {side} APK")

                dex_meta = {}
                dex_indices = set()
                dex_versions = set()
                dex_classes = set()
                for name in file_names:
                    m = APK_DEX_RE.fullmatch(name)
                    if not m:
                        if name.endswith(".dex") and "/" not in name:
                            raise Blocked(f"unexpected DEX entry layout in {side} APK")
                        continue
                    idx = 1 if m.group(1) is None else int(m.group(1))
                    dex_indices.add(idx)
                    info = parse_dex_bytes(archive.read(name), side)
                    dex_versions.add(info["version"])
                    overlap = dex_classes & info["classes"]
                    if overlap:
                        raise Blocked(f"duplicate class definition across {side} DEX files")
                    dex_classes.update(info["classes"])
                    dex_meta[name] = info

                if not dex_meta or dex_indices != set(range(1, len(dex_meta) + 1)):
                    raise Blocked(f"missing or non-contiguous DEX files in {side} APK")
                if len(dex_versions) != 1:
                    raise Blocked(f"inconsistent DEX versions in {side} APK")

                # Verify R8 obfuscation actually took effect in DEX
                obfuscated_in_dex = sum(
                    1
                    for cls in dex_classes
                    if cls in pg_details["obf_to_orig"] and pg_details["obf_to_orig"][cls] != cls
                )
                if obfuscated_in_dex == 0:
                    raise Blocked(f"{side} preview APK does not show R8 obfuscated classes in DEX")

                # Verify all manifest component classes survived R8
                missing_components = {}
                for tag, cls_names in manifest_info["components"].items():
                    missing_count = sum(1 for cls_name in cls_names if cls_name not in dex_classes)
                    if missing_count:
                        missing_components[tag] = missing_count
                if missing_components:
                    raise Blocked(f"missing manifest component classes in {side} DEX ({missing_components})")

                # Baseline profile presence & DEX checksum binding
                if PROFILE_ENTRY not in name_set or PROFILE_META_ENTRY not in name_set:
                    raise Blocked(f"missing baseline profile in {side} preview release APK")
                validate_baseline_profile(
                    archive.read(PROFILE_ENTRY),
                    archive.read(PROFILE_META_ENTRY),
                    dex_meta,
                    side,
                    expected_prof_version=b"010\0",
                )

                # Native libraries & ABIs
                abis = set()
                native_hashes = {}
                for name in file_names:
                    if not name.startswith("lib/"):
                        continue
                    m = APK_LIB_RE.fullmatch(name)
                    if not m:
                        raise Blocked(f"malformed native library path in {side} APK")
                    abi = m.group(1)
                    if abi not in KNOWN_ABIS:
                        raise Blocked(f"unknown ABI in {side} APK")
                    abis.add(abi)
                    native_hashes[name] = hashlib.sha256(archive.read(name)).hexdigest()

                # App metadata
                has_app_metadata = APP_METADATA_ENTRY in name_set
                app_metadata = (
                    _parse_app_metadata(archive.read(APP_METADATA_ENTRY), side)
                    if has_app_metadata
                    else None
                )

                # Non-DEX entries, service loaders, compression types
                services = {}
                compress_types = {}
                payload_entries = {}
                for name in file_names:
                    if _is_signature_entry(name):
                        continue
                    ctype = archive.getinfo(name).compress_type
                    svc_match = APK_SERVICE_RE.fullmatch(name)
                    if svc_match:
                        raw_iface = svc_match.group(1)
                        orig_iface, svc_val = _parse_service_loader_entry(
                            raw_iface,
                            archive.read(name),
                            pg_details["obf_to_orig"],
                            dex_classes,
                            side,
                        )
                        if orig_iface in services:
                            raise Blocked(f"duplicate deobfuscated service loader entry in {side} APK")
                        services[orig_iface] = svc_val
                        compress_types[("service", orig_iface)] = (ctype, "services")
                        continue
                    if APK_DEX_RE.fullmatch(name):
                        continue
                    compress_types[("entry", name)] = (ctype, _entry_bucket(name))
                    if name in ("AndroidManifest.xml", "resources.arsc", PROFILE_ENTRY, PROFILE_META_ENTRY):
                        continue
                    payload_entries[name] = archive.read(name)
        except BadZipFile:
            raise Blocked(f"invalid ZIP archive for {side} APK") from None
        except OSError:
            raise Blocked(f"unreadable {side} APK") from None

        dm_apis = _inspect_dm_sidecars(apk, dex_meta, side)
        return {
            "signer": signer_fp,
            "badging": badging,
            "manifest_tree": manifest_tree,
            "resources": resources,
            "dex_version": next(iter(dex_versions)),
            "dex_files": len(dex_meta),
            "dex_class_defs": len(dex_classes),
            "abis": frozenset(abis),
            "native_hashes": native_hashes,
            "has_app_metadata": has_app_metadata,
            "app_metadata": app_metadata,
            "services": services,
            "compress_types": compress_types,
            "payload_entries": payload_entries,
            "dm_apis": dm_apis,
        }

    ref = inspect_one(ref_path, ref_pg, "reference")
    cand = inspect_one(cand_path, cand_pg, "candidate")

    # 2. Cross-compare reference vs candidate (fail closed on first mismatch)
    if not hmac.compare_digest(ref["signer"], cand["signer"]):
        raise Blocked("preview APK signing certificate differs between reference and candidate")

    id_diffs = [
        field
        for field in ("package", "version_code", "version_name", "min_sdk", "target_sdk", "label", "launcher")
        if ref["badging"][field] != cand["badging"][field]
    ]
    if id_diffs:
        raise Blocked(f"preview APK identity differs ({', '.join(id_diffs)})")
    if ref["manifest_tree"] != cand["manifest_tree"]:
        raise Blocked("preview APK decoded AndroidManifest.xml differs")
    if ref["resources"] != cand["resources"]:
        raise Blocked("preview APK resources.arsc differs")
    if ref["dex_version"] != cand["dex_version"]:
        raise Blocked("preview APK DEX version differs")

    # ABIs & native libraries
    if ref["abis"] != cand["abis"]:
        raise Blocked(
            f"preview APK ABIs differ (only_gradle={sorted(ref['abis'] - cand['abis'])} "
            f"only_tandoor={sorted(cand['abis'] - ref['abis'])})"
        )
    if expected_abi_set is not None and ref["abis"] != expected_abi_set:
        raise Blocked(
            f"preview APK ABIs do not match expected (missing={sorted(expected_abi_set - ref['abis'])} "
            f"extra={sorted(ref['abis'] - expected_abi_set)})"
        )
    if ref["native_hashes"].keys() != cand["native_hashes"].keys():
        raise Blocked(
            f"preview APK native library inventory differs ("
            f"only_gradle={len(ref['native_hashes'].keys() - cand['native_hashes'].keys())} "
            f"only_tandoor={len(cand['native_hashes'].keys() - ref['native_hashes'].keys())})"
        )
    native_diffs = sum(1 for k, v in ref["native_hashes"].items() if cand["native_hashes"][k] != v)
    if native_diffs:
        raise Blocked(f"preview APK native library payload differs (count={native_diffs})")

    # .dm sidecars
    if ref["dm_apis"] != cand["dm_apis"]:
        raise Blocked(f"preview APK .dm sidecar API levels differ (gradle={list(ref['dm_apis'])} tandoor={list(cand['dm_apis'])})")

    # app-metadata.properties
    if ref["has_app_metadata"] != cand["has_app_metadata"]:
        raise Blocked("preview APK app-metadata.properties presence differs")
    if ref["app_metadata"] != cand["app_metadata"]:
        raise Blocked("preview APK app-metadata.properties differs")

    # Service loaders
    only_ref_svcs = ref["services"].keys() - cand["services"].keys()
    only_cand_svcs = cand["services"].keys() - ref["services"].keys()
    if only_ref_svcs or only_cand_svcs:
        raise Blocked(
            f"preview APK service loader inventory differs (only_gradle={len(only_ref_svcs)} only_tandoor={len(only_cand_svcs)})"
        )
    svc_diffs = sum(1 for k, v in ref["services"].items() if cand["services"][k] != v)
    if svc_diffs:
        raise Blocked(f"preview APK service loader entries differ (count={svc_diffs})")

    # Non-DEX entry inventory & compression & payload parity
    only_ref_entries = ref["payload_entries"].keys() - cand["payload_entries"].keys()
    only_cand_entries = cand["payload_entries"].keys() - ref["payload_entries"].keys()
    if only_ref_entries or only_cand_entries:
        raise Blocked(
            f"preview APK entry inventory differs ("
            f"only_gradle={dict(Counter(_entry_bucket(n) for n in only_ref_entries))} "
            f"only_tandoor={dict(Counter(_entry_bucket(n) for n in only_cand_entries))})"
        )
    comp_diffs = Counter()
    for key in ref["compress_types"].keys() & cand["compress_types"].keys():
        l_type, bucket = ref["compress_types"][key]
        r_type, _ = cand["compress_types"][key]
        if l_type != r_type:
            comp_diffs[bucket] += 1
    if comp_diffs:
        raise Blocked(f"preview APK entry compression differs ({dict(comp_diffs)})")

    payload_diffs = Counter()
    for name, left in ref["payload_entries"].items():
        right = cand["payload_entries"][name]
        if left == right:
            continue
        if name.startswith("res/"):
            norm_left = xml_without_lines(left)
            if norm_left is not None and norm_left == xml_without_lines(right):
                continue
            if left.startswith(b"\x03\x00\x08\x00") and right.startswith(b"\x03\x00\x08\x00"):
                if xml_tree(ref_path, name) == xml_tree(cand_path, name):
                    continue
        payload_diffs[_entry_bucket(name)] += 1
    if payload_diffs:
        raise Blocked(f"preview APK payload differs ({dict(payload_diffs)})")

    # R8 configuration, seeds, Compose stack trace, kept classes, and class set
    if ref_rules != cand_rules:
        only_ref, only_cand = _compare_counter(ref_rules, cand_rules)
        raise Blocked(f"R8 configuration rules differ (only_gradle={only_ref} only_tandoor={only_cand})")
    if (ref_seeds_path is None) != (cand_seeds_path is None):
        raise Blocked("R8 seeds.txt presence differs")
    seeds_count = 0
    if ref_seeds_path is not None:
        ref_seeds = parse_r8_seeds(ref_seeds_path, "reference")
        cand_seeds = parse_r8_seeds(cand_seeds_path, "candidate")
        if ref_seeds != cand_seeds:
            only_ref, only_cand = _compare_counter(ref_seeds, cand_seeds)
            raise Blocked(f"R8 seeds differ (only_gradle={only_ref} only_tandoor={only_cand})")
        seeds_count = sum(ref_seeds.values())
    if ref_pg["compose"] != cand_pg["compose"]:
        only_ref, only_cand = _compare_counter(ref_pg["compose"], cand_pg["compose"])
        raise Blocked(f"R8 Compose stack trace entries differ (only_gradle={only_ref} only_tandoor={only_cand})")
    only_ref_kept = ref_pg["kept_classes"] - cand_pg["kept_classes"]
    only_cand_kept = cand_pg["kept_classes"] - ref_pg["kept_classes"]
    if only_ref_kept or only_cand_kept:
        raise Blocked(
            f"R8 kept unobfuscated classes differ (only_gradle={len(only_ref_kept)} only_tandoor={len(only_cand_kept)})"
        )
    if ref_pg["classes"] != cand_pg["classes"]:
        raise Blocked(_format_r8_class_diff(ref_pg, cand_pg))

    return {
        "ok": True,
        "scope": "static-preview-apk-parity",
        "credential_free": True,
        "checks": {
            "preview_identity_matched": True,
            "preview_overlay_verified": True,
            "debug_signing_verified_and_matched": True,
            "play_upload_cert_rejected": True,
            "debuggable_false": True,
            "zipaligned_16k": True,
            "version_code": ref["badging"]["version_code"],
            "version_name": ref["badging"]["version_name"],
            "abis": sorted(ref["abis"]),
            "native_libraries": len(ref["native_hashes"]),
            "payload_entries": len(ref["payload_entries"]),
            "services": len(ref["services"]),
            "dex_version": ref["dex_version"],
            "gradle_dex_files": ref["dex_files"],
            "tandoor_dex_files": cand["dex_files"],
            "baseline_profile_verified": True,
            "dm_sidecar_apis": list(ref["dm_apis"]),
            "r8_rules": sum(ref_rules.values()),
            "r8_mapped_classes": len(ref_pg["classes"]),
            "r8_kept_classes": len(ref_pg["kept_classes"]),
            "r8_compose_entries": sum(ref_pg["compose"].values()),
            "r8_seeds": seeds_count,
        },
        "unverified_limits": list(UNVERIFIED_RUNTIME_LIMITS),
    }


# ---- End-to-end Gradle vs Tandoor preview release APK parity gate ----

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


def _preview_models(root, env):
    # checkout() removed the committed debug model, leaving the reviewed
    # module inventory in the Git index. Only those paths may be restaged.
    raw = run(root, env, ["git", "ls-files", "-z", "--", "tandoor.lock", "*.xdl"], "preview model inventory")
    paths = set(os.fsdecode(raw).split("\0")) - {""}
    if (not {"tandoor.lock", "tandoor.xdl", "androidApp/tandoor.xdl"} <= paths
            or any(name != "tandoor.lock" and not re.fullmatch(
                r"(?:(?:features/)?[A-Za-z0-9_-]+/)?tandoor\.xdl", name) for name in paths)):
        raise Blocked("unexpected preview model inventory")
    return paths


def _preview_snapshot(root, expected):
    def failed(error):
        raise error

    files = {}
    try:
        if os.path.lexists(root / ".tandoor/import-pending"):
            raise Blocked("pending preview model")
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
                        or not 0 < info.st_size <= 8 << 20 or path.resolve(strict=True) != path):
                    raise Blocked("unexpected preview model file")
                data = path.read_bytes()
                if not data.strip() or b"\0" in data:
                    raise Blocked("invalid preview model file")
                files[relative] = data
        if files.keys() != expected:
            raise Blocked("incomplete preview model")
        if files:
            lock = files["tandoor.lock"]
            if (lock.count(b"[import]") != 1 or lock.count(b"[import scope]") != 1 or b"[gaps]" in lock
                    or not re.search(rb"^\[import\]\nrelease\n[0-9a-f]{32}\n(?:\n|\Z)", lock, re.M)
                    or not re.search(rb"^\[import scope\]\nandroid\n(?:\n|\Z)", lock, re.M)
                    or b'defaultVariant "release"' not in files["tandoor.xdl"]):
                raise Blocked("invalid preview release model")
        return files
    except (OSError, RuntimeError, ValueError):
        raise Blocked("cannot read preview model") from None


def _standalone_preview(work, candidate, base, model):
    # Use the dependency store, but no Gradle outputs or user caches. Keep
    # gradle-wrapper.properties because strict import fingerprints that input.
    env = dict(base)
    try:
        _preview_snapshot(candidate, set())
        for name in (*FORBIDDEN_CHECKOUT_ENTRIES, ".gradle", "androidApp/build", "build"):
            if os.path.lexists(candidate / name):
                raise Blocked("unexpected preview build state")
        for name in WRAPPERS:
            path = candidate / name
            if path.resolve(strict=True) != path or not path.is_file() or path.stat().st_nlink != 1:
                raise Blocked("invalid preview wrapper")
            path.unlink()
        for name in [*sorted(model.keys() - {"tandoor.lock"}), "tandoor.lock"]:
            path = candidate / name
            if path.parent.resolve(strict=True) != path.parent:
                raise Blocked("redirected preview model destination")
            with path.open("xb") as out:
                os.fchmod(out.fileno(), 0o600)
                out.write(model[name])
        for key in ("HOME", "TMPDIR", "ANDROID_USER_HOME", "GRADLE_USER_HOME"):
            path = work / ("candidate-" + Path(base[key]).name)
            path.mkdir(mode=0o700)
            env[key] = str(path)
        env["JAVA_TOOL_OPTIONS"] = f'-Duser.home="{env["HOME"]}" -Djava.io.tmpdir="{env["TMPDIR"]}"'
        guard = work / "no-gradle"
        guard.mkdir(mode=0o700)
        for name in ("gradle", "gradle.bat", "gradlew", "gradlew.bat"):
            tool = guard / name
            tool.write_text('#!/bin/sh\n: > "${0%/*}/invoked"\nexit 127\n')
            tool.chmod(0o700)
        env["PATH"] = str(guard) + os.pathsep + env["PATH"]
    except (OSError, RuntimeError):
        raise Blocked("cannot stage standalone preview") from None
    return env


def _check_standalone(work, candidate, env, model):
    home = Path(env["GRADLE_USER_HOME"])
    if (not home.is_dir() or home.resolve(strict=True) != home or any(home.iterdir())
            or os.path.lexists(Path(env["HOME"]) / ".gradle") or os.path.lexists(work / "no-gradle/invoked")
            or any(os.path.lexists(candidate / name) for name in
                   (*WRAPPERS, ".gradle", ".tandoor/gradle.json", "androidApp/build", "build"))):
        raise Blocked("unexpected Gradle state in standalone preview")
    if _preview_snapshot(candidate, model.keys()) != model:
        raise Blocked("standalone preview model changed")


def gate(
    source,
    work,
    *,
    version_code=1,
    release_pr=None,
    tandoor_bin="tandoor",
    build_tools_version=None,
    expected_abis=None,
    base_env=None,
    first_frame=False,
    offline_notifications=False,
    export_apk=None,
):
    """Clone committed HEAD, import/build preview release APK with Gradle & Tandoor, and compare."""
    version_code, release_pr = validate_version_inputs(version_code, release_pr)
    expected_abi_set = normalize_expected_abis(expected_abis)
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

    project, reference = work / "project", work / "reference"
    checkout(Path(source), project, base)
    spec = read_preview_spec(project, version_code=version_code, release_pr=release_pr)
    debug_cert_sha256 = export_debug_keystore_sha256(spec["debug_keystore"], base)
    if export_apk is not None and debug_cert_sha256 != PUBLIC_DEBUG_CERT_SHA256:
        raise Blocked("preview APK export requires the pinned public debug signer")
    shutil.copytree(project, reference, symlinks=True)
    candidate = work / "candidate"
    shutil.copytree(project, candidate, symlinks=True)
    inventory = _preview_models(candidate, base)

    # 1. Strict Android-only Tandoor import under the actual preview Gradle properties.
    #    Fail closed BEFORE spending time on Gradle if Tandoor cannot strictly model
    #    the preview release build (e.g., AGP Variant API src/preview/res overlay).
    preview_env = sanitized_env(work, base_env=base_env, preview_env=spec["org_gradle_project_env"])
    run_tandoor(project, preview_env, "import", "release", "--android-only", tandoor_bin=resolved_tandoor)

    gradle_model = project / ".tandoor/gradle.json"
    if (not gradle_model.is_file() or gradle_model.resolve() != gradle_model
            or gradle_model.stat().st_nlink != 1):
        raise Blocked("import: missing or redirected Gradle model")
    model = _preview_snapshot(project, inventory)
    verify_imported_preview_model(project, spec)

    run_tandoor(
        project,
        preview_env,
        "check",
        "release",
        "--android-only",
        "--offline",
        "--model",
        ".tandoor/gradle.json",
        tandoor_bin=resolved_tandoor,
    )
    if _preview_snapshot(project, inventory) != model:
        raise Blocked("check: preview model changed")

    # 2. Build Gradle reference preview release APK (credential-free).
    gradle_cmd = [
        "./gradlew",
        "--no-daemon",
        "--no-scan",
        "--no-build-cache",
        "--no-configuration-cache",
        "-Dorg.gradle.isolated-projects=false",
        "-Dorg.gradle.unsafe.isolated-projects=false",
        *spec["gradle_property_args"],
        ":androidApp:assembleRelease",
    ]
    run(reference, base, gradle_cmd, "Gradle preview release assembly")
    outputs = reference / "androidApp/build/outputs"
    apks = sorted((outputs / "apk/release").glob("*.apk"))
    if len(apks) != 1:
        raise Blocked(f"expected one Gradle preview release APK (found {len(apks)})")

    # 3. Build locked Tandoor candidate preview release APK (no --bundle, no release secrets).
    if _preview_snapshot(project, inventory) != model:
        raise Blocked("build: preview model changed")
    candidate_env = _standalone_preview(work, candidate, base, model)
    _check_standalone(work, candidate, candidate_env, model)
    report = run_tandoor(
        candidate,
        candidate_env,
        "build",
        "release",
        ":androidApp",
        "--once",
        "--locked",
        tandoor_bin=resolved_tandoor,
    )
    _check_standalone(work, candidate, candidate_env, model)
    apk_rel = report.get("apk")
    if report.get("signed") is not True or not isinstance(apk_rel, str):
        raise Blocked("invalid Tandoor preview APK output")
    try:
        candidate_apk = (candidate / apk_rel).resolve(strict=True)
    except OSError:
        raise Blocked("invalid Tandoor preview APK output") from None
    if not candidate_apk.is_file() or not candidate_apk.is_relative_to(candidate.resolve()):
        raise Blocked("invalid Tandoor preview APK output")

    if export_apk is not None:
        expected = candidate.resolve() / ".tandoor/release/androidApp/androidApp-release.apk"
        if candidate.resolve() / apk_rel != expected or candidate_apk != expected:
            raise Blocked("invalid Tandoor preview APK export path")
        snapshot = _apk_snapshot(candidate_apk)

    # 4. Strict fail-closed static APK parity comparison.
    result = compare_preview_apks(
        apks[0],
        candidate_apk,
        reference_r8=outputs / "mapping/release",
        candidate_r8=candidate_apk.parent,
        expected_package=spec["package"],
        expected_version_code=spec["version_code"],
        expected_version_name=spec["version_name"],
        expected_label=spec["label"],
        expected_preview_colors=spec["preview_colors"],
        expected_cert_sha256=debug_cert_sha256,
        expected_abis=expected_abi_set,
        build_tools_version=build_tools_version,
        env=base,
    )

    if export_apk is not None:
        if (not isinstance(result, dict) or result.get("ok") is not True
                or not isinstance(result.get("checks"), dict)
                or result["checks"].get("debug_signing_verified_and_matched") is not True):
            raise Blocked("unverified preview APK export")
        if _apk_snapshot(candidate_apk) != snapshot:
            raise Blocked("preview APK changed during comparison")

    if first_frame or offline_notifications:
        check_first_frame(apks[0], "Gradle", base)
        check_first_frame(candidate_apk, "Tandoor", base)
        result["scope"] = "preview-apk-parity-and-first-frame"
        result["checks"]["apksim_first_frame"] = True
    if offline_notifications:
        check_container(apks[0], "Gradle", base, notifications=True)
        check_container(candidate_apk, "Tandoor", base, notifications=True)
        result["scope"] = "preview-apk-parity-first-frame-and-offline-notifications"
        result["checks"]["apksim_offline_notifications"] = True
    if export_apk is not None:
        _check_standalone(work, candidate, candidate_env, model)
        _validate_export(export_apk, work)
        result["checks"]["exported_sha256"] = snapshot[0]
        _export_candidate(candidate_apk, export_apk, snapshot)
    return result


def _format_human_summary(result):
    checks = result["checks"]
    lines = [
        "Credential-free preview release APK parity passed (Gradle vs Tandoor)",
        (
            f"Verified: versionCode={checks['version_code']} versionName={checks['version_name']} "
            f"signing=public-debug-matched overlay=ok abis={','.join(checks['abis']) or 'none'} "
            f"native_libs={checks['native_libraries']} payload={checks['payload_entries']} "
            f"services={checks['services']} dex_ver={checks['dex_version']} "
            f"dex_files=(gradle={checks['gradle_dex_files']},tandoor={checks['tandoor_dex_files']}) "
            f"r8_rules={checks['r8_rules']} r8_classes={checks['r8_mapped_classes']} "
            f"r8_kept={checks['r8_kept_classes']} r8_compose={checks['r8_compose_entries']} "
            f"r8_seeds={checks['r8_seeds']}"
        ),
    ]
    if checks.get("apksim_first_frame"):
        lines.append("Gradle and Tandoor preview APKs each rendered a first frame on headless apksim.")
    if checks.get("apksim_offline_notifications"):
        lines.append("Both preview APKs posted and replaced synthetic notifications and ignored a stale update offline.")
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
        help="Clone committed HEAD, import/build preview release APKs with Gradle and Tandoor, and verify parity.",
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
        help="After both first frames, test data-only pushes on both APKs in offline apksim containers.",
    )
    gate_parser.add_argument(
        "--first-frame", action="store_true",
        help="After static parity, require both preview APKs to render on headless apksim in Docker.",
    )
    gate_parser.add_argument(
        "--version-code",
        type=int,
        default=1,
        help="Preview -PversionCode integer (default: 1, matching androidApp/build.gradle.kts).",
    )
    gate_parser.add_argument(
        "--release-pr",
        type=int,
        default=None,
        help="Optional PR number for -PreleasePr=<N> (as set by preview-apk.yml).",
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
        "--expected-abis",
        default=None,
        help="Optional comma-separated exact list of expected ABIs.",
    )
    gate_parser.add_argument(
        "--export-apk", type=Path, metavar="NEW_FILE",
        help="Write the verified Tandoor preview APK to a new absolute .apk path after offline notification checks.",
    )
    gate_parser.add_argument("--json", action="store_true", help="Emit structured JSON report.")

    cmp_parser = subparsers.add_parser(
        "compare",
        help="Verify parity between a pre-built Gradle preview release APK and a Tandoor candidate APK.",
    )
    cmp_parser.add_argument("--reference", type=Path, required=True, help="Gradle reference preview release .apk")
    cmp_parser.add_argument("--candidate", type=Path, required=True, help="Tandoor candidate preview release .apk")
    cmp_parser.add_argument(
        "--reference-r8",
        type=Path,
        required=True,
        help="Gradle R8 mapping directory (mapping.txt, configuration.txt, optional seeds.txt).",
    )
    cmp_parser.add_argument(
        "--candidate-r8",
        type=Path,
        required=True,
        help="Tandoor release output directory (mapping.txt, r8/configuration.txt, optional r8/seeds.txt).",
    )
    cmp_parser.add_argument(
        "--expected-package",
        default=DEFAULT_PREVIEW_PACKAGE,
        help=f"Expected preview applicationId (default: {DEFAULT_PREVIEW_PACKAGE}).",
    )
    cmp_parser.add_argument("--expected-version-code", type=int, default=None, help="Optional expected versionCode.")
    cmp_parser.add_argument("--expected-version-name", default=None, help="Optional expected versionName (-preview).")
    cmp_parser.add_argument(
        "--expected-label",
        default=DEFAULT_PREVIEW_LABEL,
        help=f"Expected preview application label (default: {DEFAULT_PREVIEW_LABEL!r}).",
    )
    cmp_parser.add_argument(
        "--expected-preview-colors",
        default=",".join(DEFAULT_PREVIEW_COLORS),
        help="Comma-separated expected preview launcher icon hex colors (default: 7b4fd6,2a1458).",
    )
    cert_group = cmp_parser.add_mutually_exclusive_group()
    cert_group.add_argument(
        "--expected-cert-sha256",
        default=None,
        help="Optional expected public debug signing certificate SHA-256 fingerprint.",
    )
    cert_group.add_argument(
        "--debug-keystore",
        type=Path,
        default=None,
        help="Optional path to committed public androidApp/debug-signing.ks to pin the signer certificate.",
    )
    cmp_parser.add_argument("--expected-abis", default=None, help="Optional comma-separated exact list of expected ABIs.")
    cmp_parser.add_argument("--build-tools", default=None, help="Optional Android SDK build-tools version.")
    cmp_parser.add_argument("--json", action="store_true", help="Emit structured JSON report.")

    args = parser.parse_args(argv)
    scope = "preview-apk-parity-and-first-frame" if getattr(args, "first_frame", False) else "static-preview-apk-parity"
    if getattr(args, "offline_notifications", False):
        scope = "preview-apk-parity-first-frame-and-offline-notifications"
    try:
        if args.command == "compare":
            expected_fp = args.expected_cert_sha256
            if args.debug_keystore is not None:
                expected_fp = export_debug_keystore_sha256(args.debug_keystore.resolve(), dict(os.environ))
            result = compare_preview_apks(
                args.reference.resolve(),
                args.candidate.resolve(),
                reference_r8=args.reference_r8.resolve(),
                candidate_r8=args.candidate_r8.resolve(),
                expected_package=args.expected_package,
                expected_version_code=args.expected_version_code,
                expected_version_name=args.expected_version_name,
                expected_label=args.expected_label,
                expected_preview_colors=args.expected_preview_colors,
                expected_cert_sha256=expected_fp,
                expected_abis=args.expected_abis,
                build_tools_version=args.build_tools,
            )
        else:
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
                    expected_abis=args.expected_abis,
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
                "error": f"Preview release parity failed ({type(exc).__name__})",
                "unverified_limits": list(UNVERIFIED_RUNTIME_LIMITS),
            }))
            sys.exit(1)
        sys.exit(f"Preview release parity failed ({type(exc).__name__})")

    if args.json:
        print(json.dumps(result))
    else:
        print(_format_human_summary(result))


if __name__ == "__main__":
    main()
