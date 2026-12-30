"""Build the release bundle from the tracked Tandoor model and check what is in it.

CI's publish job stages the bundle for Play only after every check has passed. Pull requests
that touch the release run the same build and checks with a throwaway key (--check).
"""
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from xml.etree import ElementTree as ET
from zipfile import ZipFile
import zlib

if __package__:
    from . import release_manifest
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import release_manifest

PACKAGE = "com.meticulouscreations.homesafe"
ABIS = ("arm64-v8a", "armeabi-v7a", "x86", "x86_64")


def require(condition):
    if not condition:
        raise ValueError("release blocked")


def decode(name):
    raw = base64.b64decode("".join(os.environ.pop(name).split()), validate=True)
    require(raw)
    return raw


# The pinned homesafe.py driver summarizes build errors as two label counters.
# Only emit our own labels in a fixed order, never exception text or counts.
ERRORS = (
    "cli", "android-scope", "hot-reload", "compose", "room", "metro", "multiplatform",
    "processor", "gradle-task", "sources", "signing", "signing-store", "signing-entry",
    "signing-certificate", "signing-operation", "plugin", "classpath", "lock",
    "strict-import", "gradle", "repository", "dependency", "variant", "other",
)
STEPS = (
    "ksp", "compose", "manifest", "resources", "kotlin", "java", "dex", "r8",
    "package", "sign", "other",
)


def report_build_failure(error):
    if len(error.args) != 1 or type(error.args[0]) is not str:
        return
    detail = error.args[0]
    if re.fullmatch(r"build: no valid JSON report \(exit=-?[0-9]+\)", detail):
        print("candidate.build.invalid-report", flush=True)
        return
    summary = re.fullmatch(
        r"build: gaps=[0-9]+ order=[0-9]+ errors=\{([^{}\r\n]*)\}(?: failed=\{([^{}\r\n]*)\})?",
        detail,
    )
    if not summary:
        return
    for kind, allowed, counter in (("error", ERRORS, summary[1]), ("step", STEPS, summary[2])):
        entries = (counter or "").split(", ")
        for label in allowed:
            if any(re.fullmatch(rf"'{label}': [0-9]+", entry) for entry in entries):
                print(f"candidate.build.{kind}.{label}", flush=True)


MAX_VERSION_CODE = 2_100_000_000  # Google Play versionCode limit


class ReleaseVersion:
    def __init__(self, project, code, pr=None):
        require(type(code) is int and 1 <= code <= MAX_VERSION_CODE)
        require(pr is None or (type(pr) is int and pr > 0))
        lines = (project / "gradle.properties").read_text(encoding="utf-8").splitlines()
        base, = (line.removeprefix("appVersionBase=") for line in lines if line.startswith("appVersionBase="))
        require(base and base == base.strip())
        self.code = code
        self.name = base if pr is None else f"{base}.{pr}"
        # The model has no property for the PR number, so it takes the whole name as appVersionBase.
        self.env = {"ORG_GRADLE_PROJECT_versionCode": str(code), "ORG_GRADLE_PROJECT_appVersionBase": self.name}


def representative_version(project):
    # Exercise both production properties, even on run 1. This workflow's
    # sequence is independent of Play publishing and actual merged PR numbers.
    run = os.environ.get("GITHUB_RUN_NUMBER", "")
    require(re.fullmatch(r"[1-9][0-9]{0,9}", run))
    return ReleaseVersion(project, int(run) + 1, int(run))


def checkout_model(driver, app, project, env, sha):
    """Clone the commit, without untracked or ignored files."""
    driver.run(app, env, ["git", "clone", "--quiet", "--local", "--shared", "--", str(app), str(project)], "clone")
    require(driver.run(project, env, ["git", "rev-parse", "HEAD"], "checkout").decode().strip() == sha)
    require(not driver.run(project, env, ["git", "status", "--porcelain", "--ignored"], "checkout").strip())


RELEASE_SIGNING = {
    'signing["release"].storeFile.env': "ANDROID_KEYSTORE_FILE",
    'signing["release"].storePassword.env': "ANDROID_KEYSTORE_PASSWORD",
    'signing["release"].keyAlias.env': "ANDROID_KEY_ALIAS",
    'signing["release"].keyPassword.env': "ANDROID_KEY_PASSWORD",
}


