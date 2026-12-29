import contextlib
import io
import json
import os
import shutil
from pathlib import Path
import time
import unittest
from unittest.mock import patch

from scripts.ci import tandoor_device_snapshot as probe
from scripts.ci import test_tandoor_device_parity as parity
from scripts.ci import test_tandoor_device_stage as staging


def witness(test, **overrides):
    row = dict(test=test, passed=True, sealed=True, capture_v=5, atoms=["M:demo/Shared#value()I"])
    return json.dumps({**row, **overrides}) + "\n"


class DeviceSnapshot(unittest.TestCase):
    def setUp(self):
        fixture = parity.DeviceParity()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.scratch = Path(".snapshot")
        self.scratch.mkdir(mode=0o700)
        recording = self.scratch / "recording"
        self.folder = recording / "witness"
        self.folder.mkdir(parents=True)
        self.started = time.time_ns() - 1_000_000_000
        self.results = shutil.copytree(parity.OUT, self.scratch / "results")
        self.index = recording / "suites.tsv"
        self.ids = {}
        lines = []
        for suite, rows in fixture.rows.items():
            for cls, method, _ in set(rows):
                test = cls + "#" + method
                self.ids[suite, method] = test
                lines.append(f"{test}\t{suite}\t{'always' if suite == 'e2e' else 'witness'}\n")
                if suite != "e2e":
                    with (self.folder / f"{suite}-12.jsonl").open("a") as stream:
                        stream.write(witness(test))
        self.index.write_text("".join(lines))
        self.shared = self.folder / "shared-12.jsonl"
        self.test = self.ids["shared", "first"]

    def evidence(self):
        return probe.evidence(self.scratch, parity.SHA, self.started)

    def test_full_inventory_and_always_run(self):
        _, owners, _, seen, always = self.evidence()
        self.assertEqual(set(owners), set(self.ids.values()))
        self.assertEqual(always, {self.ids["e2e", "first"], self.ids["shared", "second"]})
        self.assertEqual(seen["shared"], {self.test, self.ids["shared", "second"]})
        for case in (dict(sealed=False), dict(passed=False), dict(taints=["X"]), dict(atoms=[])):
            self.shared.write_text(witness(self.test, **case))
            self.assertIn(self.test, self.evidence()[-1])
        self.shared.write_text(witness(self.test) * 2)
        self.assertIn(self.test, self.evidence()[-1])
        self.shared.unlink()
        self.assertIn(self.test, self.evidence()[-1])

    def test_consistent_recording_missing_one_invocation(self):
        # A parameterized case occurs twice with the same ID. Both TSV and
        # results.json still match when the recording silently drops one.
        path = self.results / "shared.xml"
        xml = path.read_text()
        case = '<testcase classname="Privateshared" name="second"></testcase>'
        self.assertEqual(xml.count(case), 2)
        path.write_text(xml.replace(case, "", 1).replace('tests="3"', 'tests="2"'))
        probe.collect("native", parity.SHA, self.results)
        with self.assertRaises(ValueError):
            self.evidence()

    def test_complete_omission_across_all_recording_files(self):
        path = self.results / "shared.xml"
        omitted = '<testcase classname="Privateshared" name="first"></testcase>'
        path.write_text(path.read_text().replace(omitted, "").replace('tests="3"', 'tests="2"'))
        summary = self.results / "results.json"
        outcomes = json.loads(summary.read_text())
        del outcomes[self.test]
        summary.write_text(json.dumps(outcomes))
        for source in (self.index, self.shared):
            source.write_text("".join(line for line in source.read_text().splitlines(True) if self.test not in line))
        probe.collect("native", parity.SHA, self.results)
        with self.assertRaises(ValueError):
            self.evidence()

    def test_reference_cannot_redirect_to_the_recording(self):
        parity.OUT.rename("saved")
        parity.OUT.symlink_to(self.results)
        with self.assertRaises(ValueError):
            self.evidence()

    def test_malformed_misattributed_and_stale(self):
        for line in ("{", witness(self.test, sealed=1), witness(self.test, capture_v=4),
                     witness(self.test, atoms="invalid"), witness(self.ids["app", "first"]),
                     witness(self.test).replace("{", '{"passed":true,'), witness(self.test).strip()):
            self.shared.write_text(line)
            with self.assertRaises(ValueError):
                self.evidence()
        self.shared.write_text(witness(self.test))
        os.utime(self.shared, (1, 1))
        with self.assertRaises(ValueError):
            self.evidence()
        self.shared.unlink()
        self.shared.symlink_to("app-12.jsonl")
        with self.assertRaises(ValueError):
            self.evidence()

    def test_incomplete_ambiguous_or_public_inputs(self):
        original = self.index.read_text()
        for value in (original * 2, original.partition("\n")[2], original.replace("\tapp\t", "\tshared\t")):
            self.index.write_text(value)
            with self.assertRaises(ValueError):
                self.evidence()
        self.index.write_text(original)
        self.scratch.chmod(0o755)
        with self.assertRaises(ValueError):
            self.evidence()

    def test_snapshot_settlement(self):
        golden = Path("example.axg")
        text = f"#AXIOM-GOLDEN-V4 1 1\nA\tkey\thash\nT\t{self.test}\t1\t0\t1\tatoms\n"
        golden.write_text(text)
        self.assertEqual(probe.check_snapshot(golden, {self.test}), {self.test})
        for value in ("", text.replace(self.test, "wrong"), text + text, text.replace("1 1", "0 1")):
            golden.write_text(value)
            with self.assertRaises(ValueError):
                probe.check_snapshot(golden, {self.test})

    def test_retried_invocations_stay_in_scope(self):
        path = self.results / "shared.xml"
        retried = ('<properties><property name="apksim.retried" value="1"/>'
                   '<property name="apksim.shared_failure" value="fault"/></properties>')
        path.write_text(path.read_text().replace('name="first">', 'name="first">' + retried))
        self.assertIn(self.test, self.evidence()[-1])

    def test_probe_rejects_partial_scans_and_unexpected_ids(self):
        repo = Path("repo")
        (repo / "build/classes").mkdir(parents=True)
        (repo / "build/classes/Test.class").touch()

        def fake(binary, command, *args):
            target = args[args.index("--out") + 1]
            if command == "snapshot":
                target.write_text("#AXIOM-GOLDEN-V4 1 0\nA\tkey\thash\n")
                return f": {classes} .class files,"
            if command == "select":
                target.write_text(content)
                return "  RUN           : 1\n"

        for classes, content in [(0, self.test), (1, "other"), (1, ""), (2, self.test)]:
            with patch.object(probe, "invoke", side_effect=fake), \
                    patch.object(probe, "stage", return_value=contextlib.nullcontext(repo)):
                with self.assertRaises(ValueError):
                    probe.probe_suite("axiom", "shared", [], set(), {self.test})

    def test_no_usable_witnesses_is_not_a_successful_probe(self):
        args = ["--sha", parity.SHA, "--scratch", str(self.scratch), "--started-ns", str(self.started)]
        with patch.object(probe, "invoke", side_effect=[parity.SHA, "axiom 0.14.0"]), \
                patch.object(probe, "probe_suite", side_effect=lambda *args: (args[-1], set())), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(probe.main(args), 1)
            self.assertIn("no usable witnesses", err.getvalue())

    def test_wrong_head_or_release_refuses_probe(self):
        args = ["--sha", parity.SHA, "--scratch", str(self.scratch), "--started-ns", str(self.started)]
        for answers in (["b" * 40], [parity.SHA, "axiom 0.13.0"]):
            with patch.object(probe, "invoke", side_effect=answers), patch.object(probe, "probe_suite") as suite, \
                    contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(probe.main(args), 1)
                suite.assert_not_called()

    def test_cli_counts_and_redacted_failure(self):
        args = ["--sha", parity.SHA, "--scratch", str(self.scratch), "--started-ns", str(self.started)]
        with patch.object(probe, "invoke", side_effect=[parity.SHA, "axiom 0.14.0"] * 2), \
                patch.object(probe, "probe_suite", return_value=(set(), set())) as suite, \
                contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(probe.main(args), 0)
            self.assertEqual(suite.call_count, 6)
            for _, name, files, witnessed, known in (call.args for call in suite.call_args_list):
                self.assertEqual(known, {test for (owner, _), test in self.ids.items() if owner == name})
                self.assertEqual(witnessed, known if name != "e2e" else set())
                self.assertEqual(files, [self.folder.absolute() / f"{name}-12.jsonl"] if name != "e2e" else [])
            self.assertEqual(json.loads(out.getvalue()), dict(tests=7, suites=6, always=2, selected=2, e2e=1))
            suite.side_effect = ValueError("Private")
            self.assertEqual(probe.main(args), 1)
            self.assertNotIn("Private", out.getvalue() + err.getvalue())


