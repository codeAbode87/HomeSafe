"""Build the release bundle from the tracked Tandoor model and require it to match Gradle's.

Gradle only builds the reference, in its own checkout. The protected manual comparison stops there. CI's publish job runs the same
comparison and stages the Tandoor bundle for Play only after it passes.
"""
import base64
from datetime import datetime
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
        # Gradle joins the base and the PR number itself. The Tandoor model takes
        # the whole name as appVersionBase, so never give Gradle this environment.
        self.env = {"ORG_GRADLE_PROJECT_versionCode": str(code), "ORG_GRADLE_PROJECT_appVersionBase": self.name}
        self.flags = [f"-PversionCode={code}"] + ([] if pr is None else [f"-PreleasePr={pr}"])


def representative_version(project):
    # Exercise both production properties, even on run 1. This workflow's
    # sequence is independent of Play publishing and actual merged PR numbers.
    run = os.environ.get("GITHUB_RUN_NUMBER", "")
    require(re.fullmatch(r"[1-9][0-9]{0,9}", run))
    return ReleaseVersion(project, int(run) + 1, int(run))


def ci_version_inputs(sha, runs, pull_pages, offset):
    """Match ci.yml's version calculation, regardless of the CI run's conclusion."""
    require(type(sha) is str and re.fullmatch(r"[0-9a-f]{40}", sha))
    # The workflow endpoint is filtered by SHA and branch. Reject truncated
    # responses so a second eligible run cannot be hidden on another page.
    require(type(runs) is dict and type(runs.get("workflow_runs")) is list)
    records = runs["workflow_runs"]
    require(type(runs.get("total_count")) is int and runs["total_count"] == len(records))
    numbers = []
    for run in records:
        require(type(run) is dict and run.get("path") == ".github/workflows/ci.yml")
        require(run.get("head_sha") == sha and run.get("head_branch") == "main")
        require(type(run.get("event")) is str and run["event"])
        if run["event"] in ("push", "workflow_dispatch"):
            require(type(run.get("run_number")) is int and run["run_number"] > 0)
            numbers.append(run["run_number"])
    require(len(numbers) == 1)
    require(type(offset) is str and re.fullmatch(r"(?:0|[1-9][0-9]{0,9})?", offset))
    code = numbers[0] + int(offset or "0")
    require(code <= MAX_VERSION_CODE)

    # An empty successful response means plain appVersionBase. Malformed
    # responses must never silently remove the PR suffix.
    require(type(pull_pages) is list and pull_pages)
    merged = []
    for page in pull_pages:
        require(type(page) is list)
        for pull in page:
            require(type(pull) is dict and "merged_at" in pull and type(pull.get("base")) is dict)
            base = pull["base"].get("ref")
            require(type(base) is str and base)
            if pull["merged_at"] is None or base != "main":
                continue
            require(type(pull["merged_at"]) is str)
            datetime.strptime(pull["merged_at"], "%Y-%m-%dT%H:%M:%SZ")
            require(pull.get("merge_commit_sha") == sha)
            require(type(pull.get("number")) is int and pull["number"] > 0)
            merged.append(pull["number"])
    require(len(merged) <= 1)
    return {"sha": sha, "code": code, "pr": merged[0] if merged else None}


def ci_version(project, inputs):
    require(type(inputs) is dict and set(inputs) == {"sha", "code", "pr"})
    require(inputs["sha"] == os.environ["GITHUB_SHA"])
    return ReleaseVersion(project, inputs["code"], inputs["pr"])


def version_preflight():
    scratch = Path(os.environ["RUNNER_TEMP"])
    inputs = ci_version_inputs(os.environ["GITHUB_SHA"], json.loads((scratch / "runs.json").read_bytes()),
                               json.loads((scratch / "pulls.json").read_bytes()), os.environ["OFFSET"])
    ci_version(Path.cwd(), inputs)
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
        print("version=" + json.dumps(inputs, separators=(",", ":")), file=output)


def checkout_model(driver, app, project, env, sha):
    """Clone the commit with its tracked model, which driver.checkout removes for Gradle."""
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
        raise ValueError("comparison blocked") from None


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


def build_reference(driver, reference, signing, version):
    """Gradle's own build of the same commit. Returns its bundle and R8 reports."""
    driver.run(reference, signing, [
        "./gradlew", "--no-daemon", "--no-scan", "--no-build-cache", "--no-configuration-cache",
        "-Dorg.gradle.isolated-projects=false", "-Dorg.gradle.unsafe.isolated-projects=false",
        "-PrequireReleaseSigning=true", *version.flags, ":androidApp:bundleRelease",
    ], "reference")
    outputs = reference / "androidApp/build/outputs"
    bundle, = (outputs / "bundle/release").glob("*.aab")
    require(bundle.is_file() and bundle.resolve() == bundle)
    return bundle, outputs / "mapping/release"


