"""Build disposable release bundles using only HomeSafe's public debug fixture."""
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.ci import tandoor_preview as preview, tandoor_release as release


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
    driver.checkout(app, project, env, None)
    for checkout in (app, project):
        release.require(driver.run(checkout, env, ["git", "rev-parse", "HEAD"], "checkout").decode().strip() == sha)
    for rel in (*preview.FORBIDDEN_CHECKOUT_ENTRIES, "androidApp/build"):
        entry = project / rel
        release.require(not entry.exists() and not entry.is_symlink())
    release.require(not any(project.rglob("google-services.json")))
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
    lock, original = release.import_release_model(driver, project, env, store, alias, version)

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

    print("Building locked Tandoor fixture bundle", flush=True)
    signing = dict(env, **version.env, RELEASE_STORE_FILE=str(store), RELEASE_KEY_ALIAS=alias,
                   RELEASE_STORE_PASSWORD=password, RELEASE_KEY_PASSWORD=password)
    candidate = release.build_candidate(driver, project, signing, lock, original, store)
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
    print("Public fixture comparison passed. Production signing and Firebase were not exercised.")


if __name__ == "__main__":
    main()
