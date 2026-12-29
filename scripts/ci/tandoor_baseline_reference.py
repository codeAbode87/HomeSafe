"""Check a qualified nonMinifiedRelease pair against a fresh, independent Gradle build."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

if __package__:
    from . import tandoor_baseline as gate
    from .tandoor_baseline_payload import compare
else:
    import tandoor_baseline as gate
    from tandoor_baseline_payload import compare


def check_head(source, env, sha):
    gate.require(re.fullmatch("[0-9a-f]{40}", sha)
                 and gate.run(source, env, "git", "rev-parse", "HEAD").strip() == sha,
                 "Unexpected baseline revision")


def evidence(root, fixture_weather):
    fixture = gate.weather_evidence(root)
    gate.require((fixture is not None) == fixture_weather, "Weather mode mismatch")
    login = root / "local.credentials.properties"
    gate.require(login.resolve() == login and login.is_file()
                 and login.read_text() == "".join(f"{name}={value}\n" for name, _, value in gate.FIELDS)
                 and gate.digest(root / gate.KEY) == gate.KEY_SHA, "Baseline fixture mismatch")
    return fixture, gate.digest(root / gate.weather.WEATHER_API)


def qualified(work, native, fixture_weather):
    proof = work / "qualified.json"
    stamp = gate.digest(proof)
    root = work / "app"
    weather = evidence(root, fixture_weather)
    gate.require(json.loads(proof.read_text()) == dict(
        lock=gate.digest(root / "tandoor.lock"), weather=weather[0],
        pair={key: gate.digest(path) for key, path in native.items()}), "Changed qualified pair")
    return stamp, weather


def gradle_pair(root, started):
    paths = {}
    metadata = {}
    for key, module, package in (("apk", "androidApp", gate.APP), ("testApk", "baselineprofile", gate.TEST)):
        directory = root / module / "build/outputs/apk" / gate.VARIANT
        meta = directory / "output-metadata.json"
        metadata[key] = gate.digest(meta)
        row = json.loads(meta.read_text())
        gate.require(row["variantName"] == gate.VARIANT and row["applicationId"] == package
                     and row["artifactType"]["type"] == "APK" and len(row["elements"]) == 1,
                     "Unexpected Gradle variant or output count")
        item = row["elements"][0]
        name = item["outputFile"]
        gate.require(item["type"] == "SINGLE" and item["filters"] == []
                     and re.fullmatch(r"[a-zA-Z0-9_.-]+\.apk", name), "Unexpected Gradle output")
        apk = directory / name
        gate.require(list(directory.glob("*.apk")) == [apk] and all(
            p.resolve() == p and p.is_file() and p.stat().st_nlink == 1 and p.stat().st_size
            and p.stat().st_mtime_ns >= started for p in (meta, apk)), "Stale or ambiguous Gradle pair")
        paths[key] = apk
    return paths, metadata


def verify(source, work, sha, fixture_weather=False):
    gate.require(work.is_dir() and work.resolve() == work and not work.is_relative_to(source)
                 and not any(os.path.lexists(work / name) for name in ("profiles", "capture", "replay")),
                 "Expected an uncaptured session after replay cleanup")
    env = gate.environment(work)
    check_head(source, env, sha)
    native = gate.apk_paths(work, env)
    proof = qualified(work, native, fixture_weather)
    with tempfile.TemporaryDirectory(dir=work, prefix="reference-") as temp:
        reference = Path(temp)
        gate.snapshot(source, reference, env)
        root = reference / "app"
        if fixture_weather:
            gate.weather.stage(root)
        gate.require(evidence(root, fixture_weather) == proof[1] and not any(
            os.path.lexists(root / module / "build") for module in ("androidApp", "baselineprofile")),
            "Unexpected reference inputs")
        started = time.time_ns()
        subprocess.run(["./gradlew", "--no-daemon", "--no-build-cache", "--max-workers=2",
                        ":androidApp:assembleNonMinifiedRelease", ":baselineprofile:assembleNonMinifiedRelease"],
                       cwd=root, env=env, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        paths, metadata = gradle_pair(root, started)
        hashes = gate.inspect_pair(work, env, {key: str(p) for key, p in paths.items()}, paths=paths)
        counts = compare(paths, native)
        check_head(source, env, sha)
        gate.require(evidence(root, fixture_weather) == proof[1]
                     and gradle_pair(root, started) == (paths, metadata)
                     and {key: gate.digest(p) for key, p in paths.items()} == hashes
                     and qualified(work, gate.apk_paths(work, env), fixture_weather) == proof,
                     "Baseline comparison inputs changed")
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("session", type=Path)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--fixture-weather", action="store_true")
    args = parser.parse_args()
    try:
        counts = verify(Path.cwd().resolve(), args.session.absolute(), args.sha, args.fixture_weather)
    except gate.Blocked as error:
        sys.exit(f"Baseline Gradle reference check failed ({error})")
    except subprocess.CalledProcessError:
        sys.exit("Baseline reference snapshot or Gradle assembly failed")
    except Exception as error:
        sys.exit(f"Baseline Gradle reference comparison failed ({type(error).__name__})")
    print("Verified baseline target and generator APKs against Gradle", counts)