def check_release_model(driver, project, env):
    """Refuse a model that could sign with another key, go without Firebase or ignore the version."""
    code = "model.report"
    try:
        report = driver.tandoor(project, env, "show", "release", ":androidApp")
        require(report["path"] == ":androidApp" and report["kind"] == "androidApplication")
        values = {item["path"]: item["value"] for item in report["values"]}
        require(len(values) == len(report["values"]))
        code = "model.signing"
        require(values['buildTypes["release"].signing'] == ":release")
        require({k: v for k, v in values.items() if k.startswith('signing["release"]')} == RELEASE_SIGNING)
        code = "model.services"
        require("googleServices" in values)
        require(":release" not in [v for k, v in values.items() if k.startswith("googleServices.optionalIn")])
        code = "model.version"
        require(values["versionCode.property"] == "versionCode" and values["versionName.property"] == "appVersionBase")
    except Exception:
        print(code, flush=True)
        raise ValueError("release blocked") from None


def model_files(project):
    files = [project / "tandoor.lock", *project.rglob("tandoor.xdl")]
    require(project / "tandoor.xdl" in files and not any(path.is_symlink() for path in files))
    return {path: path.read_bytes() for path in files}


WRAPPERS = ("gradlew", "gradlew.bat", "gradle/wrapper/gradle-wrapper.jar")


def without_gradle(work, project, env):
    # Keep only the Tandoor dependency store warm. An accidental Gradle
    # subprocess must fail the build even if its caller ignores its exit.
    for name in WRAPPERS:
        wrapper = project / name
        require(wrapper.is_file() and wrapper.resolve(strict=True) == wrapper)
        wrapper.unlink()
    guard = work / "no-gradle"
    guard.mkdir(mode=0o700)
    env = dict(env, PATH=str(guard) + os.pathsep + env["PATH"])
    for key in ("HOME", "TMPDIR", "GRADLE_USER_HOME"):
        folder = work / ("candidate-" + key.lower())
        folder.mkdir(mode=0o700)
        env[key] = str(folder)
    env["JAVA_TOOL_OPTIONS"] = f"-Duser.home={env['HOME']} -Djava.io.tmpdir={env['TMPDIR']}"
    for name in ("gradle", "gradle.bat", "gradlew", "gradlew.bat"):
        path = guard / name
        path.write_text('#!/bin/sh\n: > "${0%/*}/invoked"\nexit 127\n')
        path.chmod(0o700)
        require(shutil.which(name, path=env["PATH"]) == str(path))
    return env


def build_candidate(driver, work, project, signing, store):
    code = "candidate.model"
    try:
        original = model_files(project)
        env = without_gradle(work, project, signing)
        code = "candidate.build"
        report = driver.tandoor(project, env, "build", "release", ":androidApp",
                                "--bundle", "--once", "--locked")
        code = "candidate.signed"
        require(report.get("signed") is True)
        code = "candidate.lock"
        require(model_files(project) == original)
        code = "candidate.gradle"
        require(not os.path.lexists(work / "no-gradle/invoked") and not any(Path(env["GRADLE_USER_HOME"]).iterdir()))
        require(not any(os.path.lexists(project / name) for name in (*WRAPPERS, ".gradle")))
        code = "candidate.output"
        candidate = (project / report["bundle"]).resolve(strict=True)
        require(candidate.is_file() and candidate.is_relative_to(project.resolve()))
        code = "candidate.cleanup"
        store.unlink()
        return candidate
    except Exception as error:
        print(code, flush=True)
        if code == "candidate.build" and isinstance(error, driver.Blocked):
            report_build_failure(error)
        raise


# qualify() compares two bundles. Given the same one twice, it still runs every check it has on
# a single bundle. It stops at the first failure and raises Blocked with a message,
# sometimes containing counts. Only the fixed labels below may be emitted.
# Specific checks precede shared terms like DEX and payload.
VERIFICATION = (
    ("bundletool", ("bundletool", "split", "apk description", "unexpected selected native abi")),
    ("signer", ("signer", "certificate", "fingerprint", "keytool", "jar signature", "signed jar",
                "signature block", "meta-inf/manifest.mf", "unsigned manifest", "strong digest")),
    ("identity", ("identity", "aab package", "versioncode", "versionname", "expected package")),
    ("manifest", ("manifest",)),
    ("profile", ("baseline profile", "baseline.prof")),
    ("r8", ("r8 ", "r8.json", "proguard.map", "configuration.txt", "seeds.txt")),
    ("services", ("service loader",)),
    ("dex", (" dex", "class definition")),
    ("resources", ("resource table", "resource package", "resources.pb")),
    ("bundle-config", ("bundleconfig.pb",)),
    ("modules", ("module inventory", "base module")),
    ("native", ("native ", "native.pb", " abi")),
    ("assets", ("assets.pb",)),
    ("dependencies", ("dependencies.pb",)),
    ("app-metadata", ("app-metadata.properties",)),
    ("payload", ("payload", "zip archive", "zip entries", "missing reference aab", "missing candidate aab")),
)


