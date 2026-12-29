"""Qualify a synthetic HomeSafe baseline profile pair, then capture on a fresh CI emulator.

Run assemble NEW_SESSION, remove the replay directory, run tandoor_baseline_reference.py
on the same session, then capture SESSION emulator-5554. The caller owns the session. Use assemble --fixture-weather for synthetic CI
qualification only. Never publish those profiles.
"""
import argparse
from contextlib import nullcontext
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
from zipfile import ZipFile

if __package__:
    from . import tandoor_baseline_merge
else:
    import tandoor_baseline_merge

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


if __package__:
    from . import tandoor_baseline_services as firebase, tandoor_baseline_weather as weather
else:
    import tandoor_baseline_services as firebase
    import tandoor_baseline_weather as weather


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


def revision(source, env):
    sha = run(source, env, "git", "rev-parse", "HEAD").strip()
    require(re.fullmatch("[0-9a-f]{40}", sha), "Invalid baseline revision")
    return sha


def snapshot(source, work, env, sha):
    root = work / "app"
    root.mkdir()
    # No untracked inputs, Git configuration, existing locks or generated XDL.
    archive = work / "source.tar"
    subprocess.run(["git", "archive", "--format=tar", "-o", archive, sha],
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


def capture_failure(work, report):
    # Tandoor writes the transcript before parsing and JUnit before collecting
    # profiles. Never follow paths in the report or print any diagnostic input.
    results = work / "app/.tandoor" / VARIANT / "baselineprofile/results"

    def local(name):
        path = results / name
        try:
            if path.resolve(strict=True) == path and path.is_file() and path.stat().st_nlink == 1:
                with path.open("rb") as stream:
                    return stream.read(1024 * 1024).decode("utf-8", errors="replace")
        except (OSError, RuntimeError):
            pass
        return ""

    xml = local("TEST-instrumentation.xml")
    transcript = local("instrumentation.txt")
    details = [xml, transcript]
    for field, key in (("errors", "message"), ("failures", "trace")):
        rows = report.get(field)
        if isinstance(rows, list):
            details.extend(row[key] for row in rows[:32] if isinstance(row, dict) and isinstance(row.get(key), str))
    text = "\n".join(details).lower()
    if "missing, ambiguous or invalid androidx profile report" in text:
        if "INSTRUMENTATION_STATUS: additionalTestOutputFile_" in transcript:
            return "AndroidX profile records rejected"
        if transcript and "INSTRUMENTATION_CODE: -1" in transcript:
            return "AndroidX profile records missing"
        return "Invalid AndroidX profile report"
    if any(isinstance(row, dict) and str(row.get("message")).startswith("publish ")
           for row in (report["errors"][:32] if isinstance(report.get("errors"), list) else [])):
        return "Profile publication"
    if report.get("skipped") or "<skipped/>" in xml:
        return "Generator skipped"
    for category, markers in (
        ("APK installation", ("adb install failed", "adb did not install", "install_failed_")),
        ("Profile output setup", ("adb create profile output failed", "unable to select a directory for writing files")),
        ("Profile transfer", ("adb check profile file failed", "adb pull profile failed", "adb clean profile output failed")),
        ("Profile merge", ("invalid androidx profile", "empty androidx profile")),
        ("Sign-in autofill", ("sign-in form without the autofill button",)),
        ("Sign-in connect", ("no connect button",)),
        ("Home feed timeout", ("home feed did not appear within",)),
        ("Home feed scroll", ("home feed not on screen",)),
        ("Weather launch", ("the weather app did not open",)),
        ("Weather place search", ("no way into the weather app", "no place search field")),
        ("Weather geocoding", ("no place found for",)),
        ("Weather forecast timeout", ("no forecast within",)),
        ("Weather forecast tab", ("no forecast tab", "weather_forecast not on screen")),
        ("Weather today tab", ("no today tab", "weather_today not on screen", "weather_today not back on screen")),
        ("AndroidX profile generation", ("generated profile is empty", "no profiles found for")),
        ("Instrumentation timeout", ("timeoutexception", "timed out", "testtimedout", "timeout waiting")),
        ("Instrumentation process crash", ("process crashed", "process has crashed", "process died")),
        ("Instrumentation runner", ("adb instrument failed", "instrumentation_failed", "instrumentation error",
                                    "unable to find instrumentation", "unable to instantiate instrumentation",
                                    "incomplete instrumentation", "unexpected instrumentation status",
                                    "instrumentation_result: shortmsg=", "initializationerror")),
        ("Weather settings", ("no weather settings button", "no still sky switch")),
        ("Generator assertion", ("assertionerror", "illegalstateexception")),
        ("AndroidX benchmark", ("androidx.benchmark.",)),
        ("Generator failure", ("<failure>", "instrumentation_status: stack=")),
    ):
        if any(marker in text for marker in markers):
            return category
    return "Unclassified capture failure"


def engine(work, env, command, *args, pending=False):
    print(f"Running {command} for {VARIANT}", flush=True)
    recording = command == "device-test" and "--profile-output" in args
    try:
        proc = subprocess.run(["tandoor", command, *args, "--variant", VARIANT, "--once", "--json"],
                              cwd=work / "app", env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=45 * 60 if recording else None)
    except subprocess.TimeoutExpired:
        raise Blocked("Device capture timed out" if recording else "Engine timed out") from None
    try:
        report = json.loads(proc.stdout)
    except (ValueError, RecursionError):
        if not recording:
            raise
        report = {}
    if recording:
        if not isinstance(report, dict):
            report = {}
        if proc.returncode != 0 or report.get("ok") is not True:
            raise Blocked("device-test failed. " + capture_failure(work, report))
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


def inspect_pair(work, env, report, *, paths=None):
    tools = Path(env["ANDROID_HOME"]) / "build-tools/36.0.0"
    hashes = {}
    expected = apk_paths(work, env) if paths is None else paths
    for key in ("apk", "testApk"):
        apk = expected[key]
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


def weather_evidence(root):
    source = root / weather.WEATHER_API
    require(source.is_file() and source.resolve() == source and source.stat().st_nlink == 1,
            "Missing or redirected weather client")
    try:
        return digest(source) if weather.fixture_staged(root) else None
    except ValueError:
        raise Blocked("Invalid weather configuration") from None


def services_check(action, *args):
    try:
        return action(*args)
    except (ValueError, OSError):
        raise Blocked("Invalid Google Services input or generated resources") from None


def inputs(root):
    return dict(weather=weather_evidence(root), weather_sha256=digest(root / weather.WEATHER_API),
                services=services_check(firebase.evidence, root))


def native_services(work, env):
    values = apk_paths(work, env)["apk"].parent / "generated-res/google-services/values/values.xml"
    services_check(firebase.verify, work / "app", values)


def assemble(source, work, *, fixture_weather=False, services=None):
    require(not work.is_relative_to(source), "Session must be outside the checkout")
    work.mkdir(mode=0o700)
    for name in ("tmp", "home"):
        (work / name).mkdir()
    env = environment(work)
    sha = revision(source, env)
    snapshot(source, work, env, sha)
    root = work / "app"
    if fixture_weather:
        try:
            weather.stage(root)
        except ValueError:
            raise Blocked("Cannot stage synthetic weather") from None
    staged = services_check(firebase.stage, root, services)
    initial = inputs(root)
    require((initial["weather"] is not None) == fixture_weather, "Wrong weather mode")
    require(staged == initial["services"], "Changed Google Services input")
    import_project(work, env)
    args = ("device-test", ":baselineprofile", "--assemble-only")
    original = inspect_pair(work, env, engine(work, env, *args))
    native_services(work, env)
    require(inputs(root) == initial, "Qualification inputs changed")
    lock = work / "app/tandoor.lock"
    locked = digest(lock)
    replay = work / "replay"
    require(not replay.exists(), "Replay directory already exists")
    clean = dict(env, TANDOOR_OUT=str(replay))
    rebuilt = inspect_pair(work, clean, engine(work, clean, *args, "--locked", "--offline"))
    require(original == rebuilt and digest(lock) == locked, "Clean replay changed APKs or lock")
    native_services(work, clean)
    require(inputs(root) == initial, "Qualification inputs changed during replay")
    require(revision(source, env) == sha, "Baseline revision changed during qualification")
    with (work / "qualified.json").open("x") as file:
        json.dump(dict(sha=sha, lock=locked, pair=original, **initial), file)
    print("Signed APKs matched a clean locked offline build", original)


def validate_profiles(output, report):
    require(report["ok"] is True and all(type(report[k]) is int and report[k] == count
            for k, count in (("passed", 1), ("failed", 0), ("skipped", 0))), "Generator did not pass once")
    rows = report["profiles"]
    require(len(rows) == 2 and {p.name for p in output.iterdir()} == PROFILES
            and {r["path"] for r in rows} == {str(output / name) for name in PROFILES}, "Wrong profile outputs")
    # The sole generator includes its entire journey in startup. Tandoor has
    # already merged, sorted and normalized both files from that same capture.
    hashes = set()
    for row in rows:
        path = Path(row["path"])
        hashes.add(digest(path))
        require(path.stat().st_nlink == 1, "Linked profile output")
    require(len(hashes) == 1, "Baseline and startup profiles differ")
    count = validate_rules((output / "baseline-prof.txt").read_bytes())
    require(all(type(row["rules"]) is int and row["rules"] == count for row in rows),
            "Invalid HomeSafe profile")
    return hashes.pop()


def validate_rules(data):
    rules = data.decode("utf-8").splitlines()
    require(b"\x00" not in data and len(rules) == len(set(rules))
            and all(re.fullmatch(r"H?S?P?L[^;\s]+;(?:->\S+)?", line) for line in rules),
            "Invalid HomeSafe profile")
    # Require the actual entry points. Class loads or background weather
    # database activity alone do not establish that the UI journey ran.
    require(any(re.fullmatch(r"H?SP?Lcom/meticulouscreations/homesafe/MainActivity;->onCreate\(Landroid/os/Bundle;\)V",
                             line) for line in rules), "Missing HomeSafe startup method")
    require(any(re.fullmatch(r"[HSP]+Lcom/meticulouscreations/homesafe/weather/ui/WeatherAppKt;->WeatherApp\("
                             r"[^()]*Landroidx/compose/runtime/Composer;I+\)V", line) for line in rules),
            "Missing HomeSafe weather UI method")
    return len(rules)


def verified_reference(work, env):
    qualified = work / "qualified.json"
    stamp = digest(qualified)
    proof = json.loads(qualified.read_text())
    initial = inputs(work / "app")
    require("weather" in proof and proof["weather"] == initial["weather"], "Changed qualified weather mode")
    require(isinstance(proof.get("sha"), str) and re.fullmatch("[0-9a-f]{40}", proof["sha"])
            and proof == dict(sha=proof["sha"], lock=digest(work / "app/tandoor.lock"),
                              pair={key: digest(path) for key, path in apk_paths(work, env).items()}, **initial),
            "Changed qualified pair or capture inputs")
    receipt = work / "reference.sha256"
    require(receipt.is_file() and receipt.resolve() == receipt and receipt.stat().st_nlink == 1
            and receipt.read_bytes() == (stamp + "\n").encode() and digest(qualified) == stamp,
            "Missing or mismatched Gradle reference")
    native_services(work, env)
    return proof


def capture(work, serial):
    env = environment(work)
    require(serial == "emulator-5554", "Expected dedicated CI emulator")
    adb = Path(env["ANDROID_HOME"]) / "platform-tools/adb"
    def prop(key):
        return run(work, env, adb, "-s", serial, "shell", "getprop", key).strip()

    require(prop("ro.build.version.sdk") == "34" and (prop("ro.boot.qemu") == "1" or prop("ro.kernel.qemu") == "1"),
            "Expected API 34 emulator")
    proof = verified_reference(work, env)
    fixture = proof["weather"]
    lock = work / "app/tandoor.lock"
    output = work / "capture"
    require(not any(os.path.lexists(work / name) for name in ("capture", "profiles", "completed.json")),
            "Stale profile output")
    qualified = digest(work / "qualified.json")
    with weather.weather_server() if fixture else nullcontext() as server:
        report = engine(work, env, "device-test", ":baselineprofile", "--locked", "--offline", "--device", serial,
                        "--only", GENERATOR, "--profile-output", str(output), "--keep-profile-inputs")
        if fixture:
            try:
                server.verify()
            except ValueError:
                raise Blocked("Synthetic weather search or forecast was not verified") from None
    require(verified_reference(work, env) == proof, "Qualification inputs changed during capture")
    require(inspect_pair(work, env, report) == proof["pair"] and digest(lock) == proof["lock"],
            "Capture differed from qualified APKs")
    try:
        dated = tandoor_baseline_merge.compare(work, env, output)
    except ValueError:
        raise Blocked("AndroidX baseline merge comparison failed") from None
    inputs = output / "inputs"
    require(dated and set(dated) == set(inputs.iterdir())
            and all(path.parent == inputs and path.resolve() == path and path.is_file()
                    and path.stat().st_nlink == 1 for path in dated), "Changed profile inputs")
    for path in dated:
        path.unlink()
    inputs.rmdir()
    checksum = validate_profiles(output, report)
    require(verified_reference(work, env) == proof and digest(work / "qualified.json") == qualified,
            "Qualification changed during profile merge")
    output.rename(work / "profiles")
    receipt = dict(qualified=qualified, profiles={name: checksum for name in PROFILES})
    with (work / "completed.json").open("x") as file:
        os.fchmod(file.fileno(), 0o600)
        json.dump(receipt, file, sort_keys=True)
    print("Verified AndroidX merge for baseline and startup profile rules", sorted(row["rules"] for row in report["profiles"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(required=True, dest="mode")
    build = modes.add_parser("assemble")
    build.add_argument("session", type=Path)
    build.add_argument("--services", type=Path)
    build.add_argument("--fixture-weather", action="store_true",
                       help="Use synthetic weather in the disposable qualification only. Do not publish.")
    device = modes.add_parser("capture")
    device.add_argument("session", type=Path)
    device.add_argument("serial")
    options = parser.parse_args()
    try:
        work = options.session.resolve()
        if options.mode == "assemble":
            assemble(Path.cwd().resolve(), work, fixture_weather=options.fixture_weather, services=options.services)
        else:
            capture(work, options.serial)
    except Blocked as error:
        sys.exit(str(error))
    except Exception as error:
        sys.exit(f"Baseline qualification failed ({type(error).__name__})")
