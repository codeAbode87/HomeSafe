"""Qualify a synthetic HomeSafe baseline profile pair, then capture on a fresh CI emulator.

Run assemble NEW_SESSION followed by capture SESSION emulator-5554. The caller
owns the temporary session. Only profiles/*.txt should leave it.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
from zipfile import ZipFile

VARIANT = "nonMinifiedRelease"
APP = "com.meticulouscreations.homesafe"
TEST = APP + ".baselineprofile"
RUNNER = "androidx.test.runner.AndroidJUnitRunner"
GENERATOR = TEST + ".BaselineProfileGenerator#generate"
KEY = "androidApp/debug-signing.ks"
KEY_SHA = "1c9d02e722d8a1deceb6064af5d1856e1eec3f8ffecfed1fd805a2e18eacae9b"
CERT = "331b24685b4c1f409e201e87e714d5804aee82abb55715f8f84f867e6ff9f8d3"
# FakeFrigateState.ADMIN on the emulator's host. Never read a developer's account.
FIELDS = (("test.serverUrl", "TEST_SERVER_URL", "http://10.0.2.2:8971"),
          ("test.username", "TEST_USERNAME", "admin"),
          ("test.password", "TEST_PASSWORD", "correct-horse"))
PROFILES = {"baseline-prof.txt", "startup-prof.txt"}


class Blocked(Exception):
    pass


def require(condition, message):
    if not condition:
        raise Blocked(message)


def digest(path):
    require(path.is_file() and path.resolve() == path, "Missing or redirected file")
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def environment(work):
    env = {key: os.environ[key] for key in ("JAVA_HOME", "ANDROID_HOME", "PATH")}
    # settings.gradle.kts prefers the Maven Central mirror on hosted Linux runners.
    if os.environ.get("RUNNER_OS") == "Linux":
        env["RUNNER_OS"] = "Linux"
    require(not re.search(r"\s", str(work)), "Use a session path without whitespace")
    return dict(env, HOME=str(work / "home"), TMPDIR=str(work / "tmp"),
                JAVA_TOOL_OPTIONS=f"-Duser.home={work}/home -Djava.io.tmpdir={work}/tmp -XX:ActiveProcessorCount=2",
                GRADLE_USER_HOME=str(work / "gradle"),
                GRADLE_OPTS="-Dorg.gradle.daemon=false -Dorg.gradle.workers.max=2 "
                            "-Dorg.gradle.project.kotlin.kmp.eagerUnresolvedDependenciesDiagnostic=false",
                TANDOOR_STORE=str(work / "store"), TANDOOR_CACHE="off", TANDOOR_STRICT_IMPORT="1",
                TANDOOR_THREADS="2", TANDOOR_HEAP="3g", TANDOOR_CMDLINE_TOOLS="24.0")


def run(cwd, env, *args):
    # Never forward Gradle, compiler, adb or instrumentation logs to CI.
    result = subprocess.run(args, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    require(result.returncode == 0, f"{Path(args[0]).name} failed")
    return result.stdout.decode()


def snapshot(source, work, env):
    root = work / "app"
    root.mkdir()
    # No untracked inputs, Git configuration, existing locks or generated XDL.
    archive = work / "source.tar"
    subprocess.run(["git", "archive", "--format=tar", "-o", archive, "HEAD"],
                   cwd=source, env=env, check=True, stderr=subprocess.DEVNULL)
    with tarfile.open(archive) as tar:
        for entry in tar:
            path = Path(entry.name)
            require((entry.isdir() or entry.isfile()) and not path.is_absolute() and ".." not in path.parts,
                    "Unexpected source archive entry")
            if path.name in ("tandoor.xdl", "tandoor.lock"):
                continue
            require(path.name not in {"local.properties", "local.credentials.properties", "keystore.properties",
                                       "google-services.json", ".tandoor"} and
                    (path.suffix.lower() not in {".ks", ".jks", ".keystore", ".p12", ".pfx"} or str(path) == KEY),
                    "Unexpected local configuration or signing file")
            tar.extract(entry, root, filter="data")
    archive.unlink()
    require(digest(root / KEY) == KEY_SHA, "Unknown debug key")
    with (root / "local.credentials.properties").open("x") as out:
        for name, _, value in FIELDS:
            out.write(f"{name}={value}\n")


def engine(work, env, command, *args, pending=False):
    print(f"Running {command} for {VARIANT}", flush=True)
    proc = subprocess.run(["tandoor", command, *args, "--variant", VARIANT, "--once", "--json"],
                          cwd=work / "app", env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    report = json.loads(proc.stdout)
    if pending:
        expected = "- :androidApp: these fields of BuildConfig are not the same in Gradle and in the build files: "
        expected += ", ".join(sorted(field for _, field, _ in FIELDS))
        require(proc.returncode != 0 and report["ok"] is False and
                [e["message"] for e in report["errors"]] == ["Android-only import differs from Gradle:", expected]
                and (work / "app/.tandoor/import-pending").is_file(), "Unexpected first import result")
    else:
        require(proc.returncode == 0 and report["ok"] is True, f"{command} failed")
        if command in ("import", "check"):
            require(report["variant"] == VARIANT and report["gaps"] == report["order"] == [],
                    "Gradle comparison differs")
    return report


def import_project(work, env):
    root = work / "app"
    # Extract the model before providing Tandoor's localProperty values. This
    # keeps the release build's literal empty fields independent of this fixture.
    engine(work, env, "import", "--android-only", pending=True)
    model = json.loads((root / ".tandoor/gradle.json").read_text())
    modules = {m["path"]: m for m in model["modules"]}
    for name, package in ((":androidApp", APP), (":baselineprofile", TEST)):
        m = modules[name]
        settings = m["effective"]
        build, = [b for b in m["android"]["buildTypes"] if b["name"] == VARIANT]
        require(m["variant"] == VARIANT and settings["applicationId"] == package
                and build["minify"] is False and build["signing"] == "debug"
                and build["debuggable"] is (package == TEST), "Wrong profile build type")
        if package == APP:
            require(settings["profileable"] is True and settings["testOnly"] is False
                    and Path(settings["signing"]["file"]) == root / KEY, "Wrong profile target")
        else:
            args = settings["device"]["runnerArguments"]
            require(m["android"]["selfInstrumenting"] is True and settings["device"]["runner"] == RUNNER
                    and json.loads(args["targetAppId"]["value"]) == APP
                    and json.loads(args["androidx.benchmark.suppressErrors"]["value"]) == "EMULATOR,LOW-BATTERY,UNLOCKED",
                    "Wrong generator runner")
    with (root / "local.properties").open("x") as out:
        for _, field, value in FIELDS:
            out.write(f"{field}={value}\n")
    engine(work, env, "import", "--android-only", "--model", ".tandoor/gradle.json", "--offline")
    engine(work, env, "check", "--android-only", "--gradle", "--offline")


def apk_paths(work, env):
    output = Path(env.get("TANDOOR_OUT", work / "app/.tandoor"))
    return {key: output / VARIANT / module / f"{module}-{VARIANT}.apk"
            for key, module in (("apk", "androidApp"), ("testApk", "baselineprofile"))}


def inspect_pair(work, env, report):
    tools = Path(env["ANDROID_HOME"]) / "build-tools/36.0.0"
    hashes = {}
    for key, apk in apk_paths(work, env).items():
        package = APP if key == "apk" else TEST
        require(report[key] == str(apk), "Unexpected APK path")
        hashes[key] = digest(apk)
        certs = run(work, env, tools / "apksigner", "verify", "--print-certs", apk)
        badging = run(work, env, tools / "aapt2", "dump", "badging", apk)
        tree = run(work, env, tools / "aapt2", "dump", "xmltree", apk, "--file", "AndroidManifest.xml")
        require(f"package: name='{package}'" in badging, "Wrong APK package")
        if package == APP:
            require(re.findall(r"^Signer #\d+ certificate SHA-256 digest: (\w+)$", certs, re.M) == [CERT]
                    and "application-debuggable" not in badging and "E: profileable" in tree
                    and re.search(r":shell\([^)]*\)=true", tree)
                    and not re.search(r":testOnly\([^)]*\)=true", tree), "Wrong target flags or signing")
        else:
            require(tree.count("E: instrumentation") == 1
                    and re.search(r':targetPackage\([^)]*\)="' + re.escape(TEST) + '"', tree)
                    and re.search(r':name\([^)]*\)="' + re.escape(RUNNER) + '"', tree), "Wrong instrumentation")
            descriptor = b"L" + TEST.replace(".", "/").encode() + b"/BaselineProfileGenerator;"
            with ZipFile(apk) as z:
                require(any(descriptor in z.read(n) for n in z.namelist() if n.endswith(".dex")),
                        "Missing baseline generator")
    return hashes


def assemble(source, work):
    require(not work.is_relative_to(source), "Session must be outside the checkout")
    work.mkdir(mode=0o700)
    for name in ("tmp", "home"):
        (work / name).mkdir()
    env = environment(work)
    snapshot(source, work, env)
    import_project(work, env)
    args = ("device-test", ":baselineprofile", "--assemble-only")
    original = inspect_pair(work, env, engine(work, env, *args))
    lock = work / "app/tandoor.lock"
    locked = digest(lock)
    replay = work / "replay"
    require(not replay.exists(), "Replay directory already exists")
    clean = dict(env, TANDOOR_OUT=str(replay))
    rebuilt = inspect_pair(work, clean, engine(work, clean, *args, "--locked", "--offline"))
    require(original == rebuilt and digest(lock) == locked, "Clean replay changed APKs or lock")
    (work / "qualified.json").write_text(json.dumps({"lock": locked, "pair": original}))
    print("Signed APKs matched a clean locked offline build", original)


def validate_profiles(output, report):
    require(report["ok"] is True and all(type(report[k]) is int and report[k] == count
            for k, count in (("passed", 1), ("failed", 0), ("skipped", 0))), "Generator did not pass once")
    rows = report["profiles"]
    require(len(rows) == 2 and {p.name for p in output.iterdir()} == PROFILES
            and {r["path"] for r in rows} == {str(output / name) for name in PROFILES}, "Wrong profile outputs")
    for row in rows:
        path = Path(row["path"])
        digest(path)
        rules = path.read_text(encoding="utf-8").splitlines()
        require(type(row["rules"]) is int and row["rules"] == len(rules) == len(set(rules))
                and all(re.fullmatch(r"[HSP]*L[^;\s]+;(?:->\S+)?", line) for line in rules)
                and any(line.lstrip("HSP").startswith("Lcom/meticulouscreations/homesafe/") for line in rules),
                "Invalid HomeSafe profile")


def capture(work, serial):
    env = environment(work)
    require(serial == "emulator-5554", "Expected dedicated CI emulator")
    adb = Path(env["ANDROID_HOME"]) / "platform-tools/adb"
    def prop(key):
        return run(work, env, adb, "-s", serial, "shell", "getprop", key).strip()

    require(prop("ro.build.version.sdk") == "34" and (prop("ro.boot.qemu") == "1" or prop("ro.kernel.qemu") == "1"),
            "Expected API 34 emulator")
    proof = json.loads((work / "qualified.json").read_text())
    lock = work / "app/tandoor.lock"
    require(digest(lock) == proof["lock"], "Changed qualification lock")
    require({key: digest(path) for key, path in apk_paths(work, env).items()} == proof["pair"],
            "Qualified APKs changed before capture")
    output = work / "capture"
    require(not output.exists() and not (work / "profiles").exists(), "Stale profile output")
    report = engine(work, env, "device-test", ":baselineprofile", "--locked", "--offline", "--device", serial,
                    "--only", GENERATOR, "--profile-output", str(output))
    require(inspect_pair(work, env, report) == proof["pair"] and digest(lock) == proof["lock"],
            "Capture differed from qualified APKs")
    validate_profiles(output, report)
    output.rename(work / "profiles")
    print("Verified baseline and startup profile rules", sorted(row["rules"] for row in report["profiles"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(required=True, dest="mode")
    modes.add_parser("assemble").add_argument("session", type=Path)
    device = modes.add_parser("capture")
    device.add_argument("session", type=Path)
    device.add_argument("serial")
    options = parser.parse_args()
    try:
        work = options.session.resolve()
        if options.mode == "assemble":
            assemble(Path.cwd().resolve(), work)
        else:
            capture(work, options.serial)
    except Blocked as error:
        sys.exit(str(error))
    except Exception as error:
        sys.exit(f"Baseline qualification failed ({type(error).__name__})")
