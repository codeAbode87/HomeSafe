import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.ci import tandoor_device_stage as staging
from scripts.ci.test_tandoor_device_parity import OUT, SHA, write


def bytecode(module, name, compiler="kotlin"):
    path = Path(".tandoor/debug", module, compiler, name + ".class")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\xca\xfe\xba\xbe" + module.encode())
    return path


class DeviceStage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(contextlib.chdir(tmp.name))
        sections = ["[import scope]", "android"]
        for name in ("core-model", "core-data", "app", "shared", "androidApp"):
            Path(name).mkdir()
            Path(name, "tandoor.xdl").touch()
            sections.extend([f"[compile :{name}@androidTest debug]", f"[compile :{name} debug]",
                             f"[runtime :{name} debug]"])
            if name in ("app", "androidApp"):
                sections.append(":shared")
            sections.append(f"[runtime :{name}@androidTest debug]")
            if name == "androidApp":
                sections.append(":fake-frigate")
            else:
                sections.append(":" + name)
                if name == "app":
                    sections.append(":shared")
        sections.append("[compile :fake-frigate]")
        self.lock = Path("tandoor.lock")
        self.lock.write_text("\n".join(sections))
        self.test = bytecode("shared@androidTest", "demo/Suite")
        self.prod = bytecode("shared", "demo/Shared", "javac")
        bytecode("app", "App")
        bytecode("app@androidTest", "demo/Suite")
        self.journey = bytecode("app@androidTest", staging.runner.JOURNEYS.replace(".", "/") + "/Trip")
        bytecode("androidApp", "Target")
        bytecode("androidApp@androidTest", "Instrument")
        bytecode("fake-frigate", "Fixture")

    def test_isolated_snapshot_and_cleanup_even_on_failure(self):
        bytecode("shared@test", "demo/Suite")
        bytecode("shared", "Stale", "ic/kotlin")
        Path("build").mkdir()
        Path("build/Old.class").touch()
        self.prod.with_suffix(".java").touch()
        with self.assertRaisesRegex(RuntimeError, "probe"):
            with staging.stage("shared") as repo:
                outputs = {p.relative_to(repo).as_posix(): p.read_bytes() for p in repo.rglob("*") if p.is_file()}
                self.assertEqual(outputs, {"build/classes/demo/Shared.class": self.prod.read_bytes(),
                                           "build/classes/demo/Suite.class": self.test.read_bytes()})
                raise RuntimeError("probe")
        self.assertFalse(repo.exists())
        self.assertTrue(Path("build/Old.class").exists())

    def test_duplicate_helpers_are_private_to_each_apk(self):
        shared = bytecode("shared@androidTest", "demo/HelperKt")
        app = bytecode("app@androidTest", "demo/HelperKt")
        self.assertNotEqual(shared.read_bytes(), app.read_bytes())
        with staging.stage("shared") as first, staging.stage("app") as second:
            helper = "build/classes/demo/HelperKt.class"
            self.assertEqual((first / helper).read_bytes(), shared.read_bytes())
            self.assertEqual((second / helper).read_bytes(), app.read_bytes())

    def test_shared_test_apk_and_separate_target(self):
        for suite in ("app", "journeys", "e2e"):
            with staging.stage(suite) as repo:
                names = {p.stem for p in repo.rglob("*.class")}
                self.assertEqual(names, {"Shared", "Target", "Instrument", "Fixture"} if suite == "e2e"
                                 else {"Shared", "App", "Suite", "Trip"})
        self.journey.unlink()
        self.reject("app")
        self.reject("journeys")

    def reject(self, suite="shared"):
        with self.assertRaises((ValueError, OSError)):
            with staging.stage(suite):
                self.fail("invalid input reached Axiom")

    def test_duplicates_redirects_and_invalid_bytecode(self):
        for cls in ("Shared", "Suite"):
            duplicate = bytecode("shared", "demo/" + cls)
            self.reject()
            duplicate.unlink()
        self.prod.unlink()
        self.reject()
        self.prod.symlink_to(self.test.resolve())
        self.reject()
        self.prod.unlink()
        self.prod.write_bytes(b"bad")
        self.reject()
        self.prod.write_bytes(self.test.read_bytes())
        self.prod.parent.rename(self.prod.parent.with_name("other"))
        self.prod.parent.symlink_to("other")
        self.reject()

    def test_invalid_suite_and_runtime(self):
        self.reject("../app")
        original = self.lock.read_text()
        for replacement in ("", ":../app", ":shared@test", ":shared\n:shared", ":unknown"):
            self.lock.write_text(original.replace("[runtime :app@androidTest debug]\n:app\n:shared",
                                                  "[runtime :app@androidTest debug]\n:app\n" + replacement))
            self.reject("app")
        self.lock.write_text(original + "\n[runtime :shared debug]")
        self.reject()

    def test_staged_files_cover_executed_classes_in_their_own_suite(self):
        reports = {"shared": [[staging.digest("demo.Suite")]],
                   "journeys": [[staging.digest(staging.runner.JOURNEYS + ".Trip")]]}
        self.assertEqual(staging.check_stages(reports), 6)
        reports["shared"] = reports["journeys"]
        with self.assertRaises(ValueError):
            staging.check_stages(reports)

    def test_smoke_checks_every_suite_and_redacts_failures(self):
        cases = {"shared": "demo.PrivateShared", "app": "PrivateApp", "e2e": "Instrument",
                 "journeys": staging.runner.JOURNEYS + ".Trip"}
        bytecode("app@androidTest", "PrivateApp")
        self.test.rename(self.test.with_name("PrivateShared.class"))
        for name in ("core-data", "core-model"):
            cases[name] = name.replace("-", "")
            bytecode(name, cases[name] + "Main")
            bytecode(name + "@androidTest", cases[name])
        OUT.mkdir()
        for suite, cls in cases.items():
            write(suite, [(cls, "first", "")])
        (OUT / "results.json").write_text(json.dumps({cls + "#first": "passed" for cls in cases.values()}))
        with patch.dict(os.environ, GITHUB_SHA=SHA), contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(staging.main(), 0)
            self.assertRegex(output.getvalue(), r"^Verified 6 suites and \d+ staged class copies\n$")
            write("shared", [("PrivateApp", "first", "")])
            with contextlib.redirect_stderr(io.StringIO()) as errors:
                self.assertEqual(staging.main(), 1)
                self.assertNotIn("Private", errors.getvalue() + output.getvalue())
