from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.ci import tandoor_host_parity as parity


SHA = "1" * 40
CASE = '<testcase classname="PrivateClass" name="private test[1]"/>'
XML = ('<testsuite name="PrivateClass" tests="2" failures="0" skipped="0" errors="0">'
       '<properties/>' + CASE * 2 + '<system-out>private log</system-out></testsuite>')


class HostParity(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.host = self.root / "host.json"
        modules = []
        lock = []
        for name in ("shared", "features/home", "fake-frigate"):
            module = Path(name).name
            server = name == "fake-frigate"
            variant = "" if server else " debug release"
            lock.append(f"[compile :{module}@test{variant}]")
            task = "test" if server else "testAndroidHostTest"
            native = Path(".tandoor/debug") / (module + "@test") / "results"
            for folder in (self.root / name / "build/test-results" / task, self.root / native):
                folder.mkdir(parents=True)
                (folder / "TEST-PrivateClass.xml").write_text(XML)
            modules.append(dict(module=":" + module, xml=str(native), same=False, passed=2, failed=0, skipped=0))
        (self.root / "tandoor.lock").write_text("\n".join(lock))
        self.report = dict(ok=True, passed=6, failed=0, skipped=0, modules=modules)
        self.host.write_text(json.dumps(self.report))
        self.xml = self.root / "features/home/build/test-results/testAndroidHostTest/TEST-PrivateClass.xml"

    def native(self):
        return parity.collect(self.root, "native", SHA, self.host)

    def reference(self, plan="full"):
        return parity.collect(self.root, plan, SHA)

    def test_full_fallback_and_capture_preserve_repeated_cases(self):
        actual = self.native()
        self.assertEqual(sorted(actual["cases"].values()), [2, 2, 2])
        self.assertNotIn("private", json.dumps(actual).lower())
        for plan in ("full", "capture"):
            self.assertEqual(parity.compare(actual, self.reference(plan), SHA), (0, 0))

    def test_unlocked_module_can_only_be_empty(self):
        folder = self.root / "app/build/test-results/testAndroidHostTest"
        folder.mkdir(parents=True)
        self.assertEqual(self.reference()["passed"], 6)
        (folder / "TEST-A.xml").write_text(XML)
        with self.assertRaises(ValueError):
            self.reference()

    def test_equal_totals_different_cases(self):
        for field in ("PrivateClass", "private test", "[1]"):
            self.xml.write_text(XML.replace(field, "other", 2))
            self.assertEqual(parity.compare(self.native(), self.reference(), SHA), (1, 1) if field == "PrivateClass" else (2, 2))

    def test_selected_ids_cannot_prove_executions_even_for_empty_selection(self):
        (self.root / ".axiom").mkdir()
        for selection in ("", "PrivateClass#test"):
            (self.root / ".axiom/selected.txt").write_text(selection)
            with self.assertRaises(ValueError):
                self.reference("select")

    def test_missing_duplicate_or_redirected_reports(self):
        duplicate = self.xml.with_name("TEST-duplicate.xml")
        duplicate.write_text(XML)
        with self.assertRaises(ValueError):
            self.reference()
        duplicate.unlink()
        self.xml.unlink()
        with self.assertRaises(ValueError):
            self.reference()
        self.xml.symlink_to(self.root / "shared/build/test-results/testAndroidHostTest" / self.xml.name)
        with self.assertRaises(ValueError):
            self.reference()

    def test_incomplete_or_unsuccessful(self):
        for broken in (XML.replace('tests="2"', 'tests="1"'), XML.replace('skipped="0"', 'skipped="1"'),
                       XML.replace("<testsuite ", '<testsuite disabled="1" '), XML.replace('name="private test[1]"', ''),
                       *(XML.replace(CASE, CASE[:-2] + f"><{tag}/></testcase>") for tag in ("failure", "error", "skipped"))):
            self.xml.write_text(broken)
            with self.assertRaises(ValueError):
                self.reference()

    def test_stale_native_or_missing_module(self):
        self.report["modules"][0]["same"] = True
        self.host.write_text(json.dumps(self.report))
        with self.assertRaises(ValueError):
            self.native()
        self.xml.parent.rename(self.xml.parent.with_name("other"))
        with self.assertRaises(ValueError):
            self.reference()

    def test_mismatched_sha_or_malformed_artifact(self):
        reference = self.reference()
        for update in (dict(sha="2" * 40), dict(plan="native"), dict(plan="select"),
                       dict(cases={}), dict(passed=7), dict(cases={"bad": 6}),
                       dict(cases={"a" * 64: True}, passed=1)):
            with self.assertRaises(ValueError):
                parity.compare(self.native(), dict(reference, **update), SHA)
        self.host.write_text('{"cases": {}, "cases": {}}')
        with self.assertRaises(ValueError):
            parity.read_json(self.host)

    def test_compare_requires_the_requested_reference_plan(self):
        native, reference = self.root / "native.json", self.root / "reference.json"
        native.write_text(json.dumps(self.native()))
        command = ["compare", "--sha", SHA, "--native", str(native), "--reference", str(reference)]
        for plan in ("full", "capture"):
            with self.subTest(plan=plan), redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                reference.write_text(json.dumps(self.reference(plan)))
                self.assertEqual(parity.main(command), 0)
                self.assertEqual(parity.main(command + ["--plan", "full"]), int(plan != "full"))
                self.assertEqual(parity.main(command + ["--plan", "capture"]), int(plan != "capture"))

    def test_command_and_private_diagnostics(self):
        output = StringIO()
        with patch.object(Path, "cwd", return_value=self.root), redirect_stdout(output), redirect_stderr(output):
            def export(plan, *extra):
                return parity.main(["export", "--sha", SHA, "--plan", plan, "--out", str(self.root / plan), *extra])

            with patch.object(parity.subprocess, "check_output", return_value="2" * 40):
                self.assertEqual(export("full"), 1)
            with patch.object(parity.subprocess, "check_output", return_value=SHA):
                self.assertEqual(export("full"), 0)
                self.assertEqual(export("native", "--host", str(self.host)), 0)
                self.assertEqual(export("full"), 1)
                self.xml.write_text("private data")
                self.assertEqual(export("capture"), 1)
            self.assertEqual(parity.main(["compare", "--sha", SHA, "--native", str(self.root / "native"),
                                          "--reference", str(self.root / "full")]), 0)
        self.assertNotIn("private", output.getvalue().lower())
