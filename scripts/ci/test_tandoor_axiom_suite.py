"""Check complete Axiom replay against independent native worker receipts."""
import base64
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from scripts.ci import tandoor_axiom_control as control
from scripts.ci import tandoor_axiom_suite as suite


CLASS, METHOD = control.EXPECTED.split("#")
MODULE = ":core-model"
MESSAGE = "java.lang.AssertionError: expected:<1498.0> but was:<1499.0>"
OTHER = "private.ServerTest"
SLOW = "private case[1]"
SERVER = ":fake-frigate"
CAPTURE = {(MODULE, CLASS, METHOD), (MODULE, CLASS, "otherMethod"),
           (SERVER, OTHER, SLOW), (SERVER, OTHER, "sibling"), (SERVER, "private.Unrelated", "test")}


class Planning(unittest.TestCase):
    def test_scope_by_module_and_method(self):
        self.assertEqual(suite.plan(CAPTURE, set()), {})
        plan = suite.plan(CAPTURE, {control.EXPECTED, OTHER + "#" + SLOW})
        self.assertEqual(set(plan), {MODULE, SERVER})
        self.assertEqual(plan[MODULE], ([CLASS + "." + METHOD], {(CLASS, METHOD)}))
        self.assertEqual(plan[SERVER], ([OTHER], {(OTHER, SLOW), (OTHER, "sibling")}))
        complete = suite.plan(CAPTURE, {c + "#" + m for _, c, m in CAPTURE})
        for module in (MODULE, SERVER):
            self.assertEqual(complete[module], ([], {(c, m) for mod, c, m in CAPTURE if mod == module}))

    def test_large_selection_falls_back_to_complete_module(self):
        names = [f"selectedMethod{i}" for i in range(3132)]
        cases = CAPTURE | {(MODULE, CLASS, name) for name in names}
        ids = [CLASS + "#" + name for name in names]
        patterns, expected = suite.plan(cases, set(ids[:3]))[MODULE]
        self.assertEqual(patterns, [CLASS + "." + name for name in names[:3]])
        self.assertEqual(expected, {(CLASS, name) for name in names[:3]})
        patterns, expected = suite.plan(cases, set(ids))[MODULE]
        self.assertEqual(patterns, [])
        self.assertEqual(expected, {(c, m) for mod, c, m in cases if mod == MODULE})

    def test_no_pattern_injection(self):
        for name in ("*", "sibling[1]", "has spaces"):
            with self.subTest(name=name):
                cases = CAPTURE | {(SERVER, OTHER, name)}
                filters, expected = suite.plan(cases, {OTHER + "#" + name})[SERVER]
                self.assertEqual(filters, [OTHER])
                self.assertEqual(expected, {(OTHER, m) for m in (name, SLOW, "sibling")})

    def test_no_guessing_at_identities(self):
        for unknown in ("NotCaptured#test", OTHER + "#missing", OTHER + "#*", OTHER + "#private case",
                        "[engine:junit-jupiter]/[class:private.ServerTest]/[method:sibling()]"):
            with self.subTest(unknown=unknown), self.assertRaises(ValueError):
                suite.plan(CAPTURE, {control.EXPECTED, unknown})
        with self.assertRaises(ValueError):
            suite.plan(CAPTURE | {(SERVER, CLASS, METHOD)}, {control.EXPECTED})


