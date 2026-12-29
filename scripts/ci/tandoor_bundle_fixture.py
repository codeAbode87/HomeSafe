"""Build disposable release bundles using only HomeSafe's public debug fixture."""
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.ci import tandoor_bundle_model, tandoor_bundle_services
from scripts.ci import tandoor_preview as preview, tandoor_release as release


WRAPPERS = ("gradlew", "gradlew.bat", "gradle/wrapper/gradle-wrapper.jar")


def clean_checkout(driver, app, target, env, sha):
    driver.checkout(app, target, env, None)
    release.require(target.resolve(strict=True) == target)
    release.require(driver.run(target, env, ["git", "rev-parse", "HEAD"], "checkout").decode().strip() == sha)
    for rel in (*preview.FORBIDDEN_CHECKOUT_ENTRIES, "androidApp/build", "build", ".gradle"):
        release.require(not os.path.lexists(target / rel))
    for entry in target.rglob("*"):
        release.require(not entry.is_symlink())
        release.require(entry.name.lower() not in {
            "google-services.json", "local.credentials.properties", "local.properties", "keystore.properties",
        })
        if entry.suffix.lower() in {".ks", ".keystore", ".jks", ".p12", ".pfx"}:
            release.require(entry == target / preview.DEBUG_KEYSTORE_REL)


def standalone(work, target, env):
    # Keep only the Tandoor dependency store warm. An accidental Gradle
    # subprocess must fail the comparison even if its caller ignores its exit.
    for name in WRAPPERS:
        wrapper = target / name
        release.require(wrapper.is_file() and wrapper.resolve(strict=True) == wrapper)
        wrapper.unlink()
    release.require((target / "gradle/wrapper/gradle-wrapper.properties").is_file())
    guard = work / "no-gradle"
    guard.mkdir(mode=0o700)
    signing = dict(env, PATH=str(guard) + os.pathsep + env["PATH"])
    for key in ("HOME", "TMPDIR", "GRADLE_USER_HOME"):
        folder = work / ("candidate-" + key.lower())
        folder.mkdir(mode=0o700)
        signing[key] = str(folder)
    signing["JAVA_TOOL_OPTIONS"] = f"-Duser.home={signing['HOME']} -Djava.io.tmpdir={signing['TMPDIR']}"
    for name in ("gradle", "gradle.bat", "gradlew", "gradlew.bat"):
        path = guard / name
        path.write_text('#!/bin/sh\n: > "${0%/*}/invoked"\nexit 127\n')
        path.chmod(0o700)
        release.require(shutil.which(name, path=signing["PATH"]) == str(path))
    return signing, guard / "invoked"


def report_model_failure(error):
    """Emit only fixed labels from the pinned driver's import/check summaries."""
    detail = error.args[0] if len(error.args) == 1 and type(error.args[0]) is str else ""
    for stage in ("import", "check"):
        prefix = f"fixture.{stage}"
        if not detail.startswith(stage + ": "):
            continue
        body = detail[len(stage) + 2:]
        if re.fullmatch(r"no valid JSON report \(exit=-?[0-9]+\)", body):
            print(f"{prefix}.invalid-report", flush=True)
            return
        if body == "executable not found":
            print(f"{prefix}.missing-executable", flush=True)
            return
        if body == "incomplete comparison":
            print(f"{prefix}.incomplete-comparison", flush=True)
            return
        summary = re.fullmatch(
            r"gaps=([0-9]+) order=([0-9]+) errors=\{([^{}\r\n]*)\}(?: failed=\{([^{}\r\n]*)\})?", body)
        print(f"{prefix}.blocked", flush=True)
        if summary:
            for kind, count in (("gaps", summary[1]), ("order", summary[2])):
                if count.strip("0"):
                    print(f"{prefix}.{kind}", flush=True)
            for kind, allowed, counter in (("error", release.ERRORS, summary[3]), ("step", release.STEPS, summary[4])):
                entries = (counter or "").split(", ")
                for label in allowed:
                    if any(re.fullmatch(rf"'{label}': [1-9][0-9]*", entry) for entry in entries):
                        print(f"{prefix}.{kind}.{label}", flush=True)
        return
    print("fixture.model.blocked", flush=True)