def verification_category(error):
    if len(error.args) == 1 and type(error.args[0]) is str:
        detail = error.args[0]
        if detail.isascii() and detail.isprintable():
            detail = detail.lower()
            for label, markers in VERIFICATION:
                if any(marker in detail for marker in markers):
                    return label
    return "other"


def valid_split_report(report):
    # The pinned driver counts matched pairs. Each device needs a base and a config APK.
    return (type(report) is dict and set(report) == {"devices", "apks"}
            and type(report.get("devices")) is int and report["devices"] == 2
            and type(report.get("apks")) is int and report["apks"] >= 4)


def verify_bundle(driver, bundle, **options):
    """Signer, identity, DEX, R8 mapping, Baseline Profile, ABIs and the APKs bundletool makes of it."""
    try:
        bundletool = Path(os.environ["RUNNER_TEMP"]) / "bundletool.jar"
        result = driver.qualify(bundle, bundle, reference_r8=bundle.parent, candidate_r8=bundle.parent,
                                expected_abis=ABIS, bundletool=bundletool, **options)
    except Exception as error:
        label = verification_category(error) if isinstance(error, driver.Blocked) else "other"
        print(f"verification.{label}", flush=True)
        raise
    if not (type(result) is dict and result.get("ok") is True
            and result.get("scope") == "static-aab-qualification"
            and type(result.get("checks")) is dict
            and result["checks"].get("debug_cert_rejected") is True
            and result["checks"].get("debuggable_false") is True
            and result["checks"].get("identity_matched") is True
            and result["checks"].get("baseline_profile_present") is True
            and result["checks"].get("signing_verified_and_pinned") is True
            and valid_split_report(result["checks"].get("bundletool"))):
        print("verification.invalid-report", flush=True)
        raise ValueError("release blocked")


R8_WORK = ("shrinking", "obfuscation", "optimization", "optimized_resource_shrinking",
           "dex_layout_optimization", "startup_dex")


def manifest_tree(driver, node):
    names = (key for key in driver._attr_map(node))
    element = ET.Element(node[2], {key[1]: driver._attr_str(driver._attr_map(node), *key) or "" for key in names})
    element.extend(manifest_tree(driver, child) for child in driver._child_elements(node))
    return element


def profile_size(profile):
    """Count the classes and hot methods of a binary profile that qualify() has already validated."""
    body, offset, size = zlib.decompress(profile[17:]), 0, 0
    for _ in range(profile[8]):
        key, classes, methods, _, _ = struct.unpack_from("<HHIII", body, offset)
        offset += 16 + key
        size += classes + methods
    return size


def firebase_values(services):
    """The strings an app must carry to register for push as the release client."""
    config = json.loads(services)
    client, = (item for item in config["client"]
               if item["client_info"].get("android_client_info", {}).get("package_name") == PACKAGE)
    return {"gcm_defaultSenderId": config["project_info"]["project_number"],
            "project_id": config["project_info"]["project_id"],
            "google_app_id": client["client_info"]["mobilesdk_app_id"],
            "google_api_key": client["api_key"][0]["current_key"]}


def leaves(value):
    if isinstance(value, tuple):
        return [leaf for item in value for leaf in leaves(item)]
    return [value] if isinstance(value, bytes) and value else []