class Worker(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="host-inventory.")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "native"
        self.folder = self.root / "build/classes/tandoor/debug/core-model@test/results"
        self.folder.mkdir(parents=True)
        self.xml = self.folder / f"TEST-{CLASS}.xml"
        self.methods = [METHOD]
        self.fail = False
        self.status = None
        self.write = True
        self.modify = lambda report, xml: None

    def worker(self, args, **kwargs):
        self.assertEqual(args[:3], ["tandoor", "test", MODULE])
        for flag in ("--locked", "--again", "--once", "--variant", "--json"):
            self.assertIn(flag, args)
        self.assertEqual(args[args.index("--variant") + 1], "debug")
        self.assertEqual([args[i + 1] for i, arg in enumerate(args) if arg == "--only"], [CLASS + "." + METHOD])
        self.assertTrue(kwargs["capture_output"])
        self.assertFalse(self.xml.exists())
        xml = ET.Element("testsuite", name=CLASS, errors="0", skipped="0", tests=str(len(self.methods)))
        failures = []
        for name in self.methods:
            case = ET.SubElement(xml, "testcase", classname=CLASS, name=name)
            if self.fail:
                trace = f"{MESSAGE}\n at {CLASS}.{name}(ClipRangeTest.kt:17)"
                ET.SubElement(case, "failure", type="java.lang.AssertionError", message=MESSAGE).text = trace
                failures.append(dict(module=MODULE, name=name, message=MESSAGE, trace=trace, **{"class": CLASS}))
        xml.set("failures", str(len(failures)))
        ET.SubElement(xml, "system-out").text = "private output"
        counts = dict(passed=len(self.methods) - len(failures), failed=len(failures), skipped=0)
        module = dict(module=MODULE, same=False, xml=str(self.folder), **counts)
        report = dict(ok=not failures, modules=[module], broken=[], failures=failures, **counts)
        self.modify(report, xml)
        if self.write:
            self.folder.mkdir(parents=True, exist_ok=True)
            ET.ElementTree(xml).write(self.xml)
        status = int(self.fail) if self.status is None else self.status
        return subprocess.CompletedProcess(args, status, json.dumps(report), "private worker diagnostics")

    def replay(self):
        with patch.object(subprocess, "run", side_effect=self.worker):
            return suite.run(self.root, MODULE, [CLASS + "." + METHOD], {(CLASS, METHOD)})

    def test_success_then_stale(self):
        self.assertEqual(self.replay(), {})
        self.write = False
        with self.assertRaises((OSError, ValueError)):
            self.replay()

    def test_requested_filter_is_no_receipt(self):
        for methods in ([], [METHOD, METHOD], ["otherMethod"], [METHOD, "otherMethod"]):
            with self.subTest(methods=methods), self.assertRaises(ValueError):
                self.methods = methods
                self.replay()

    def test_consistent_reports_only(self):
        for change in (lambda r, x: r.update(ok=False), lambda r, x: r.update(passed=True),
                       lambda r, x: r.update(broken=["private"]), lambda r, x: r["modules"].extend(r["modules"]),
                       lambda r, x: r["modules"][0].update(same=True),
                       lambda r, x: r["modules"][0].update(module=SERVER),
                       lambda r, x: r["modules"][0].update(xml=str(self.folder.parent / "capture-results")),
                       lambda r, x: r["modules"][0].update(passed=0),
                       lambda r, x: x.set("skipped", "1"), lambda r, x: x.set("tests", "2"),
                       lambda r, x: ET.SubElement(x[0], "skipped"), lambda r, x: x[0].set("status", "disabled"),
                       lambda r, x: x[0].set("classname", OTHER)):
            with self.subTest(line=change.__code__.co_firstlineno), self.assertRaises((OSError, ValueError)):
                self.modify = change
                self.replay()

    def test_assertion_requires_matching_json_xml_and_status(self):
        self.fail = True
        self.assertEqual(self.replay(), {(CLASS, METHOD): MESSAGE})
        for change in (lambda r, x: r["failures"][0].update(trace="private"),
                       lambda r, x: r["failures"][0].update(module=SERVER),
                       lambda r, x: x[0][0].set("type", "java.lang.RuntimeException"),
                       lambda r, x: r.update(failures=[])):
            with self.subTest(line=change.__code__.co_firstlineno), self.assertRaises(ValueError):
                self.modify = change
                self.replay()
        self.modify = lambda r, x: None
        self.status = 0
        with self.assertRaises(ValueError):
            self.replay()


class Replay(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="host-inventory.")
        self.addCleanup(temp.cleanup)
        self.scratch = Path(temp.name).resolve()
        self.root = self.scratch / "native"
        self.root.mkdir()
        self.unrelated = OTHER + "#" + SLOW
        self.select("unchanged", [self.unrelated])
        self.select("edited", [self.unrelated, control.EXPECTED])
        self.calls = []
        self.full = {METHOD: MESSAGE}
        self.failures = {("edited", MODULE): {(CLASS, METHOD): MESSAGE}}

    def select(self, phase, ids):
        (self.scratch / f"{phase}.txt").write_text("".join(i + "\n" for i in ids))
        header = "tasks\treason\tlane\tselected\thistorical_us\n"
        row = f"private task\tcode-change\tfast\t{len(ids)}\t0\n" if ids else ""
        (self.scratch / f"{phase}.reasons.tsv").write_text(header + row)

    def invoke(self, phase, status=0):
        def replay(root, module, patterns, expected):
            self.assertEqual(root, self.root)
            self.calls.append((phase, module, frozenset(expected)))
            return self.failures.get((phase, module), {})

        log = StringIO()
        with patch.object(Path, "cwd", return_value=self.root), \
                patch.dict(os.environ, TANDOOR_OUT=str(self.root / "build/classes/tandoor")), \
                patch.object(suite, "inventory", return_value=CAPTURE), \
                patch.object(suite, "verify_source"), patch.object(suite.execution, "run", return_value=self.full), \
                patch.object(suite, "run", side_effect=replay), redirect_stderr(log), redirect_stdout(log):
            result = suite.main([phase, str(self.scratch)])
        for sensitive in ("private", CLASS, MESSAGE, str(self.root)):
            self.assertNotIn(sensitive, log.getvalue())
        self.assertEqual(result, status, log.getvalue())
        return log.getvalue()

    def test_every_selection_and_conservative_extras(self):
        self.assertIn("selected=1 executed=2 extras=1 failed=0", self.invoke("unchanged"))
        self.assertIn("selected=2 executed=3 extras=1 failed=1", self.invoke("edited"))
        self.assertIn("selected=2 executed=3 extras=1 failed=0", self.invoke("clean"))
        sibling = frozenset({(OTHER, SLOW), (OTHER, "sibling")})
        expected = [(phase, SERVER, sibling) for phase in ("unchanged", "edited", "clean")]
        expected += [(phase, MODULE, frozenset({(CLASS, METHOD)})) for phase in ("edited", "clean")]
        self.assertCountEqual(self.calls, expected)

    def test_empty_selection_runs_nothing(self):
        self.select("unchanged", [])
        self.assertIn("executed=0", self.invoke("unchanged"))
        self.assertFalse(self.calls)

    def test_reject_unverifiable_or_duplicate_selection(self):
        for ids in ([self.unrelated] * 2, ["private.Unknown#missing"], ["private"], ["[engine:private]"]):
            with self.subTest(ids=ids):
                self.select("unchanged", ids)
                self.invoke("unchanged", 1)
        self.assertFalse(self.calls)

    def test_wrong_assertion_even_if_full_class_agrees(self):
        self.invoke("unchanged")
        self.full[METHOD] = "private failure"
        self.failures["edited", MODULE][CLASS, METHOD] = self.full[METHOD]
        self.invoke("edited", 1)

    def test_missing_edited_failure(self):
        self.invoke("unchanged")
        self.failures.clear()
        self.invoke("edited", 1)

    def test_unselected_control_failure(self):
        self.invoke("unchanged")
        self.full["otherMethod"] = "private failure"
        self.invoke("edited", 1)

    def test_extra_failure_in_unrelated_module(self):
        self.invoke("unchanged")
        self.failures["edited", SERVER] = {(OTHER, "sibling"): "private failure"}
        self.invoke("edited", 1)

    def test_missing_or_stale_receipt(self):
        self.invoke("edited", 1)
        self.invoke("unchanged")
        self.select("unchanged", [])
        self.invoke("edited", 1)
        self.assertFalse(any(phase == "edited" for phase, _, _ in self.calls))

    def test_clean_must_pass(self):
        self.invoke("unchanged")
        self.invoke("edited")
        self.failures["clean", MODULE] = {(CLASS, METHOD): MESSAGE}
        self.invoke("clean", 1)

    def test_selection_cannot_change_before_clean_replay(self):
        self.invoke("unchanged")
        self.invoke("edited")
        self.select("edited", [self.unrelated, control.EXPECTED, OTHER + "#sibling"])
        self.invoke("clean", 1)


