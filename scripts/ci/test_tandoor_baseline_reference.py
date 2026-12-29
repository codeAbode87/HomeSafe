"""Exercise the Gradle reference gate with isolated synthetic APKs and metadata."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

if __package__:
    from . import tandoor_baseline_reference as reference
else:
    import tandoor_baseline_reference as reference

gate = reference.gate
SHA = "a" * 40


class Reference(unittest.TestCase):
    def setUp(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.source = tmp / "source"
        self.source.mkdir()
        self.work = tmp / "session"
        self.work.mkdir()
        self.root = self.work / "app"
        self.enterContext(patch.dict(os.environ, dict(JAVA_HOME="jdk", ANDROID_HOME="sdk", SECRET="private")))
        # Filesystem mtimes can lag time_ns() by one clock tick in the stub build.
        self.enterContext(patch.object(reference.time, "time_ns", return_value=2_000_000_000))
        self.env = gate.environment(self.work)
        self.native = gate.apk_paths(self.work, self.env)
        self.snapshot(self.source, self.work, self.env, SHA)
        self.enterContext(patch.object(gate, "KEY_SHA", gate.digest(self.root / gate.KEY)))
        for path in self.native.values():
            path.parent.mkdir(parents=True)
            path.write_bytes(b"native")
        self.lock = self.root / "tandoor.lock"
        self.lock.write_bytes(b"lock")
        self.proof = self.work / "qualified.json"
        self.write_proof()
        self.enterContext(patch.object(gate, "snapshot", self.snapshot))
        self.enterContext(patch.object(gate, "run", self.tool))
        self.build = self.enterContext(patch.object(subprocess, "run", side_effect=self.gradle))
        self.model = self.enterContext(patch.object(gate, "engine"))
        self.compare = self.enterContext(patch.object(reference, "compare"))
        self.origin = SHA

    def snapshot(self, source, work, env, sha):
        self.assertEqual(sha, SHA)
        self.assertEqual(source, self.source)
        self.assertEqual(env, self.env)
        root = work / "app"
        for path, data in (
                (gate.KEY, b"debug"),
                ("androidApp/tandoor.xdl", b"model"),
                *((name, text.encode()) for name, text in gate.logins().items()),
                (gate.weather.WEATHER_API, (Path(__file__).resolve().parents[2] / gate.weather.WEATHER_API).read_bytes())):
            file = root / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(data)

    def write_proof(self):
        self.proof.write_text(json.dumps(dict(sha=SHA, lock=gate.digest(self.lock), **gate.inputs(self.root),
                                              pair={key: gate.digest(p) for key, p in self.native.items()})))

    def tool(self, cwd, env, name, *args):
        if name == "git":
            return self.origin
        if Path(name).name == "apksigner":
            signer = gate.CERT if "androidApp" in args[-1].parts else "different"
            return f"Signer #1 certificate SHA-256 digest: {signer}"
        if args[1] == "badging":
            return f"package: name='{gate.APP if 'androidApp' in args[2].parts else gate.TEST}'"
        if "androidApp" in args[2].parts:
            return "E: profileable\n:shell(1)=true"
        return f'E: instrumentation\n:targetPackage(1)="{gate.TEST}"\n:name(2)="{gate.RUNNER}"'

    def gradle(self, command, *, env, cwd, check, stdout, stderr):
        self.assertTrue(check)
        self.assertEqual((stdout, stderr), (subprocess.DEVNULL, subprocess.DEVNULL))
        self.assertEqual(env, self.env)
        self.assertNotIn("SECRET", env)
        self.assertEqual(cwd.parent.parent, self.work)
        self.assertNotEqual(cwd, self.root)
        self.assertEqual(command, ["./gradlew", "--no-daemon", "--no-build-cache", "--max-workers=2",
                                   ":androidApp:assembleNonMinifiedRelease", ":baselineprofile:assembleNonMinifiedRelease"])
        self.ref = cwd
        self.paths = {}
        for key, module, package in (("apk", "androidApp", gate.APP), ("testApk", "baselineprofile", gate.TEST)):
            directory = cwd / module / "build/outputs/apk" / gate.VARIANT
            directory.mkdir(parents=True)
            path = directory / f"{module}-nonMinifiedRelease.apk"
            with ZipFile(path, "w") as apk:
                apk.writestr("classes.dex", b"L" + gate.TEST.replace(".", "/").encode() + b"/BaselineProfileGenerator;")
            self.paths[key] = path
            (directory / "output-metadata.json").write_text(json.dumps(dict(
                variantName=gate.VARIANT, applicationId=package, artifactType=dict(type="APK"),
                elements=[dict(type="SINGLE", filters=[], outputFile=path.name)])))

    def test_gradle_and_native_are_independent_and_cleanup_is_after_comparison(self):
        def compare(paths, native):
            self.assertEqual(paths, self.paths)
            self.assertEqual(native, self.native)
            self.assertTrue(all(path.is_file() for path in paths.values()))
        self.compare.side_effect = compare
        reference.verify(self.source, self.work, SHA)
        self.compare.assert_called_once()
        self.model.assert_called_once_with(self.ref.parent, self.env, "check", "--android-only", "--gradle")
        self.assertFalse(self.ref.exists())
        self.assertTrue(self.lock.is_file())
        self.assertEqual((self.work / "reference.sha256").read_text(), gate.digest(self.proof) + "\n")
        with self.assertRaises(gate.Blocked):
            reference.verify(self.source, self.work, SHA)
        self.build.assert_called_once()

    def test_services_must_match_and_generate_correct_reference_values(self):
        services = self.work / "input.json"
        gate.firebase.fixture(services)
        gate.firebase.stage(self.root, services)
        self.write_proof()
        values = self.native["apk"].parent / "generated-res/google-services/values/values.xml"
        values.parent.mkdir(parents=True)
        expected = gate.firebase._expected(services.read_bytes())
        values.write_text("<resources>" + "".join(
            f'<string name="{k}" translatable="false">{v}</string>' for k, v in expected.items()) + "</resources>")
        with self.assertRaisesRegex(gate.Blocked, "reference inputs"):
            reference.verify(self.source, self.work, SHA)
        self.build.assert_not_called()

        def assemble(*args, **kwargs):
            self.gradle(*args, **kwargs)
            self.assertEqual(gate.firebase.evidence(self.ref), gate.digest(services))
            xml = self.ref / "androidApp/build/generated/res/processNonMinifiedReleaseGoogleServices/values/values.xml"
            xml.parent.mkdir(parents=True)
            xml.write_bytes(b"<resources/>" if invalid else values.read_bytes())

        self.build.side_effect = assemble
        invalid = True
        with self.assertRaisesRegex(gate.Blocked, "Google Services"):
            reference.verify(self.source, self.work, SHA, services=services)
        self.assertFalse((self.work / "reference.sha256").exists())
        self.compare.assert_not_called()
        invalid = False
        reference.verify(self.source, self.work, SHA, services=services)
        self.compare.assert_called_once()
        self.assertTrue((self.work / "reference.sha256").is_file())

    def test_fixture_must_match(self):
        (self.root / ".tandoor").rename(self.work / "native")
        gate.weather.stage(self.root)
        (self.work / "native").rename(self.root / ".tandoor")
        self.write_proof()
        with self.assertRaises(gate.Blocked):
            reference.verify(self.source, self.work, SHA)
        self.build.assert_not_called()
        self.compare.side_effect = lambda *_: self.assertTrue(gate.weather.fixture_staged(self.ref))
        reference.verify(self.source, self.work, SHA, fixture_weather=True)
        self.compare.assert_called_once()

    def test_rejects_wrong_head_and_changed_qualification_before_build(self):
        with self.assertRaises(gate.Blocked):
            reference.verify(self.source, self.work, "b" * 40)
        for path in (self.lock, self.root / "androidApp/tandoor.xdl", self.root / "local.properties", *self.native.values()):
            original = path.read_bytes()
            path.write_bytes(b"changed")
            with self.assertRaises(gate.Blocked):
                reference.verify(self.source, self.work, SHA)
            path.write_bytes(original)
        self.build.assert_not_called()

    def test_matching_apks_do_not_qualify_a_different_or_missing_revision(self):
        proof = json.loads(self.proof.read_text())
        proof.pop("sha")
        for stale in (proof, dict(proof, sha="b" * 40)):
            self.proof.write_text(json.dumps(stale))
            with self.assertRaisesRegex(gate.Blocked, "Changed qualified pair"):
                reference.verify(self.source, self.work, SHA)
        self.build.assert_not_called()

    def test_model_differing_from_gradle_blocks_before_build(self):
        self.model.side_effect = gate.Blocked("Gradle comparison differs")
        with self.assertRaisesRegex(gate.Blocked, "Gradle comparison"):
            reference.verify(self.source, self.work, SHA)
        self.build.assert_not_called()
        self.assertFalse((self.work / "reference.sha256").exists())

    def test_gradle_output_metadata_is_authoritative(self):
        for issue in ("variant", "package", "extra", "redirect", "old", "symlink", "split"):
            def bad(*args, **kwargs):
                self.gradle(*args, **kwargs)
                apk = self.paths["testApk"]
                meta = apk.parent / "output-metadata.json"
                row = json.loads(meta.read_text())
                if issue == "variant":
                    row["variantName"] = "release"
                elif issue == "package":
                    row["applicationId"] = gate.APP
                elif issue == "extra":
                    (apk.parent / "other.apk").touch()
                elif issue == "redirect":
                    row["elements"][0]["outputFile"] = str(apk)
                elif issue == "old":
                    os.utime(apk, (1, 1))
                elif issue == "symlink":
                    apk.unlink()
                    apk.symlink_to(self.native["testApk"])
                else:
                    row["elements"].append(row["elements"][0])
                meta.write_text(json.dumps(row))
            self.build.side_effect = bad
            with self.subTest(issue=issue), self.assertRaises(gate.Blocked):
                reference.verify(self.source, self.work, SHA)
            self.assertFalse(self.ref.exists())
        self.compare.assert_not_called()

    def test_comparator_failure_and_input_drift_fail_closed(self):
        self.compare.side_effect = ValueError("mismatch")
        with self.assertRaises(ValueError):
            reference.verify(self.source, self.work, SHA)
        self.assertFalse(self.ref.exists())
        for issue in ("apk", "sha", "lock"):
            def drift(paths, native):
                if issue == "apk":
                    paths["apk"].write_bytes(b"changed")
                elif issue == "sha":
                    self.origin = "b" * 40
                else:
                    self.lock.write_bytes(b"changed")
            self.compare.side_effect = drift
            with self.subTest(issue=issue), self.assertRaises(gate.Blocked):
                reference.verify(self.source, self.work, SHA)
            self.origin = SHA
            self.assertFalse(self.ref.exists())