def check_contents(driver, bundle, services):
    """What qualify() does not ask: that R8 and the profile did their work, and what this app declares."""
    code = "bundle.r8"
    try:
        contents = driver.inspect_aab(bundle, "candidate")
        require(all(contents["r8_meta"][name] is True for name in R8_WORK))
        with ZipFile(bundle) as archive, ZipFile(bundle.parent / "linked.ap_") as linked:
            # R8 writes the mapping's ID into each DEX file, so a stale mapping.txt can't pass.
            mapping = re.search(rb"^# pg_map_id: ([0-9a-f]{64})$", contents["proguard_map_bytes"], re.M)[1]
            dex = [archive.read(name) for name in archive.namelist() if name.endswith(".dex")]
            require(dex and all(b"r8-map-id-" + mapping in data for data in dex))
            code = "bundle.profile"
            require(contents["has_profile"] and profile_size(archive.read(driver.PROFILE_ENTRY)))
            code = "bundle.resources"
            # Everything R8 was given, before it dropped what the app doesn't use.
            before = {name for name in linked.namelist() if name.startswith("res/")}
            after = {name.removeprefix("base/") for name in archive.namelist() if name.startswith("base/res/")}
            require(after and after < before)
        code = "bundle.services"
        strings = contents["resource_tables"]["base"][PACKAGE][1]["string"][1]
        for name, value in firebase_values(services).items():
            values, = (entry[1] for key, entry in strings.items() if key[1] == name)
            text = value.encode()
            require(leaves(values) == [b"\n" + bytes([len(text)]) + text])
        code = "bundle.manifest"
        changes = release_manifest.differences(manifest_tree(driver, contents["identity"]["tree"]))
        if changes:
            print("androidApp/release-manifest.txt doesn't describe this bundle:", *changes, sep="\n", flush=True)
        require(not changes)
    except Exception:
        print(code, flush=True)
        raise ValueError("release blocked") from None


def protected_main(*events):
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    require(os.environ["GITHUB_EVENT_NAME"] in events)
    require(event["repository"]["id"] == 1353053709)
    require(os.environ["GITHUB_REF_PROTECTED"] == "true")
    require(os.environ["GITHUB_REF"] == "refs/heads/main")
    require(os.environ["GITHUB_REF"] == "refs/heads/" + event["repository"]["default_branch"])


def publish_version(project):
    """The version ci.yml worked out for Play, recomputed from its parts."""
    code, pr = os.environ["VERSION_CODE"], os.environ.get("RELEASE_PR", "")
    require(re.fullmatch(r"[1-9][0-9]{0,9}", code) and re.fullmatch(r"(?:[1-9][0-9]{0,9})?", pr))
    version = ReleaseVersion(project, int(code), int(pr) if pr else None)
    require(version.name == os.environ["VERSION_NAME"])
    return version


def stage_release(candidate, output):
    """Copy only the verified bundle and the mapping file bound to it."""
    mapping = candidate.parent / "mapping.txt"
    require(all(path.is_file() and not path.is_symlink() and path.stat().st_size for path in (candidate, mapping)))
    output.mkdir(parents=True, mode=0o700)
    for source, name in ((candidate, "androidApp-release.aab"), (mapping, "mapping.txt")):
        shutil.copyfile(source, output / name)


def build_verified(work, workspace, version_of):
    """Return the signed bundle once every check on it has passed."""
    app = workspace / "app"
    engine = workspace / "tandoor/engine"
    sys.path.insert(0, str(engine / "tests"))
    import homesafe_release as driver

    env = driver.sanitized_env(work)
    for var in ("HOME", "TMPDIR"):
        path = work / var.lower()
        path.mkdir()
        env[var] = str(path)
    env["PATH"] = str(engine / "target/release") + os.pathsep + env["PATH"]
    env["TANDOOR_CMDLINE_TOOLS"] = "24.0"
    require(shutil.which("tandoor", path=env["PATH"]) == str(engine / "target/release/tandoor"))
    require(driver.run(app, env, ["git", "rev-parse", "HEAD"], "checkout").decode().strip()
            == os.environ["GITHUB_SHA"])
    require(driver.run(engine, env, ["git", "rev-parse", "HEAD"], "engine").decode().strip()
            == (app / "tandoor.version").read_text().strip())

    version = version_of(app)
    print("Checking upload certificate", flush=True)
    pin = driver.normalize_fingerprint(os.environ.pop("UPLOAD_CERT_SHA256"))
    alias = os.environ.pop("ANDROID_KEY_ALIAS")
    password = os.environ.pop("ANDROID_KEYSTORE_PASSWORD")
    key_password = os.environ.pop("ANDROID_KEY_PASSWORD")
    require(all(value.strip() and "\r" not in value and "\n" not in value
                for value in (alias, password, key_password)))
    store = work / "upload.jks"
    store.write_bytes(decode("ANDROID_KEYSTORE_BASE64"))
    cert = driver.run(work, dict(env, STORE_PASS=password), [
        str(Path(env["JAVA_HOME"]) / "bin/keytool"), "-exportcert", "-alias", alias,
        "-keystore", str(store), "-storepass:env", "STORE_PASS",
    ], "certificate")
    require(cert and hmac.compare_digest(hashlib.sha256(cert).hexdigest(), pin))
    services = work / "google-services.json"
    services.write_bytes(decode("GOOGLE_SERVICES_JSON"))
    firebase_values(services.read_bytes())

    print("Checking the tracked release model", flush=True)
    project = work / "project"
    checkout_model(driver, app, project, env, os.environ["GITHUB_SHA"])
    check_release_model(driver, project, env)
    shutil.copyfile(services, project / "androidApp/google-services.json")

    signing = dict(env, ANDROID_KEYSTORE_FILE=str(store), ANDROID_KEY_ALIAS=alias,
                   ANDROID_KEYSTORE_PASSWORD=password, ANDROID_KEY_PASSWORD=key_password)
    print("Building the locked bundle from the tracked model", flush=True)
    candidate = build_candidate(driver, work, project, dict(signing, **version.env), store)
    print("Checking the signer, identity, contents and device splits", flush=True)
    verify_bundle(driver, candidate, expected_cert_sha256=pin, expected_package=PACKAGE,
                  expected_version_code=version.code, expected_version_name=version.name, env=env)
    check_contents(driver, candidate, services.read_bytes())
    return candidate


