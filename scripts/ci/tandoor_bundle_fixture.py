"""Build disposable release bundles using only HomeSafe's public debug fixture."""
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.ci import tandoor_bundle_services
from scripts.ci import tandoor_preview as preview, tandoor_release as release


def check_checkout(driver, target, env, sha):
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
    release.checkout_model(driver, app, project, env, sha)
    driver.checkout(app, reference, env, None)
    for target in (project, reference):
        check_checkout(driver, target, env, sha)
        tandoor_bundle_services.stage(target)
    version = release.representative_version(project)

    print("Checking public debug certificate", flush=True)
    key = project / preview.DEBUG_KEYSTORE_REL
    release.require(key.resolve(strict=True) == key and key.is_file())
    store = work / "fixture.ks"
    shutil.copyfile(key, store)
    release.require(preview.export_debug_keystore_sha256(store, env) == preview.PUBLIC_DEBUG_CERT_SHA256)
    signing = dict(env, ANDROID_KEYSTORE_FILE=str(store), ANDROID_KEY_ALIAS=preview.DEBUG_KEY_ALIAS,
                   ANDROID_KEYSTORE_PASSWORD=preview.DEBUG_KEY_PASSWORD, ANDROID_KEY_PASSWORD=preview.DEBUG_KEY_PASSWORD)

    print("Checking the tracked release model", flush=True)
    release.check_release_model(driver, project, env)
    print("Building independent Gradle fixture bundle", flush=True)
    reference_aab, reference_r8 = release.build_reference(driver, reference, signing, version)
    print("Building locked Tandoor fixture bundle without Gradle", flush=True)
    candidate = release.build_candidate(driver, work, project, dict(signing, **version.env), store)
    print("Verifying synthetic release Google Services resources", flush=True)
    tandoor_bundle_services.verify(reference, project)
    print("Verifying public fixture bundle evidence", flush=True)
    verify(driver, reference_aab, candidate, reference_r8, candidate.parent, version, env)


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
