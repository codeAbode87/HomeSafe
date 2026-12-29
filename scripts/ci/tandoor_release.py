"""Protected manual CI only. Compare committed release bundles without publishing."""
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile


def require(condition):
    if not condition:
        raise ValueError("comparison blocked")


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


class ReleaseVersion:
    def __init__(self, project, code, pr=None):
        require(type(code) is int and 1 <= code <= 2147483647)
        require(pr is None or (type(pr) is int and pr > 0))
        lines = (project / "gradle.properties").read_text(encoding="utf-8").splitlines()
        base, = (line.removeprefix("appVersionBase=") for line in lines if line.startswith("appVersionBase="))
        require(base and base == base.strip())
        self.code = code
        self.name = base if pr is None else f"{base}.{pr}"
        props = {"versionCode": str(code)}
        if pr is not None:
            props["releasePr"] = str(pr)
        self.env = {f"ORG_GRADLE_PROJECT_{key}": value for key, value in props.items()}
        self.flags = [f"-P{key}={value}" for key, value in props.items()]


def representative_version(project):
    # Exercise both production properties, even on run 1. This workflow's
    # sequence is independent of Play publishing and actual merged PR numbers.
    run = os.environ.get("GITHUB_RUN_NUMBER", "")
    require(re.fullmatch(r"[1-9][0-9]{0,9}", run))
    return ReleaseVersion(project, int(run) + 1, int(run))


def check_release_signing(model_file, store, alias, version):
    # A release variant can still select debug signing. Check both the named
    # configuration used for XDL and the effective selection reported by AGP.
    code = "model.signing.variant"
    try:
        model = json.loads(model_file.read_bytes())
        app, = (module for module in model["modules"] if module["path"] == ":androidApp")
        require(app["variant"] == "release")
        code = "model.signing.config"
        android = app["android"]
        release, = (item for item in android["buildTypes"] if item["name"] == "release")
        require(release["signing"] == "release")
        code = "model.signing.store"
        signing = app["effective"]["signing"]
        require(android["keys"]["release"] == signing["file"] == str(store))
        code = "model.signing.alias"
        require(signing["alias"] == alias)
        code = "model.signing.version"
        for values in (android, app["effective"]):
            require(type(values["versionCode"]) is int and values["versionCode"] == version.code)
            require(values["versionName"] == version.name)
    except (OSError, ValueError, KeyError, TypeError):
        print(code, flush=True)
        raise ValueError("comparison blocked") from None


def import_release_model(driver, project, env, store, alias, version):
    # Import only needs the signing configuration and alias. Keep the actual
    # passwords out of Gradle model extraction and offline checks.
    model = dict(env, **version.env, ANDROID_KEYSTORE_FILE=str(store), ANDROID_KEY_ALIAS=alias,
                 ANDROID_KEYSTORE_PASSWORD="model-only", ANDROID_KEY_PASSWORD="model-only",
                 RELEASE_KEY_ALIAS=alias, RELEASE_STORE_FILE=str(store),
                 ORG_GRADLE_PROJECT_requireReleaseSigning="true")
    driver.tandoor(project, model, "import", "release", "--android-only")
    check_release_signing(project / ".tandoor/gradle.json", store, alias, version)
    print("Checking release lock and Android-only scope", flush=True)
    lock = project / "tandoor.lock"
    require((project / "tandoor.xdl").is_file())
    original = lock.read_bytes()
    require(b"[import scope]\nandroid\n" in original and not (project / ".tandoor/import-pending").exists())
    print("Verifying offline release model", flush=True)
    driver.tandoor(project, model, "check", "release", "--android-only", "--offline",
                "--model", ".tandoor/gradle.json")
    require(lock.read_bytes() == original)
    return lock, original