# qualify() stops at the first mismatch and raises Blocked with a message,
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


def valid_split_report(report):
    # The pinned driver counts matched pairs. Each device needs a base and a config APK.
    return (type(report) is dict and set(report) == {"devices", "apks"}
            and type(report.get("devices")) is int and report["devices"] == 2
            and type(report.get("apks")) is int and report["apks"] >= 4)


def verify_candidate(driver, candidate, pin, package, version, env):
    """Check the finished bundle's signer and identity without relying on Gradle's."""
    code = "candidate.signer"
    try:
        driver.verify_aab_signing(candidate, env, pin, "candidate")
        code = "candidate.identity"
        identity = driver.inspect_aab(candidate, "candidate")["identity"]
        require(type(identity["version_code"]) is int)
        require((identity["package"], identity["version_code"], identity["version_name"])
                == (package, version.code, version.name))
    except Exception:
        print(code, flush=True)
        raise ValueError("comparison blocked") from None


def verify_bundles(driver, reference, candidate, **options):
    try:
        bundletool = Path(os.environ["RUNNER_TEMP"]) / "bundletool.jar"
        result = driver.qualify(reference, candidate, bundletool=bundletool, **options)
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
        raise ValueError("comparison blocked")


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
    """Return the Tandoor bundle once it matches a Gradle build with the same key and version."""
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
    package = "com.meticulouscreations.homesafe"
    require(any(client["client_info"].get("android_client_info", {}).get("package_name") == package
                for client in json.loads(services.read_bytes())["client"]))

    print("Checking the tracked release model", flush=True)
    project, reference = work / "project", work / "reference"
    checkout_model(driver, app, project, env, os.environ["GITHUB_SHA"])
    check_release_model(driver, project, env)
    shutil.copyfile(services, project / "androidApp/google-services.json")

    signing = dict(env, ANDROID_KEYSTORE_FILE=str(store), ANDROID_KEY_ALIAS=alias,
                   ANDROID_KEYSTORE_PASSWORD=password, ANDROID_KEY_PASSWORD=key_password)
    print("Building Gradle reference", flush=True)
    driver.checkout(app, reference, env, services)
    reference_aab, reference_r8 = build_reference(driver, reference, signing, version)

    print("Building locked Tandoor candidate from the tracked model", flush=True)
    candidate = build_candidate(driver, work, project, dict(signing, **version.env), store)
    verify_candidate(driver, candidate, pin, package, version, env)
    print("Verifying both signers, payloads, profiles, R8 reports and device splits", flush=True)
    verify_bundles(
        driver, reference_aab, candidate, expected_cert_sha256=pin, expected_package=package,
        expected_version_code=version.code, expected_version_name=version.name,
        reference_r8=reference_r8, candidate_r8=candidate.parent, env=env,
    )
    return candidate


def compare(work):
    protected_main("workflow_dispatch")
    build_verified(work, Path(os.environ["GITHUB_WORKSPACE"]),
                   lambda app: ci_version(app, json.loads(os.environ.pop("CI_RELEASE_VERSION"))))


def publish(work, workspace, output):
    protected_main("push", "workflow_dispatch")
    require(not os.path.lexists(output))
    stage_release(build_verified(work, workspace, publish_version), output)


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:] == ["--version-preflight"]:
        try:
            version_preflight()
        except Exception:
            sys.exit("Cannot establish a unique CI version for the current main commit.")
        sys.exit(0)
    if len(sys.argv) == 4 and sys.argv[1] == "--publish":
        try:
            with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"]) as scratch:
                publish(Path(scratch), Path(sys.argv[2]).resolve(strict=True), Path(sys.argv[3]).absolute())
        except Exception:
            # As below, never echo child output, exception text, paths or private identities.
            sys.exit("::error::The Tandoor release was blocked at the last reported stage. Nothing was uploaded.")
        print("The signed Tandoor bundle matched Gradle's and is staged for Play.")
        sys.exit(0)
    if sys.argv[1:]:
        sys.exit("Unknown arguments")
    try:
        with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"]) as scratch:
            compare(Path(scratch))
    except Exception:
        # Never echo child output, exception text, paths or private identities.
        sys.exit("Release comparison blocked at the last reported stage.")
    print("Signed bundles and local APK splits matched for two device specs. No distribution or device testing performed.")