def check(work, workspace):
    """The publish job's build and checks with a throwaway key and a made-up Firebase config."""
    password = os.urandom(16).hex()
    store = work / "throwaway.p12"
    keytool = [str(Path(os.environ["JAVA_HOME"]) / "bin/keytool"), "-keystore", str(store),
               "-storepass:env", "THROWAWAY", "-alias", "throwaway"]
    env = dict(os.environ, THROWAWAY=password)
    subprocess.run([*keytool, "-genkeypair", "-storetype", "PKCS12", "-keyalg", "RSA", "-keysize", "2048",
                    "-dname", "CN=HomeSafe release check", "-validity", "10000"],
                   env=env, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    cert = subprocess.run([*keytool, "-exportcert"], env=env, check=True, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL).stdout
    # Debug first, so that choosing the first client can't pass.
    services = {"project_info": {"project_number": "123456789", "project_id": "synthetic"}, "client": [
        {"client_info": {"mobilesdk_app_id": f"1:123456789:android:{name}",
                         "android_client_info": {"package_name": package}},
         "api_key": [{"current_key": f"synthetic-{name}"}]}
        for name, package in (("debug", PACKAGE + ".debug"), ("release", PACKAGE))]}
    os.environ.update(
        UPLOAD_CERT_SHA256=hashlib.sha256(cert).hexdigest(), ANDROID_KEY_ALIAS="throwaway",
        ANDROID_KEYSTORE_PASSWORD=password, ANDROID_KEY_PASSWORD=password,
        ANDROID_KEYSTORE_BASE64=base64.b64encode(store.read_bytes()).decode(),
        GOOGLE_SERVICES_JSON=base64.b64encode(json.dumps(services).encode()).decode())
    build_verified(work, workspace, representative_version)


def publish(work, workspace, output):
    protected_main("push", "workflow_dispatch")
    require(not os.path.lexists(output))
    stage_release(build_verified(work, workspace, publish_version), output)


if __name__ == "__main__":
    os.umask(0o077)
    if not (len(sys.argv) == 4 and sys.argv[1] == "--publish" or len(sys.argv) == 3 and sys.argv[1] == "--check"):
        sys.exit("Usage: tandoor_release.py --publish WORKSPACE NEW_FOLDER | --check WORKSPACE")
    try:
        with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"]) as scratch:
            work, workspace = Path(scratch).resolve(), Path(sys.argv[2]).resolve(strict=True)
            if sys.argv[1] == "--publish":
                publish(work, workspace, Path(sys.argv[3]).absolute())
            else:
                check(work, workspace)
    except Exception:
        # Never echo child output, exception text, paths or private identities.
        sys.exit("::error::The release was blocked at the last reported stage. Nothing was uploaded.")
    print("The signed bundle passed every check" + (
        " and is staged for Play." if sys.argv[1] == "--publish" else ". It used a throwaway key and is discarded."))
