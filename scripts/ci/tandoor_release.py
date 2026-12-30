"""Build the release bundle from the tracked Tandoor model and check what is in it.

The build job receives only the Firebase client. A clean runner signs and qualifies exactly
the bytes handed off by that job. Pull requests exercise both jobs with synthetic inputs.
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
        # sanitized_env drops tuning variables. Keep the action cache off even
        # if the pinned driver changes its defaults.
        env.update(TANDOOR_THREADS="4", TANDOOR_HEAP="6g", TANDOOR_CACHE="off")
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
        with ZipFile(bundle) as archive:
            # R8 writes the mapping's ID into each DEX file, so a stale mapping.txt can't pass.
            mapping = re.search(rb"^# pg_map_id: ([0-9a-f]{64})$", contents["proguard_map_bytes"], re.M)[1]
            dex = [archive.read(name) for name in archive.namelist() if name.endswith(".dex")]
            require(dex and all(b"r8-map-id-" + mapping in data for data in dex))
            code = "bundle.profile"
            require(contents["has_profile"] and profile_size(archive.read(driver.PROFILE_ENTRY)))
            code = "bundle.resources"
            # Everything R8 was given, before it dropped what the app doesn't use.
            before = set(json.loads((bundle.parent / "linked.json").read_bytes()))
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


def setup(work, workspace):
    """Both jobs check their own fresh source checkouts. Only the builder gets a CLI."""
    app = workspace / "app"
    engine = workspace / "tandoor/engine"
    sys.path.insert(0, str(engine / "tests"))
    import homesafe_release as driver

    env = driver.sanitized_env(work)
    for var in ("HOME", "TMPDIR"):
        path = work / var.lower()
        path.mkdir()
        env[var] = str(path)
    require(driver.run(app, env, ["git", "rev-parse", "HEAD"], "checkout").decode().strip()
            == os.environ["GITHUB_SHA"])
    require(driver.run(engine, env, ["git", "rev-parse", "HEAD"], "engine").decode().strip()
            == (app / "tandoor.version").read_text().strip())
    return driver, env


def synthetic_services():
    # Debug first, so that choosing the first client can't pass.
    services = {"project_info": {"project_number": "123456789", "project_id": "synthetic"}, "client": [
        {"client_info": {"mobilesdk_app_id": f"1:123456789:android:{name}",
                         "android_client_info": {"package_name": package}},
         "api_key": [{"current_key": f"synthetic-{name}"}]}
        for name, package in (("debug", PACKAGE + ".debug"), ("release", PACKAGE))]}
    return json.dumps(services).encode()


def throwaway(driver, work, env):
    password = os.urandom(16).hex()
    store = work / "throwaway.p12"
    keytool = [str(Path(env["JAVA_HOME"]) / "bin/keytool"), "-keystore", str(store),
               "-storepass:env", "THROWAWAY", "-alias", "temp"]
    driver.run(work, dict(env, THROWAWAY=password), [
        *keytool, "-genkeypair", "-storetype", "PKCS12", "-keyalg", "RSA", "-keysize", "2048",
        "-dname", "CN=HomeSafe release check", "-validity", "10000"], "throwaway")
    return store, password


def digest(path):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size)
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def handoff_digests(folder):
    required = {"unsigned.aab", "mapping.txt", "configuration.txt", "linked.json"}
    names = {path.name for path in folder.iterdir()}
    require(required <= names <= required | {"seeds.txt"})
    reports = {name: digest(folder / name) for name in sorted(names - {"unsigned.aab"})}
    return digest(folder / "unsigned.aab"), hashlib.sha256(json.dumps(reports).encode()).hexdigest()


def payload(bundle, *, unsigned):
    """Compare every non-signature entry across the jarsigner round trip."""
    with ZipFile(bundle) as archive:
        names = archive.namelist()
        require(names and len(names) == len(set(names)))
        files = {}
        for name in names:
            if name.upper().startswith("META-INF/"):
                require(not unsigned)
                continue
            with archive.open(name) as stream:
                files[name] = hashlib.file_digest(stream, "sha256").digest()
        require(files)
        return files


def stage_unsigned(driver, env, candidate, folder):
    """Strip the temporary JAR signature. Never transfer the project, linked resources or logs."""
    folder.mkdir(mode=0o700)
    unsigned = folder / "unsigned.aab"
    shutil.copyfile(candidate, unsigned)
    driver.run(folder, env, ["zip", "-qd", str(unsigned), "META-INF/MANIFEST.MF",
                             "META-INF/TEMP.SF", "META-INF/TEMP.RSA"], "remove temporary signature")
    with ZipFile(unsigned) as archive:
        require(not any(name.upper().startswith("META-INF/") for name in archive.namelist()))

    # Only the names enter the resource shrinking check. R8 reports are the
    # public app and dependency keep rules and symbols, without path comments.
    with ZipFile(candidate.parent / "linked.ap_") as linked:
        names = sorted(name for name in linked.namelist() if name.startswith("res/"))
    (folder / "linked.json").write_text(json.dumps(names))
    mapping, config, seeds = driver._locate_r8_reports(candidate.parent, "candidate")
    shutil.copyfile(mapping, folder / "mapping.txt")
    rules = [line.split("#", 1)[0].strip() for line in config.read_text().splitlines()]
    (folder / "configuration.txt").write_text("\n".join(filter(None, rules)))
    if seeds:
        shutil.copyfile(seeds, folder / "seeds.txt")
    bundle, reports = handoff_digests(folder)
    with open(os.environ["GITHUB_OUTPUT"], "a") as output:
        print(f"bundle={bundle}\nreports={reports}", file=output)


def build(work, workspace, rehearsal):
    require(not ({"ANDROID_KEYSTORE_BASE64", "PLAY_SERVICE_ACCOUNT_JSON", "UPLOAD_CERT_SHA256",
                  *RELEASE_SIGNING.values()} & os.environ.keys()))
    if not rehearsal:
        protected_main("push", "workflow_dispatch")
    driver, env = setup(work, workspace)
    binary = workspace / "tandoor/engine/target/release"
    env["PATH"] = str(binary) + os.pathsep + env["PATH"]
    env["TANDOOR_CMDLINE_TOOLS"] = "24.0"
    require(shutil.which("tandoor", path=env["PATH"]) == str(binary / "tandoor"))
    app = workspace / "app"
    version = representative_version(app) if rehearsal else publish_version(app)
    services = synthetic_services() if rehearsal else decode("GOOGLE_SERVICES_JSON")
    firebase_values(services)

    print("Checking the tracked release model", flush=True)
    project = work / "project"
    checkout_model(driver, app, project, env, os.environ["GITHUB_SHA"])
    check_release_model(driver, project, env)
    (project / "androidApp/google-services.json").write_bytes(services)

    # The locked model requires a key. Give only a fresh disposable one to the compiler.
    store, password = throwaway(driver, work, env)
    signing = dict(env, ANDROID_KEYSTORE_FILE=str(store), ANDROID_KEY_ALIAS="temp",
                   ANDROID_KEYSTORE_PASSWORD=password, ANDROID_KEY_PASSWORD=password)
    print("Building the locked bundle from the tracked model", flush=True)
    candidate = build_candidate(driver, work, project, dict(signing, **version.env), store)
    print("Preparing the unsigned bundle", flush=True)
    stage_unsigned(driver, env, candidate, workspace / "handoff")


def sign(driver, work, env, unsigned, candidate, rehearsal):
    print("Checking upload certificate and signing", flush=True)
    if rehearsal:
        store, password = throwaway(driver, work, env)
        alias, key_password = "temp", password
    else:
        alias = os.environ.pop("ANDROID_KEY_ALIAS")
        password = os.environ.pop("ANDROID_KEYSTORE_PASSWORD")
        key_password = os.environ.pop("ANDROID_KEY_PASSWORD")
        store = work / "upload.jks"
        store.write_bytes(decode("ANDROID_KEYSTORE_BASE64"))
    try:
        require(all(value.strip() and "\r" not in value and "\n" not in value
                    for value in (alias, password, key_password)))
        java = Path(env["JAVA_HOME"]) / "bin"
        args = ["-keystore", str(store), "-storepass:env", "STORE_PASS"]
        cert = driver.run(work, dict(env, STORE_PASS=password), [
            str(java / "keytool"), "-exportcert", "-alias", alias, *args], "certificate")
        fingerprint = hashlib.sha256(cert).hexdigest()
        pin = fingerprint if rehearsal else driver.normalize_fingerprint(os.environ.pop("UPLOAD_CERT_SHA256"))
        require(cert and hmac.compare_digest(fingerprint, pin))
        driver.run(work, dict(env, STORE_PASS=password, KEY_PASS=key_password), [
            str(java / "jarsigner"), *args, "-keypass:env", "KEY_PASS", "-sigfile", "HOMESAFE",
            "-signedjar", str(candidate), str(unsigned), alias], "sign")
        return pin
    finally:
        store.unlink()


def sign_verified(work, workspace, rehearsal):
    print("Verifying the build job's SHA-256 digests", flush=True)
    folder = workspace / "handoff"
    require(handoff_digests(folder) == (os.environ["BUNDLE_SHA256"], os.environ["REPORTS_SHA256"]))
    unsigned = folder / "unsigned.aab"
    before = payload(unsigned, unsigned=True)
    driver, env = setup(work, workspace)
    app = workspace / "app"
    version = representative_version(app) if rehearsal else publish_version(app)
    services = synthetic_services() if rehearsal else decode("GOOGLE_SERVICES_JSON")
    firebase_values(services)
    candidate = folder / "signed.aab"
    pin = sign(driver, work, env, unsigned, candidate, rehearsal)
    print("Checking the signer, identity, contents and device splits", flush=True)
    require(payload(candidate, unsigned=False) == before)
    verify_bundle(driver, candidate, expected_cert_sha256=pin, expected_package=PACKAGE,
                  expected_version_code=version.code, expected_version_name=version.name, env=env)
    check_contents(driver, candidate, services)
    return candidate


def publish(work, workspace, output):
    protected_main("push", "workflow_dispatch")
    require(not os.path.lexists(output))
    stage_release(sign_verified(work, workspace, False), output)


if __name__ == "__main__":
    os.umask(0o077)
    if not (len(sys.argv) == 4 and sys.argv[1] == "--publish" or
            len(sys.argv) == 3 and sys.argv[1] in ("--check", "--build", "--check-build")):
        sys.exit("Usage: tandoor_release.py --publish WORKSPACE NEW_FOLDER | --check|--build|--check-build WORKSPACE")
    try:
        with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"]) as scratch:
            work, workspace = Path(scratch).resolve(), Path(sys.argv[2]).resolve(strict=True)
            if sys.argv[1] == "--publish":
                publish(work, workspace, Path(sys.argv[3]).absolute())
                print("The signed bundle passed every check and is staged for Play.")
            elif sys.argv[1] == "--check":
                sign_verified(work, workspace, True)
                print("The signed bundle passed every check with a throwaway key.")
            else:
                build(work, workspace, sys.argv[1] == "--check-build")
    except Exception:
        # Never echo child output, exception text, paths or private identities.
        sys.exit("::error::The release was blocked at the last reported stage. Nothing was uploaded.")