def build_candidate(driver, project, signing, lock, original, store):
    code = "candidate.build"
    try:
        report = driver.tandoor(project, signing, "build", "release", ":androidApp",
                                "--bundle", "--once", "--locked")
        code = "candidate.signed"
        require(report.get("signed") is True)
        code = "candidate.lock"
        require(lock.read_bytes() == original)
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


# qualify() stops at the first mismatch and raises Blocked with a message,
# sometimes containing counts. Only the fixed labels below may be emitted.
# Specific checks precede shared terms like DEX and payload.
VERIFICATION = (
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
    ("compression", ("zip compression",)),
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


def verify_bundles(driver, reference, candidate, **options):
    try:
        result = driver.qualify(reference, candidate, **options)
    except Exception as error:
        label = verification_category(error) if isinstance(error, driver.Blocked) else "other"
        print(f"verification.{label}", flush=True)
        raise
    if not (type(result) is dict and result.get("ok") is True
            and type(result.get("checks")) is dict
            and result["checks"].get("identity_matched") is True
            and result["checks"].get("baseline_profile_present") is True
            and result["checks"].get("signing_verified_and_pinned") is True):
        print("verification.invalid-report", flush=True)
        raise ValueError("comparison blocked")


def compare(work):
    workspace = Path(os.environ["GITHUB_WORKSPACE"])
    app = workspace / "app"
    engine = workspace / "tandoor/engine"
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    require(os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch")
    require(event["repository"]["id"] == 1353053709)
    require(os.environ["GITHUB_REF_PROTECTED"] == "true")
    require(os.environ["GITHUB_REF"] == "refs/heads/main")
    require(os.environ["GITHUB_REF"] == "refs/heads/" + event["repository"]["default_branch"])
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
    package = "com.meticulouscreations.homesafe"
    require(any(client["client_info"].get("android_client_info", {}).get("package_name") == package
                for client in json.loads(services.read_bytes())["client"]))

    print("Checking strict Android release import", flush=True)
    project, reference = work / "project", work / "reference"
    driver.checkout(app, project, env, services)
    shutil.copytree(project, reference, symlinks=True)
    version = representative_version(project)
    lock, original = import_release_model(driver, project, env, store, alias, version)

    print("Building Gradle reference", flush=True)
    gradle = dict(env, ANDROID_KEYSTORE_FILE=str(store), ANDROID_KEY_ALIAS=alias,
                  ANDROID_KEYSTORE_PASSWORD=password, ANDROID_KEY_PASSWORD=key_password)
    driver.run(reference, gradle, [
        "./gradlew", "--no-daemon", "--no-scan", "--no-build-cache", "--no-configuration-cache",
        "-Dorg.gradle.isolated-projects=false", "-Dorg.gradle.unsafe.isolated-projects=false",
        "-PrequireReleaseSigning=true", *version.flags, ":androidApp:bundleRelease",
    ], "reference")
    outputs = reference / "androidApp/build/outputs"
    reference_aab, = (outputs / "bundle/release").glob("*.aab")

    print("Building locked Tandoor candidate", flush=True)
    signing = dict(env, **version.env, RELEASE_STORE_FILE=str(store), RELEASE_KEY_ALIAS=alias,
                   RELEASE_STORE_PASSWORD=password, RELEASE_KEY_PASSWORD=key_password)
    candidate = build_candidate(driver, project, signing, lock, original, store)
    print("Verifying both signers, payloads, profiles and R8 reports", flush=True)
    verify_bundles(
        driver, reference_aab, candidate, expected_cert_sha256=pin, expected_package=package,
        expected_version_code=version.code, expected_version_name=version.name,
        reference_r8=outputs / "mapping/release", candidate_r8=candidate.parent, env=env,
    )


if __name__ == "__main__":
    os.umask(0o077)
    try:
        with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"]) as scratch:
            compare(Path(scratch))
    except Exception:
        # Never echo child output, exception text, paths or private identities.
        sys.exit("Release comparison blocked at the last reported stage.")
    print("Static signed bundle comparison passed. No distribution or device testing performed.")
