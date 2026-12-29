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
            native = Path(".tandoor/debug") / (module + "@test") / "results"
            (self.root / native).mkdir(parents=True)
            (self.root / native / "TEST-PrivateClass.xml").write_text(XML)
            modules.append(dict(module=":" + module, xml=str(native), same=False, passed=2, failed=0, skipped=0))
        (self.root / "tandoor.lock").write_text("\n".join(lock))
        self.report = dict(ok=True, passed=6, failed=0, skipped=0, modules=modules)
        self.host.write_text(json.dumps(self.report))
        self.xml = self.root / ".tandoor/debug/home@test/results/TEST-PrivateClass.xml"

    def collect(self):
        return parity.collect(self.root, SHA, self.host)

    def test_preserves_repeated_cases(self):
        actual = self.collect()
        self.assertEqual(sorted(actual["cases"].values()), [2, 2, 2])
        self.assertNotIn("private", json.dumps(actual).lower())
        self.assertEqual(parity.compare(actual, self.collect(), SHA), (0, 0))

    def test_equal_totals_different_cases(self):
        reference = self.collect()
        for field in ("PrivateClass", "private test", "[1]"):
            self.xml.write_text(XML.replace(field, "other", 2))
            self.assertEqual(parity.compare(self.collect(), reference, SHA), (1, 1) if field == "PrivateClass" else (2, 2))

    def test_missing_duplicate_or_redirected_reports(self):
        duplicate = self.xml.with_name("TEST-duplicate.xml")
        duplicate.write_text(XML)
        with self.assertRaises(ValueError):
            self.collect()
        duplicate.unlink()
        self.xml.unlink()
        with self.assertRaises(ValueError):
            self.collect()
        self.xml.symlink_to(self.root / ".tandoor/debug/shared@test/results" / self.xml.name)
        with self.assertRaises(ValueError):
            self.collect()

    def test_incomplete_or_unsuccessful(self):
        for broken in (XML.replace('tests="2"', 'tests="1"'), XML.replace('skipped="0"', 'skipped="1"'),
                       XML.replace("<testsuite ", '<testsuite disabled="1" '), XML.replace('name="private test[1]"', ''),
                       *(XML.replace(CASE, CASE[:-2] + f"><{tag}/></testcase>") for tag in ("failure", "error", "skipped"))):
            self.xml.write_text(broken)
            with self.assertRaises(ValueError):
                self.collect()

    def test_stale_native_or_missing_module(self):
        self.report["modules"][0]["same"] = True
        self.host.write_text(json.dumps(self.report))
        with self.assertRaises(ValueError):
            self.collect()
        self.report["modules"][0]["same"] = False
        self.host.write_text(json.dumps(self.report))
        self.collect()
        self.xml.parent.rename(self.xml.parent.with_name("other"))
        with self.assertRaises((OSError, ValueError)):
            self.collect()

    def test_mismatched_sha_or_malformed_artifact(self):
        reference = self.collect()
        for update in (dict(sha="2" * 40), dict(plan="native"), dict(cases={}), dict(passed=7), dict(cases={"bad": 6}),
                       dict(cases={"a" * 64: True}, passed=1)):
            with self.assertRaises(ValueError):
                parity.compare(self.collect(), dict(reference, **update), SHA)
        self.host.write_text('{"cases": {}, "cases": {}}')
        with self.assertRaises(ValueError):
            parity.read_json(self.host)

    def test_command_and_private_diagnostics(self):
        output = StringIO()
        with patch.object(Path, "cwd", return_value=self.root), redirect_stdout(output), redirect_stderr(output):
            def export(sha):
                with patch.object(parity.subprocess, "check_output", return_value=sha):
                    return parity.main(["--sha", SHA, "--host", str(self.host), "--out", str(self.root / "out")])

            self.assertEqual(export("2" * 40), 1)
            self.assertEqual(export(SHA), 0)
            self.assertEqual(json.loads((self.root / "out").read_text()), self.collect())
            self.assertEqual(export(SHA), 1)
            (self.root / "out").unlink()
            self.xml.write_text("private data")
            self.assertEqual(export(SHA), 1)
            self.assertFalse((self.root / "out").exists())
        self.assertNotIn("private", output.getvalue().lower())
