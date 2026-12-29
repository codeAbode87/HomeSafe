"""Mock the Docker boundary, including incomplete output after a crash."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from scripts.ci import tandoor_device_execution as execution

CLASS = execution.CONTROL_CLASS
FULL = execution.FAILURES | {CLASS + "#other" + str(i) for i in range(5)}
SELECTED = execution.FAILURES | {"other.Test#pass"}
KNOWN = FULL | SELECTED


def report(cases, failed):
    suite = ET.Element("testsuite", name="apksim", tests=str(len(cases)), failures=str(len(failed)), skipped="0")
    for key in sorted(cases):
        cls, method = key.split("#")
        case = ET.SubElement(suite, "testcase", classname=cls, name=method)
        if key in failed:
            expected, actual = execution.ASSERTIONS[key]
            message = f"java.lang.AssertionError: expected:<{expected}> but was:<{actual}>"
            ET.SubElement(case, "failure", message=message).text = message
    return suite


class ExecutionTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.apk = Path(directory.name).resolve() / "control.apk"
        self.apk.write_bytes(b"apk")
        self.outputs = []
        self.failed = execution.FAILURES
        self.status = 1
        self.change = lambda suite, full: None
        mock = patch.object(subprocess, "run", side_effect=self.docker)
        self.run_mock = mock.start()
        self.addCleanup(mock.stop)

    def docker(self, command, **kwargs):
        self.assertEqual(command[:5], ["docker", "run", "--rm", "--pull=never", "--network=none"])
        self.assertIn(f"{self.apk}:/work/test.apk:ro", command)
        self.assertEqual(command[command.index("--entrypoint")+1:command.index("-e")], [
            "instrument.py", "ghcr.io/aglose/apksim:0.104.0", "/work/test.apk", "/work/test.apk", "--xml", "/results/suite.xml"])
        self.assertEqual(command[-5:-3], ["-e", "class"])
        self.assertEqual(command[-2:], ["--", "--headless"])
        self.assertEqual(set(kwargs["env"]), {"PATH", "HOME"})
        self.assertEqual(kwargs["stdout"], subprocess.DEVNULL)
        self.assertEqual(kwargs["stderr"], subprocess.DEVNULL)
        self.assertGreater(kwargs["timeout"], 0)
        out, = [Path(arg.removesuffix(":/results")) for arg in command if arg.endswith(":/results")]
        self.assertFalse(any(out.iterdir()))
        self.outputs.append(out)
        full = command[-3] == CLASS
        if not full:
            self.assertEqual(command[-3], ",".join(sorted(SELECTED)))
        suite = report(FULL if full else SELECTED, self.failed)
        self.change(suite, full)
        ET.ElementTree(suite).write(out / "suite.xml")
        return subprocess.CompletedProcess(command, self.status)

    def test_changed_then_reverted(self):
        for mutated in (True, False):
            if not mutated:
                self.failed, self.status = set(), 0
            self.assertEqual(execution.execute(self.apk, KNOWN, SELECTED, mutated=mutated), len(SELECTED))
        self.assertEqual(len(set(self.outputs)), 4)
        self.assertFalse(any(out.exists() for out in self.outputs))
        self.assertEqual([call.args[0][-3] for call in self.run_mock.call_args_list],
                         [",".join(sorted(SELECTED)), CLASS] * 2)

    def test_invalid_selection(self):
        for selected in (KNOWN, SELECTED - {execution.EXPECTED}, SELECTED | {"absent.Test#test"}):
            with self.assertRaises(ValueError):
                execution.execute(self.apk, KNOWN, selected, mutated=True)
        with self.assertRaises(ValueError):
            execution.execute(self.apk, KNOWN | {"bad.Test#a,b"}, SELECTED | {"bad.Test#a,b"}, mutated=True)
        self.run_mock.assert_not_called()

    def test_bad_reports(self):
        def duplicate(suite, full):
            suite.append(suite.findall("testcase")[-1])
            suite.set("tests", str(len(suite)))

        def retry(suite, full):
            props = ET.SubElement(suite.find("testcase"), "properties")
            ET.SubElement(props, "property", name="apksim.retried", value="1")
            ET.SubElement(props, "property", name="apksim.shared_failure", value="flaky")

        for self.change in (
            duplicate, retry,
            lambda s, full: s.find("testcase").set("name", "unknown"),
            lambda s, full: s.find("testcase").set("classname", "(run)"),
            lambda s, full: s.find("testcase/failure").set("message", "timed out after 1 s"),
            lambda s, full: ET.SubElement(s.find("testcase"), "skipped"),
            lambda s, full: s.remove(s.find("testcase")) if full else None,
        ):
            with self.subTest(change=self.change), self.assertRaises(ValueError):
                execution.execute(self.apk, KNOWN, SELECTED, mutated=True)

    def test_wrong_exit_or_failure_set(self):
        for self.status in (0, 125, -9):
            with self.assertRaises(ValueError):
                execution.execute(self.apk, KNOWN, SELECTED, mutated=True)
        self.status = 1
        self.failed = execution.FAILURES - {execution.EXPECTED}
        with self.assertRaises(ValueError):
            execution.execute(self.apk, KNOWN, SELECTED, mutated=True)

    def test_timeout_removes_container(self):
        self.run_mock.side_effect = [subprocess.TimeoutExpired("docker", 120), None]
        with self.assertRaises(ValueError):
            execution.execute(self.apk, KNOWN, SELECTED, mutated=True)
        run, cleanup = self.run_mock.call_args_list
        command = run.args[0]
        self.assertEqual(cleanup.args[0], ["docker", "rm", "-f", command[command.index("--name") + 1]])