@unittest.skipUnless(os.environ.get("AXIOM_DEVICE_TEST_BIN"), "set AXIOM_DEVICE_TEST_BIN for Axiom 0.14.0")
class AxiomRoundTrip(unittest.TestCase):
    def test_staged_method_change_and_empty_recording(self):
        fixture = staging.DeviceStage()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        axiom = os.environ["AXIOM_DEVICE_TEST_BIN"]
        self.assertEqual(probe.invoke(axiom, "--version").strip(), "axiom 0.14.0")
        suite = Path("Suite.java")
        suite.write_text("package demo; public class Suite { public void first() {} }")
        shared = Path("Shared.java")

        def compile_value(value, target):
            shared.write_text(f"package demo; public class Shared {{ public int value() {{return {value};}} }}")
            probe.invoke("javac", "-d", target, shared)

        probe.invoke("javac", "-d", fixture.test.parents[1], suite)
        compile_value(1, fixture.prod.parents[1])
        test = "demo.Suite#first"
        path = Path("shared-12.jsonl")
        path.write_text(witness(test))
        args = (axiom, "shared", [path], {test}, {test})
        self.assertEqual(probe.probe_suite(*args), (set(), set()))
        self.assertEqual(probe.probe_suite(axiom, "shared", [], set(), {test}), (set(), set()))
        invoke = probe.invoke

        def edit_before_selection(binary, command, *options):
            if command == "select":
                compile_value(2, options[options.index("--repo") + 1] / "build/classes")
            return invoke(binary, command, *options)

        with patch.object(probe, "invoke", side_effect=edit_before_selection):
            self.assertEqual(probe.probe_suite(*args), (set(), {test}))
