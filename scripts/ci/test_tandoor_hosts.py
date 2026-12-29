from pathlib import Path
import tempfile
import unittest

from scripts.ci.tandoor_hosts import verify


class HostCoverage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "tandoor.lock").write_text("[compile :shared@test debug release]\n[compile :fake-frigate@test]\n")
        modules = []
        for name in ("shared", "fake-frigate"):
            folder = self.root / ".tandoor/debug" / (name + "@test") / "results"
            folder.mkdir(parents=True)
            case = '<testcase classname="Example" name="parameterized"/>'
            (folder / "TEST-A.xml").write_text(
                '<testsuite tests="2" errors="0" failures="0" skipped="0">' + case * 2 + '</testsuite>'
            )
            modules.append(dict(module=":" + name, xml=str(folder), same=False, passed=2, failed=0, skipped=0))
        self.report = dict(ok=True, modules=modules, passed=4, failed=0, skipped=0)

    def test_repeated_cases(self):
        self.assertEqual(verify(self.root, self.report), 4)

    def test_missing_module_with_consistent_totals(self):
        self.report["modules"].pop()
        self.report["passed"] = 2
        with self.assertRaisesRegex(ValueError, "Missing host results"):
            verify(self.root, self.report)

    def test_new_source_outside_lock(self):
        folder = self.root / "features/new"
        src = folder / "src/commonTest/kotlin"
        src.mkdir(parents=True)
        (src / "Example.kt").touch()
        model = folder / "tandoor.xdl"
        model.write_text("kmpLibrary {\n  android {\n    deviceTest true\n  }\n}\n")
        self.assertEqual(verify(self.root, self.report), 4)
        model.write_text("kmpLibrary {\n  android {\n    hostTest true\n  }\n}\n")
        with self.assertRaisesRegex(ValueError, "Missing locked.*:new"):
            verify(self.root, self.report)

    def test_stale_duplicate_swapped_or_inconsistent(self):
        first, second = self.report["modules"]
        for change in (dict(same=True), dict(module=first["module"]), dict(xml=first["xml"]),
                       dict(passed=1), dict(skipped=1), dict(failed=1)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                verify(self.root, dict(self.report, modules=[first, dict(second, **change)]))

    def test_embedded_failure(self):
        path = Path(self.report["modules"][0]["xml"]) / "TEST-A.xml"
        path.write_text(path.read_text().replace('/>', '><failure/></testcase>'))
        with self.assertRaisesRegex(ValueError, "Invalid test result"):
            verify(self.root, self.report)
