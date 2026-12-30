"""Exercise the private checkout, real pinned edit and fail-closed device control."""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo

from scripts.ci import tandoor_device_control as driver
from scripts.ci import tandoor_device_snapshot as snapshot
from scripts.ci.tandoor_axiom_control import SOURCE, TEST
from scripts.ci.tandoor_device_execution import FAILURES


class DeviceControl(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        workspace = Path(temp.name).resolve()
        self.root = workspace / "app"
        self.root.mkdir()
        self.enterContext(contextlib.chdir(self.root))
        self.scratch = self.root / ".snapshot.12345678"
        self.scratch.mkdir(mode=0o700)
        for path in (SOURCE, TEST):
            path.parent.mkdir(parents=True)
            shutil.copyfile(Path(__file__).resolve().parents[2] / path, path)
        self.saved = SOURCE.read_bytes()
        driver.LOCK.write_bytes(b"original lock")
        self.invoke = snapshot.invoke
        self.invoke("git", "init", "-q")
        self.invoke("git", "add", ".")
        self.invoke("git", "-c", "user.email=test@example.org", "-c", "user.name=test",
                    "commit", "-qm", "fixture")
        sha = self.invoke("git", "rev-parse", "HEAD").strip()
        self.enterContext(patch.dict(os.environ, GITHUB_WORKSPACE=str(workspace),
                                     GITHUB_ACTIONS="true", GITHUB_SHA=sha))
        self.args = ["--sha", sha, "--scratch", str(self.scratch), "--started-ns", "1"]
        self.known = FAILURES | {"other.Suite#first", "other.Suite#second"}
        self.seen, self.always = set(self.known), set()
        owners = dict.fromkeys(self.known, driver.SUITE)
        self.enterContext(patch.object(snapshot, "evidence", return_value=(
            [driver.SUITE], owners, {driver.SUITE: []}, {driver.SUITE: self.seen}, self.always)))
        self.enterContext(patch.object(snapshot, "invoke", side_effect=self.command))
        self.enterContext(patch.object(driver, "stage", side_effect=lambda suite: contextlib.nullcontext(Path.cwd())))
        self.execute = self.enterContext(patch.object(driver.execution, "execute", return_value=len(FAILURES)))
        self.builds = []
        self.changed = FAILURES
        self.baseline, self.floor = set(), set()
        self.fault = None
        self.original_apk = self.assemble(False)
        driver.APK.parent.mkdir(parents=True)
        shutil.copyfile(self.original_apk, driver.APK)

    def assemble(self, edited):
        path = Path(".tandoor/debug/core-model@androidTest/test.apk")
        path.parent.mkdir(parents=True, exist_ok=True)
        with ZipFile(path, "w") as apk:
            apk.writestr(ZipInfo("AndroidManifest.xml"), b"manifest")
            apk.writestr(ZipInfo("classes.dex"), b"new" if edited and self.fault != "apk" else b"old")
        driver.CLASS.parent.mkdir(parents=True, exist_ok=True)
        driver.CLASS.write_bytes(b"new" if edited and self.fault != "class" else b"old")
        return path

    def command(self, tool, *args):
        if tool == "git":
            return self.invoke(tool, *args)
        if tool == "axiom":
            self.assertEqual(args, ("--version",))
            return "axiom 0.17.0"
        self.assertEqual(tool, "tandoor")
        self.assertEqual(args, ("device-test", ":core-model", "--variant", "debug", "--assemble-only",
                                "--locked", "--offline", "--once", "--json"))
        self.assertTrue(Path.cwd().is_relative_to(self.scratch))
        edited = SOURCE.read_bytes() != self.saved
        self.builds.append(edited)
        if edited and self.fault == "lock":
            driver.LOCK.write_bytes(b"modified")
        if len(self.builds) == 3 and self.fault == "revert":
            edited = True
        return json.dumps(dict(ok=True, testApk=str(self.assemble(edited))))

    def probe(self, *args, packed_out):
        self.assertEqual(Path.cwd(), self.root)
        self.golden = packed_out
        packed_out.write_bytes(b"original")
        return self.floor, self.baseline

    def select(self, axiom, repo, golden, known):
        self.assertEqual(golden, self.golden)
        self.assertEqual(golden.read_bytes(), b"original")
        self.assertNotEqual((repo / SOURCE).read_bytes(), self.saved)
        self.assertEqual(known, self.known)
        return self.changed

    def check(self, failure=None):
        self.builds.clear()
        self.execute.reset_mock()
        with patch.object(snapshot, "probe_suite", side_effect=self.probe) as probe, \
                patch.object(snapshot, "select", side_effect=self.select) as select, \
                contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(driver.main(self.args), int(bool(failure)), err.getvalue())
        self.assertEqual(SOURCE.read_bytes(), self.saved)
        self.assertEqual(driver.LOCK.read_bytes(), b"original lock")
        self.assertEqual(list(self.scratch.iterdir()), [])
        if failure:
            self.assertEqual(err.getvalue(), f"Device control failed ({failure}). Keep the full run.\n")
            self.assertEqual(out.getvalue(), "")
        else:
            probe.assert_called_once()
            select.assert_called_once()
            self.assertEqual(self.builds, [False, True, False])
            self.assertEqual([call.kwargs["mutated"] for call in self.execute.call_args_list], [True, False])
            for call in self.execute.call_args_list:
                self.assertTrue(call.args[0].is_relative_to(self.scratch))
                self.assertEqual(call.args[1:], (self.known, FAILURES))
            self.assertEqual(json.loads(out.getvalue()), dict(tests=6, unchanged=0, selected=4,
                             newly_selected=4, expected_failures=4, executed=4, restored=4))

    def test_same_golden_and_reversible_edit(self):
        self.check()

    def test_checkout_guards(self):
        with patch.dict(os.environ, GITHUB_ACTIONS="false"):
            self.check("checkout")
        TEST.write_bytes(b"dirty")
        self.check("checkout")

    def test_require_new_usable_witnesses(self):
        one = next(iter(FAILURES))
        for group, failure in ((self.seen, "recording"), (self.always, "recording"),
                               (self.floor, "unchanged selection"), (self.baseline, "unchanged selection")):
            group.symmetric_difference_update({one})
            self.check(failure)
            group.symmetric_difference_update({one})
        for self.changed in (FAILURES - {one}, self.known, FAILURES | {"unknown"}):
            self.check("changed selection")
            self.execute.assert_not_called()

    def test_stale_outputs_and_lock_drift(self):
        for self.fault in ("class", "apk", "lock"):
            self.check("changed build")
            self.execute.assert_not_called()
        self.fault = "revert"
        self.check("restored build")

    def test_redact_execution_error(self):
        self.execute.side_effect = ValueError("PRIVATE")
        self.check("changed execution")
