from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from scripts.ci import tandoor_axiom_control as control
from scripts.ci import tandoor_axiom_execution as execution


class Execution(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="host-inventory.")
        self.addCleanup(temp.cleanup)
        self.scratch = Path(temp.name).resolve()
        self.root = self.scratch / "native"
        for path in (control.SOURCE, control.TEST):
            (self.root / path).parent.mkdir(parents=True)
            (self.root / path).write_bytes(path.read_bytes())
        self.source = self.root / control.SOURCE
        self.clean = self.source.read_bytes()
        control.edit(self.root)
        self.methods = re.findall(r"@Test\s+fun (\w+)\(\)", control.TEST.read_text())
        self.selected = self.methods[:6]
        self.selection = self.scratch / "edited.txt"
        self.selection.write_text("Other#test\n" + "".join(f"{execution.CLASS}#{m}\n" for m in self.selected))
        self.output = self.root / "build/classes/tandoor"
        self.folder = self.output / "debug/core-model@test/results"
        self.calls = []
        self.probes = []
        self.ignore_probe = False
        self.modify = lambda report, suite: None
        self.status = None
        self.write_xml = True

    def fake_run(self, args, **kwargs):
        self.assertEqual(args[:3], ["tandoor", "test", ":core-model"])
        self.assertIn("--again", args)
        self.assertTrue(kwargs["capture_output"])
        edited = self.source.read_bytes() != self.clean
        filters = [args[i + 1] for i, flag in enumerate(args) if flag == "--only"]
        full = filters == [execution.CLASS]
        methods = self.methods if full else self.selected
        if self.selected == self.methods and filters == [f"{execution.CLASS}.{execution.EXPECTED}"]:
            self.probes.append(edited)
            if not self.ignore_probe:
                methods = [execution.EXPECTED]
        elif not full:
            self.assertEqual(filters, sorted(f"{execution.CLASS}.{m}" for m in self.selected))
        self.calls.append((edited, full))
        suite = ET.Element("testsuite", name=execution.CLASS, tests=str(len(methods)), errors="0", skipped="0")
        failures = []
        for name in methods:
            case = ET.SubElement(suite, "testcase", classname=execution.CLASS, name=name)
            if edited and name in self.methods[:4]:
                message = "java.lang.AssertionError: expected:<1498.0> but was:<1499.0>"
                trace = f"{message}\n at {execution.CLASS}.{name}(ClipRangeTest.kt:17)"
                ET.SubElement(case, "failure", type="java.lang.AssertionError", message=message).text = trace
                failures.append({"module": ":core-model", "class": execution.CLASS, "name": name,
                                 "message": message, "trace": trace})
        suite.set("failures", str(len(failures)))
        counts = dict(passed=len(methods) - len(failures), failed=len(failures), skipped=0)
        module = dict(module=":core-model", xml=str(self.folder), same=False, **counts)
        report = dict(ok=not failures, failures=failures, modules=[module], broken=[], **counts)
        self.modify(report, suite)
        self.assertFalse(self.folder.exists())
        if self.write_xml:
            self.folder.mkdir(parents=True)
            ET.ElementTree(suite).write(self.folder / f"TEST-{execution.CLASS}.xml")
        code = int(bool(failures)) if self.status is None else self.status
        return subprocess.CompletedProcess(args, code, json.dumps(report), "private diagnostics")

    def invoke(self, expected=1):
        output = StringIO()
        with patch.object(Path, "cwd", return_value=self.root), \
                patch.dict(os.environ, TANDOOR_OUT=str(self.output)), \
                patch.object(subprocess, "check_output", return_value=self.clean), \
                patch.object(subprocess, "run", side_effect=self.fake_run), \
                redirect_stderr(output), redirect_stdout(output):
            self.assertEqual(execution.main([str(self.scratch)]), expected)
        self.assertNotIn("private", output.getvalue())
        self.assertNotIn(execution.CLASS, output.getvalue())
        self.assertNotIn(str(self.root), output.getvalue())

    def test_replay_then_restore(self):
        self.invoke(0)
        self.assertEqual(self.calls, [(True, True), (True, False), (False, True), (False, False)])
        self.assertEqual(self.source.read_bytes(), self.clean)

    def test_unexpected_source_preserved(self):
        self.source.write_bytes(b"another edit")
        self.invoke()
        self.assertEqual(self.source.read_bytes(), b"another edit")
        self.assertFalse(self.calls)

    def test_missing_failure(self):
        self.selection.write_text(control.EXPECTED + "\n")
        self.invoke()
        self.assertEqual(self.calls, [(True, True)])
        self.assertEqual(self.source.read_bytes(), self.clean)

    def select_full_class(self):
        self.selected = self.methods
        self.selection.write_text("".join(f"{execution.CLASS}#{name}\n" for name in self.methods))

    def test_full_selection_replays_every_method_and_probes_filtering(self):
        self.select_full_class()
        self.invoke(0)
        self.assertEqual(self.probes, [True, False])
        self.assertEqual(self.calls, [(True, True), (True, False), (True, False),
                                      (False, True), (False, False), (False, False)])
        self.assertEqual(self.source.read_bytes(), self.clean)

    def test_full_selection_rejects_class_fallback_on_subset_probe(self):
        self.select_full_class()
        self.ignore_probe = True
        self.invoke()
        self.assertEqual(self.probes, [True])
        self.assertEqual(self.source.read_bytes(), self.clean)

    def test_unique_selection_ids(self):
        valid = ["pkg.Outer$Nested#has spaces[0]", "[engine:junit-jupiter]/[class:test.C]/[method:a()]"]
        self.selection.write_text("\n".join(valid))
        self.assertEqual(control.read_ids(self.selection), set(valid))
        for text in ("[engine:", "[engine:test]", "[engine:test]/[class:]", "a#b#c",
                     "Name# ", "#name", "a..b#c", "Name#test\nName#test", "Name#test\n\n"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.selection.write_text(text)
                control.read_ids(self.selection)

    def test_bad_selections(self):
        for text in ("", "Other#test", control.EXPECTED + "\n" + control.EXPECTED,
                     control.EXPECTED + "\n" + execution.CLASS + "#*",
                     control.EXPECTED + "\n[engine:test]/[class:" + execution.CLASS + "]"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.selection.write_text(text)
                execution.selected_methods(self.selection, self.methods)

    def test_infrastructure_and_bad_evidence(self):
        for change in (
            lambda r, s: r.update(broken=["private error"]),
            lambda r, s: r.update(skipped=False),
            lambda r, s: r["modules"][0].update(same=True),
            lambda r, s: r["failures"][0].update(name="private"),
            lambda r, s: s[0][0].set("type", "java.lang.IllegalStateException"),
            lambda r, s: s[0].set("name", self.methods[1]),
            lambda r, s: s.remove(s[0]),
            lambda r, s: ET.SubElement(s[-1], "skipped"),
            lambda r, s: s.set("errors", "1"),
        ):
            with self.subTest(change=change):
                self.modify = change
                self.invoke()
                self.assertEqual(self.source.read_bytes(), self.clean)
                control.edit(self.root)

    def test_different_selected_assertion(self):
        def change(report, suite):
            if len(self.calls) == 2:
                message = "java.lang.AssertionError: different"
                report["failures"][1]["message"] = message
                suite[1][0].set("message", message)
        self.modify = change
        self.invoke()
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.source.read_bytes(), self.clean)

    def test_no_reuse_even_when_json_matches(self):
        self.fake_run(["tandoor", "test", ":core-model", "--again", "--only", execution.CLASS],
                      capture_output=True)
        self.write_xml = False
        self.invoke()
        self.assertFalse(self.folder.exists())

    def test_worker_crash(self):
        self.status = -9
        self.invoke()
        self.assertEqual(self.source.read_bytes(), self.clean)