def compare(work, app, engine, driver, verify):
    env = driver.sanitized_env(work, base_env={
        key: os.environ[key] for key in ("PATH", "JAVA_HOME", "ANDROID_HOME", "TANDOOR_CMDLINE_TOOLS")
    })
    for key in ("HOME", "TMPDIR"):
        path = work / key.lower()
        path.mkdir(mode=0o700)
        env[key] = str(path)
    env["JAVA_TOOL_OPTIONS"] = f"-Duser.home={env['HOME']} -Djava.io.tmpdir={env['TMPDIR']}"
    tools = engine / "target/release"
    env["PATH"] = str(tools) + os.pathsep + env["PATH"]
    release.require(shutil.which("tandoor", path=env["PATH"]) == str(tools / "tandoor"))

    print("Checking isolated release fixture checkout", flush=True)
    sha = os.environ["GITHUB_SHA"]
    release.require(re.fullmatch("[0-9a-f]{40}", sha))
    project, reference = work / "project", work / "reference"
    release.require(driver.run(app, env, ["git", "rev-parse", "HEAD"], "checkout").decode().strip() == sha)
    clean_checkout(driver, app, project, env, sha)
    print("Staging synthetic Google Services for release import and Gradle", flush=True)
    tandoor_bundle_services.stage(project)
    version = release.representative_version(project)

    print("Checking public debug certificate", flush=True)
    key = project / preview.DEBUG_KEYSTORE_REL
    release.require(key.resolve(strict=True) == key and key.is_file())
    store = work / "fixture.ks"
    shutil.copyfile(key, store)
    release.require(preview.export_debug_keystore_sha256(store, env) == preview.PUBLIC_DEBUG_CERT_SHA256)
    alias, password = preview.DEBUG_KEY_ALIAS, preview.DEBUG_KEY_PASSWORD

    print("Checking strict Android release import", flush=True)
    shutil.copytree(project, reference, symlinks=True)
    try:
        _, original = release.import_release_model(driver, project, env, store, alias, version)
    except driver.Blocked as error:
        report_model_failure(error)
        raise

    print("Building independent Gradle fixture bundle", flush=True)
    gradle = dict(env, ANDROID_KEYSTORE_FILE=str(store), ANDROID_KEY_ALIAS=alias,
                  ANDROID_KEYSTORE_PASSWORD=password, ANDROID_KEY_PASSWORD=password)
    driver.run(reference, gradle, [
        "./gradlew", "--no-daemon", "--no-scan", "--no-build-cache", "--no-configuration-cache",
        "-Dorg.gradle.isolated-projects=false", "-Dorg.gradle.unsafe.isolated-projects=false",
        "-PrequireReleaseSigning=true", *version.flags, ":androidApp:bundleRelease",
    ], "reference")
    outputs = reference / "androidApp/build/outputs"
    reference_aab, = (outputs / "bundle/release").glob("*.aab")
    release.require(reference_aab.is_file() and reference_aab.resolve() == reference_aab)

    print("Staging the verified release model in a clean checkout", flush=True)
    target = work / "candidate"
    clean_checkout(driver, app, target, env, sha)
    release.require((target / preview.DEBUG_KEYSTORE_REL).read_bytes() == store.read_bytes())
    tandoor_bundle_services.stage(target)
    lock = tandoor_bundle_model.stage(project, target, original)
    release.require(lock == target / "tandoor.lock" and lock.read_bytes() == original)
    # Prove a portable import can sign after its original store disappears.
    # Older engines still require the literal, independently checked path.
    portable = tandoor_bundle_model.portable(target)
    release.require(type(portable) is bool)
    if portable:
        print("Relocating the environment-bound public signing fixture", flush=True)
        directory = work / "candidate-signing"
        directory.mkdir(mode=0o700)
        release.require(store.resolve(strict=True) == store and store.is_file() and store.stat().st_nlink == 1)
        store = store.rename(directory / "fixture.ks")
        store.chmod(0o600)
        release.require(not os.path.lexists(work / "fixture.ks"))
        release.require(preview.export_debug_keystore_sha256(store, env) == preview.PUBLIC_DEBUG_CERT_SHA256)
    else:
        print("Keeping the literal public signing fixture path for this engine", flush=True)
    print("Building locked Tandoor fixture bundle without Gradle", flush=True)
    signing, attempted = standalone(work, target, env)
    signing.update(**version.env, RELEASE_STORE_FILE=str(store), RELEASE_KEY_ALIAS=alias,
                   RELEASE_STORE_PASSWORD=password, RELEASE_KEY_PASSWORD=password)
    candidate = release.build_candidate(driver, target, signing, lock, original, store)
    release.require(not os.path.lexists(attempted) and not os.path.lexists(work / "fixture.ks"))
    release.require(not any(Path(signing["GRADLE_USER_HOME"]).iterdir()))
    release.require(not any(os.path.lexists(target / name) for name in (*WRAPPERS, ".gradle")))
    print("Verifying synthetic release Google Services resources", flush=True)
    tandoor_bundle_services.verify(reference, target)
    print("Verifying public fixture bundle evidence", flush=True)
    verify(driver, reference_aab, candidate, outputs / "mapping/release", candidate.parent, version, env)


def main():
    os.umask(0o077)
    try:
        workspace = Path(os.environ["GITHUB_WORKSPACE"]).resolve(strict=True)
        app, engine = workspace / "app", workspace / "tandoor/engine"
        release.require(Path.cwd() == app and engine.resolve(strict=True) == engine)
        sys.path.insert(0, str(engine / "tests"))
        import homesafe_release as driver
        from scripts.ci.tandoor_bundle_evidence import verify

        release.require(Path(driver.__file__).resolve() == engine / "tests/homesafe_release.py")
        with tempfile.TemporaryDirectory(dir=os.environ["TMPDIR"]) as scratch:
            compare(Path(scratch).resolve(), app, engine, driver, verify)
    except Exception:
        sys.exit("Public bundle fixture blocked at the last reported stage.")
    print("Public fixture comparison passed with synthetic Firebase configuration. "
          "Production signing and live Firebase were not exercised.")


if __name__ == "__main__":
    main()