class Capture(unittest.TestCase):
    def test_replay_reads_only_verified_capture_results(self):
        with tempfile.TemporaryDirectory(prefix="host-inventory.") as temp:
            scratch = Path(temp).resolve()
            root = scratch / "native"
            manifest = scratch / "capture/classpaths.tsv"
            manifest.parent.mkdir()
            sha = "a" * 40
            lock = b"[compile :core-model@test debug release]\n[compile :fake-frigate@test]\n"
            rows, modules = [], []
            for module, cls, name, task in ((MODULE, CLASS, METHOD, "testAndroidHostTest"),
                                            (SERVER, OTHER, SLOW, "test")):
                project = root / module[1:]
                project.mkdir(parents=True)
                out = root / "build/classes/tandoor/debug" / (module[1:] + "@test")
                classes = out / "kotlin"
                bytecode = classes / (cls.replace(".", "/") + ".class")
                bytecode.parent.mkdir(parents=True)
                bytecode.touch()
                xml = ET.Element("testsuite", name=cls, tests="1", errors="0", failures="0", skipped="0")
                ET.SubElement(xml, "testcase", classname=cls, name=name)
                folder = out / "capture-results"
                folder.mkdir()
                path = folder / f"TEST-{cls}.xml"
                ET.ElementTree(xml).write(path)
                (out / "results").mkdir()
                (out / "results" / path.name).write_text("<private")
                modules.append(dict(module=module, xml=str(folder), same=False, passed=1, failed=0, skipped=0))
                launch = (f"workingDir={project}\njavaExecutable=/bin/java\ntmpDir={out}/tmp\n"
                          f"testClassesDir={classes}\ntestFramework=junit4\nforkEvery=0")
                rows.append("\t".join([module, task, str(project), str(classes), "", "1g",
                                       base64.b64encode(launch.encode()).decode()]))
            manifest.write_text("\n".join(rows))
            (root / "tandoor.lock").write_bytes(lock)
            report = dict(ok=True, passed=2, failed=0, skipped=0, modules=modules, broken=[], failures=[])
            (scratch / "host.json").write_text(json.dumps(report))
            reference = suite.capture.parity.collect(root, sha, scratch / "host.json", native_capture=True)
            (scratch / "reference.json").write_text(json.dumps(reference))
            with patch.dict(os.environ, sha=sha), patch.object(subprocess, "check_output",
                                                               side_effect=[sha.encode(), lock] * 3):
                self.assertEqual(suite.inventory(scratch), {(MODULE, CLASS, METHOD), (SERVER, OTHER, SLOW)})
                platform = base64.b64encode(launch.replace("junit4", "platform").encode()).decode()
                manifest.write_text(manifest.read_text().replace(base64.b64encode(launch.encode()).decode(), platform))
                with self.assertRaises(ValueError):
                    suite.inventory(scratch)
                manifest.write_text("\n".join(rows))
                path.write_text(path.read_text().replace(SLOW, "swapped"))
                with self.assertRaises(ValueError):
                    suite.inventory(scratch)
