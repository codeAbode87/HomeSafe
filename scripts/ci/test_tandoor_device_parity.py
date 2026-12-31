import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.ci import tandoor_device_parity as parity


SHA = "a" * 40
OUT = Path("apksim-results")


def write(name, entries):
    rows = []
    for cls, method, body in entries:
        rows.append(f'<testcase classname="{cls}" name="{method}">{body}</testcase>')
    failures = sum("<failure" in row for row in rows)
    (OUT / f"{name}.xml").write_text(
        f'<testsuite name="apksim" tests="{len(rows)}" failures="{failures}" skipped="0">'
        '<properties><property name="apksim.run.cores" value="4"/></properties>'
        + "".join(rows) + "</testsuite>")


class DeviceParity(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(contextlib.chdir(tmp.name))
        # The job that runs these tests may itself be one of the parts.
        self.enterContext(patch.dict(os.environ))
        os.environ.pop("DEVICE_PART", None)
        OUT.mkdir()
        modules = ("shared", "app", "core-model", "core-data", "androidApp")
        Path("tandoor.lock").write_text("[import scope]\nandroid\n" +
                                        "".join(f"[compile :{m}@androidTest debug]\n" for m in modules))
        for module in modules:
            Path(module).mkdir()
            Path(module, "tandoor.xdl").touch()
        self.rows = {name: [("Private" + name, "first", "")] for name in parity.inventory()}
        self.rows["journeys"] = [(parity.runner.JOURNEYS + ".PrivateJourney", "first", "")]
        for suite, entries in self.rows.items():
            for native in (True, False):
                self.compile(suite, entries[0][0], native)
        self.rows["shared"] += [("Privateshared", "second", "")] * 2
        self.save()

    def compile(self, suite, cls, native, part="kotlin"):
        module = {"e2e": "androidApp", "journeys": "app"}.get(suite, suite)
        if native:
            base = Path(".tandoor/debug", module + "@androidTest", part)
        elif suite == "e2e":
            base = Path("androidApp/build/intermediates", part, "debugAndroidTest/compile/classes")
        else:
            base = Path(module, "build/classes", part, "android/deviceTest")
        path = base / (cls.replace(".", "/") + ".class")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"\xca\xfe\xba\xbePrivate bytecode first second")
        return path

    def save(self):
        for path in OUT.glob("*.xml"):
            path.unlink()
        summary = {}
        for name, entries in self.rows.items():
            write(name, entries)
            for cls, method, body in entries:
                summary[f"{cls}#{method}"] = "flaky" if "<failure" in body else "passed"
        (OUT / "results.json").write_text(json.dumps(summary))

    def export(self, plan="native"):
        return parity.collect(plan, SHA, OUT)

    def test_full_reference_and_e2e_isolation(self):
        native = self.export()
        self.assertNotIn("Private", json.dumps(native))
        for plan in ("fallback", "record", "all"):
            counts = parity.compare(native, self.export(plan), SHA)
            self.assertEqual((counts["observed"], counts["isolation_diff"], counts["outside_scope"]), (7, 1, 0))
        self.rows["shared"].pop()
        self.save()
        self.assertEqual(parity.compare(native, self.export("fallback"), SHA)["extra"], 1)

    def select(self, selected, methods=b"first second", always=False):
        code = Path("shared/build/classes/kotlin/android/deviceTest/Privateshared.class")
        code.parent.mkdir(parents=True, exist_ok=True)
        code.write_bytes(methods)
        (OUT / "selected.txt").write_text(selected)
        baseline = Path(".axiom/device/suites.tsv")
        baseline.parent.mkdir(parents=True, exist_ok=True)
        kind = "always" if always else "witness"
        baseline.write_text(f"Privateshared#first\tshared\t{kind}\nPrivateshared#second\tshared\twitness\n")
        self.rows = {name: rows for name, rows in self.rows.items() if name in ("shared", "e2e")}

    def test_empty_selection_still_checks_all_e2es(self):
        native = self.export()
        self.select("")
        del self.rows["shared"]
        self.save()
        counts = parity.compare(native, self.export("select"), SHA)
        self.assertEqual((counts["outside_scope"], counts["isolation_diff"]), (7, 1))
        self.compile("e2e", "Another", False)
        self.rows["e2e"].append(("Another", "test", ""))
        self.save()
        self.assertEqual(parity.compare(native, self.export("select"), SHA)["missing"], 1)

    def test_selected_or_always_method_and_unrequested_cases(self):
        native = self.export()
        self.select("", always=True)
        self.save()
        with self.assertRaises(ValueError):
            parity.compare(native, self.export("select"), SHA)
        self.rows["shared"] = self.rows["shared"][:1]
        self.save()
        for selected in ("", "Privateshared#first"):
            (OUT / "selected.txt").write_text(selected)
            counts = parity.compare(native, self.export("select"), SHA)
            self.assertEqual((counts["observed"], counts["extra"], counts["outside_scope"]), (1, 0, 6))

    def test_whole_class_and_whole_suite_fallback(self):
        native = self.export()
        for methods in (b"Lorg/junit/Test;", b"inherited"):
            self.select("Privateshared#removed", methods)
            self.save()
            counts = parity.compare(native, self.export("select"), SHA)
            self.assertEqual(counts["observed"], 3)
            self.assertEqual(counts["extra"], 0)
        self.rows["shared"].pop()
        self.save()
        self.assertEqual(parity.compare(native, self.export("select"), SHA)["extra"], 1)

    def test_recovery_requires_an_exact_retry_and_preserves_internal_retries(self):
        native = self.export()
        self.rows["app"] = [("Privateapp", "first", "<failure>private crash</failure>")]
        self.save()
        with self.assertRaises(ValueError):
            self.export()
        for invalid in (("Privateapp", "first", "<failure/>"), ("(run)", "first", ""),
                        ("Other", "first", ""), ("Privateapp", "first", "<skipped/>")):
            write("app-rerun", [invalid])
            with self.assertRaises(ValueError):
                self.export()
        write("app-rerun", [("Privateapp", "first", "")])
        report = self.export("fallback")
        counts = parity.compare(native, report, SHA)
        self.assertEqual((counts["reference_retried"], counts["retry_diff"]), (1, 1))
        write("app-rerun", [("Privateapp", "first",
                             '<properties><property name="apksim.retried" value="2"/>'
                             '<property name="apksim.shared_failure" value="assertion"/></properties>')])
        self.assertEqual(parity.compare(self.export(), report, SHA)["retry_diff"], 1)

    def test_internal_retry_requires_paired_evidence_on_initial_and_rerun(self):
        attempts = '<property name="apksim.retried" value="2"/>'
        failure = '<property name="apksim.shared_failure" value="assertion"/>'
        for rerun in (False, True):
            name = "app-rerun" if rerun else "app"
            if rerun:
                self.rows["app"] = [("Privateapp", "first", "<failure>assertion</failure>")]
                self.save()
            for properties in (attempts, failure, attempts * 2 + failure, attempts + failure * 2,
                               attempts + '<property name="apksim.shared_failure"/>',
                               attempts + failure.replace("assertion", "apksim exited (1)")):
                with self.subTest(name=name, properties=properties):
                    write(name, [("Privateapp", "first", f"<properties>{properties}</properties>")])
                    with self.assertRaises(ValueError):
                        self.export()
            write(name, [("Privateapp", "first", f"<properties>{attempts}{failure}</properties>")])
            report = self.export()
            self.assertEqual(report["reports"]["app"][0][2:], [0, 2] if rerun else [2, None])
            self.assertNotIn("assertion", json.dumps(report))

    def test_process_death_cannot_be_reclassified_as_an_assertion_flake(self):
        for message in ("apksim exited (1)", "timed out after 30 s", "not run: process died"):
            self.rows["shared"] = [("Private", "first", f'<failure message="{message}"/>')]
            self.save()
            write("shared-rerun", [("Private", "first", "")])
            with self.assertRaises(ValueError):
                self.export()

    def test_rejects_crash_incomplete_skip_and_failure(self):
        for invalid in ([], [("(listing)", "first", "")], [("Privateapp", "first", "<skipped/>")],
                        [("Privateapp", "", "")], [("Privateapp", "first", "<error/>")]):
            write("app", invalid)
            with self.assertRaises(ValueError):
                self.export()
        self.save()
        path = OUT / "app.xml"
        path.write_text(path.read_text().replace('tests="1"', 'tests="2"'))
        with self.assertRaises(ValueError):
            self.export()

    def test_stale_missing_duplicate_and_redirected_evidence(self):
        native = self.export()
        for fields in (dict(sha="0" * 40), dict(plan="native"), dict(reports={}), dict(filters={})):
            with self.assertRaises(ValueError):
                parity.compare(native, dict(self.export("record"), **fields), SHA)
        write("e2e-rerun", self.rows["e2e"])
        with self.assertRaises(ValueError):
            self.export()
        self.save()
        path = OUT / "app.xml"
        path.rename("old.xml")
        with self.assertRaises(ValueError):
            self.export()
        path.symlink_to(Path("old.xml").resolve())
        with self.assertRaises(ValueError):
            self.export()
        self.save()
        for invalid in ("{}", '{"a":"passed","a":"passed"}'):
            (OUT / "results.json").write_text(invalid)
            with self.assertRaises(ValueError):
                self.export()

    def test_selected_reference_checks_unselected_native_classes(self):
        Path("native").write_text(json.dumps(self.export()))
        self.select("")
        self.compile("shared", "PrivateOther", False)
        self.compile("shared", "Privateshared", False).unlink()
        self.compile("app", "Privateshared", False)
        del self.rows["shared"]
        self.save()
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            with patch.object(parity.subprocess, "check_output", return_value=SHA):
                self.assertEqual(parity.main(["export", "--plan", "select", "--sha", SHA, "--out", "ref"]), 0)
            self.assertEqual(parity.main(["compare", "--sha", SHA, "--native", "native", "--reference", "ref"]), 1)
        self.assertIn('"class_diff": 1', output.getvalue())
        self.assertNotIn("Private", output.getvalue() + Path("ref").read_text())

    def test_feature_class_roots_use_the_locked_module_name(self):
        self.compile("features/home", "PrivateFeature", False)
        self.compile("home", "PrivateFeature", True)
        expected = {parity.digest("PrivateFeature"): ["home"]}
        for native in (False, True):
            self.assertEqual(parity.class_inventory(["home"], native), expected)

    def test_generated_classes_counted_separately_and_journeys_split(self):
        self.compile("app", "PrivateHelper", True, "javac")
        native = self.export()
        self.assertEqual(native["classes"][parity.digest(parity.runner.JOURNEYS + ".PrivateJourney")], ["journeys"])
        counts = parity.compare(native, self.export("all"), SHA)
        self.assertEqual((counts["matched_classes"], counts["class_diff"], counts["unobserved_class_diff"]), (6, 0, 1))

    def test_shared_helpers_preserve_each_owner(self):
        helper = "Private.ScrollIntoViewKt"
        for native in (True, False):
            self.compile("app", helper, native)
            self.compile("shared", helper, native)
        report = self.export()
        self.assertEqual(report["classes"][parity.digest(helper)], ["app", "shared"])
        self.assertNotIn("Private", json.dumps(report))
        self.assertEqual(parity.compare(report, self.export("all"), SHA)["unobserved_class_diff"], 0)
        self.compile("app", helper, False).unlink()
        counts = parity.compare(report, self.export("all"), SHA)
        self.assertEqual((counts["class_diff"], counts["unobserved_class_diff"]), (0, 1))
        for owners in ([], ["app", "app"], ["shared", "app"], ["other"], "app"):
            report["classes"][parity.digest(helper)] = owners
            with self.assertRaises(ValueError):
                parity.compare(report, self.export("all"), SHA)

    def test_gradle_runner_must_return_an_actual_owner_and_file(self):
        helper = "PrivateHelper"
        for suite in ("app", "shared"):
            self.compile(suite, helper, False)
        compiled = parity.runner.compiled_classes(parity.inventory())
        suite, file = compiled[helper]
        for cls, entry in ((helper, ("e2e", file)), (helper, (suite, "other.class")),
                           ("Privateapp", ("shared", file)), ("extra", (suite, file))):
            with patch.object(parity.runner, "compiled_classes", return_value={**compiled, cls: entry}):
                with self.assertRaises(ValueError):
                    self.export("all")
        del compiled["Privateapp"]
        with patch.object(parity.runner, "compiled_classes", return_value=compiled):
            with self.assertRaises(ValueError):
                self.export("all")

    def test_selected_reference_cannot_hide_ambiguous_native_test(self):
        native = self.export()
        self.select("")
        del self.rows["shared"]
        self.save()
        self.compile("app", "Privateshared", False)
        self.assertEqual(parity.compare(native, self.export("select"), SHA)["class_diff"], 1)

    def test_rejects_missing_duplicate_or_redirected_classes(self):
        for native, plan in ((True, "native"), (False, "all")):
            original = self.compile("shared", "Privateshared", native)
            duplicate = self.compile("shared", "Privateshared", native, "javac")
            with self.assertRaises(ValueError):
                self.export(plan)
            duplicate.unlink()
            duplicate = self.compile("app", "Privateshared", native)
            with self.assertRaises(ValueError):
                self.export(plan)
            duplicate.unlink()
            original.write_bytes(b"")
            with self.assertRaises(ValueError):
                self.export(plan)
            original.write_bytes(b"\xca\xfe\xba\xberestored")
            original.rename("old.class")
            with self.assertRaises(ValueError):
                self.export(plan)
            original.symlink_to(Path("old.class").resolve())
            with self.assertRaises(ValueError):
                self.export(plan)
            original.unlink()
            Path("old.class").rename(original)

    def test_rejects_bad_class_evidence(self):
        native = self.export()
        reference = self.export("all")
        with self.assertRaises(ValueError):
            parity.compare(native, dict(reference, version=2), SHA)
        for classes in ({}, dict(reference["classes"], Private=["app"]),
                        {**reference["classes"], parity.digest("Privateapp"): ["app", "shared"]}):
            with self.assertRaises(ValueError):
                parity.compare(native, dict(reference, classes=classes), SHA)

    def probe(self, expected):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            with patch.object(parity.subprocess, "check_output", return_value=SHA):
                self.assertEqual(parity.main(["check-selection", "--sha", SHA]), expected)
        self.assertNotIn("Private", output.getvalue())
        self.assertEqual("Verified native method selection" in output.getvalue(), expected == 0)

    def test_controlled_native_selection_consumes_full_run(self):
        for suite in ("app", "shared"):
            self.compile(suite, "PrivateHelper", True)
        before = {file: file.read_bytes() for file in OUT.iterdir()}
        self.probe(0)
        self.assertEqual(before, {file: file.read_bytes() for file in OUT.iterdir()})
        self.assertFalse(Path(".axiom").exists())
        self.rows["app"].append(("Privateapp", "second", ""))
        self.save()
        self.probe(0)

    def part(self, name):
        """Leave only a part's results, as its own job has them. The compiled classes stay those of all suites."""
        os.environ["DEVICE_PART"] = name
        self.rows = {suite: rows for suite, rows in self.rows.items() if parity.runner.in_part(suite, name)}
        self.save()

    def test_a_part_reports_all_of_its_suites_and_no_other(self):
        rows = self.rows
        found = []
        for name in parity.runner.PARTS:
            with self.subTest(part=name):
                self.rows = rows
                self.part(name)
                data = self.export()
                parity.validate(data, SHA, ("native",))
                self.assertEqual(set(data["reports"]), set(self.rows))
                self.assertEqual(data["inventory"], sorted(rows))
                found += data["reports"]
                # A missing suite, the other part's, or a report of everything.
                for wrong in (dict(list(self.rows.items())[1:]), {**self.rows, **rows}):
                    self.rows = wrong
                    self.save()
                    with self.assertRaises((ValueError, OSError)):
                        self.export()
                # Neither part can pass for the full run, also not in an exported comparison.
                del os.environ["DEVICE_PART"]
                with self.assertRaises(ValueError):
                    parity.validate(data, SHA, ("native",))
        self.assertEqual(sorted(found), sorted(rows))

    def test_an_unknown_part_is_an_error(self):
        for name in ("", "both"):
            os.environ["DEVICE_PART"] = name
            with self.assertRaises(ValueError):
                self.export()

    def test_a_part_still_rejects_a_test_class_that_the_other_part_also_has(self):
        self.part("app")
        self.export()
        self.compile("shared", "Privateapp", True)
        with self.assertRaises(ValueError):
            self.export()

    def test_controlled_selection_knows_the_suites_of_the_other_part(self):
        for suite, rows in self.rows.items():
            self.compile(suite, rows[0][0], True).write_bytes(b"\xca\xfe\xba\xbeLorg/junit/Test; first second")
        self.part("other")
        original, seen = parity.runner.only_selected, []

        def chosen(inputs, requested, baseline, *, native):
            seen.extend(line.split("\t")[1] for line in baseline.read_text().splitlines())
            return original(inputs, requested, baseline, native=native)

        with patch.object(parity.runner, "only_selected", chosen):
            self.probe(0)
        self.assertEqual(set(seen), set(parity.inventory()))

    def test_controlled_selection_rejects_false_success(self):
        original = parity.runner.only_selected
        for defect in ("whole_class", "wrong_method", "lost_always", "narrow_e2e", "fallback"):
            def broken(inputs, requested, baseline, *, native):
                self.assertTrue(native)
                self.assertEqual(requested.read_text(), "Privateshared#first\n")
                self.assertIn("Privateapp#first\tapp\talways\n", baseline.read_text())
                chosen, skipped = original(inputs, requested, baseline, native=native)
                if defect == "fallback":
                    return inputs, 0
                if defect == "lost_always":
                    return [row for row in chosen if row[0] != "app"], skipped
                for name, _, _, args in chosen:
                    if defect == "narrow_e2e" and name == "e2e":
                        args.extend(["-e", "class", "Privatee2e"])
                    if name == "shared" and defect in ("whole_class", "wrong_method"):
                        args[2] = "Privateshared" if defect == "whole_class" else "Privateshared#second"
                return chosen, skipped

            with self.subTest(defect=defect), patch.object(parity.runner, "only_selected", broken):
                self.probe(1)

    def test_controlled_selection_requires_real_multimethod_class_and_full_results(self):
        (OUT / "app.xml").unlink()
        self.probe(1)
        self.rows["shared"] = self.rows["shared"][1:]  # same method twice
        self.save()
        self.probe(1)

    def test_cli_and_redaction(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            with patch.object(parity.subprocess, "check_output", return_value=SHA):
                for plan in ("native", "fallback"):
                    self.assertEqual(parity.main(["export", "--plan", plan, "--sha", SHA, "--out", plan]), 0)
                write("app", [("Privateapp", "first", "<error/>")])
                self.assertEqual(parity.main(["export", "--plan", "record", "--sha", SHA, "--out", "record"]), 1)
            args = ["compare", "--sha", SHA, "--native", "native", "--reference", "fallback"]
            self.assertEqual(parity.main(args), 0)
            self.assertEqual(parity.main(args + ["--plan", "select"]), 1)
        self.assertNotIn("private", output.getvalue().lower())
