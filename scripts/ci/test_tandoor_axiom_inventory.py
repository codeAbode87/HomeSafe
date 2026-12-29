import base64
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts.ci import tandoor_axiom_inventory as inventory
from scripts.ci import tandoor_host_parity as parity


def encode(text):
    return base64.b64encode(text.encode()).decode()


CASE = '<testcase classname="PrivateClass" name="private test[1]"/>'
XML = ('<testsuite name="PrivateClass" tests="2" failures="0" skipped="0" errors="0">'
       '<properties/>' + CASE * 2 + '<system-out>private log</system-out></testsuite>')


class AxiomInventory(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="private checkout ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.lock = self.root / "tandoor.lock"
        self.manifest = self.root / "classpaths.tsv"
        self.host = self.root / "native.json"
        self.ref = self.root / "reference.json"
        self.rows, modules, lock = [], [], []
        for name in ("features/home", "shared", "fake-frigate"):
            project = self.root / name
            module = ":" + project.name
            server = name == "fake-frigate"
            lock.append(f"[compile {module}@test{' debug release' if not server else ''}]")
            task = "test" if server else "testAndroidHostTest"
            out = self.root / ".tandoor/debug" / (project.name + "@test")
            for folder in (project / "build/test-results" / task, out / "results"):
                folder.mkdir(parents=True)
                (folder / "TEST-PrivateClass.xml").write_text(XML)
            modules.append(dict(module=module, xml=str(out / "results"), same=False, passed=2, failed=0, skipped=0))
            classes = out / "kotlin"
            classes.mkdir()
            (classes / "PrivateClass.class").touch()
            launch = (f"workingDir={project}\njavaExecutable=/usr/bin/java\ntmpDir={out}/tmp\n"
                      f"testClassesDir={classes}\ntestFramework=junit4\nforkEvery=0\njvmArg=-ea")
            self.rows.append("\t".join([module, task, str(project), str(classes),
                                        encode("private=value") if server else "", "1g", encode(launch)]))
        self.lock.write_text("\n".join(lock))
        self.manifest.write_text("\n".join(self.rows) + "\n")
        self.report = dict(ok=True, passed=6, failed=0, skipped=0, modules=modules)
        self.host.write_text(json.dumps(self.report))
        self.xml = Path(modules[0]["xml"]) / "TEST-PrivateClass.xml"
        self.git("init", "-q")
        self.git("add", "tandoor.lock")
        self.git("-c", "user.name=test", "-c", "user.email=test@example.com",
                 "commit", "-qm", "fixture", "--no-gpg-sign")
        self.sha = self.git("rev-parse", "HEAD").strip()
        self.reference = parity.collect(self.root, "full", self.sha)
        self.ref.write_text(json.dumps(self.reference))

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root, text=True)

    def run_cli(self, status=1, capture=False, preparation=None):
        output = StringIO()
        extra = ["--capture"] if capture else []
        if preparation is not None:
            extra.extend(["--preparation", str(preparation)])
        with patch.object(Path, "cwd", return_value=self.root), redirect_stdout(output), redirect_stderr(output):
            result = inventory.main(["--sha", self.sha, "--manifest", str(self.manifest),
                                     "--host", str(self.host), "--reference", str(self.ref)] + extra)
        self.assertEqual(result, status)
        self.assertNotIn("private", output.getvalue().lower())
        self.assertNotIn("home", output.getvalue().lower())
        return output.getvalue()

    def test_matching_full_and_capture_with_repeated_cases(self):
        for plan in ("full", "capture"):
            self.ref.write_text(json.dumps(parity.collect(self.root, plan, self.sha)))
            self.assertIn("2 Android host tasks, 1 JVM task and 6 passing host cases", self.run_cli(0))

    def test_preparation_requires_exact_locked_modules_and_no_test_execution(self):
        report = self.root / "prepare.json"
        names = [":shared@test", ":fake-frigate@test", ":home@test"]
        valid = dict(ok=True, testsRun=False, modulesPrepared=names, warnings=[])
        report.write_text(json.dumps(valid))
        self.run_cli(0, preparation=report)
        for change in (dict(ok=False), dict(testsRun=True), dict(testsRun=0), dict(errors=["private"]),
                       dict(modulesPrepared=names[:-1]), dict(modulesPrepared=names + names[:1]),
                       dict(modulesPrepared=names[:-1] + [":other@test"])):
            with self.subTest(change=change):
                report.write_text(json.dumps({**valid, **change}))
                self.run_cli(preparation=report)
        report.write_text('{"ok":true,"ok":false}')
        self.run_cli(preparation=report)

    def test_manifest_must_match_tasks_and_discovery_roots(self):
        first, second, server = self.rows
        wrong = first.split("\t")
        wrong[-1] = second.split("\t")[-1]
        for rows in (self.rows[1:], self.rows + [first], [first, first, server],
                     self.rows + [first.replace(":home", ":app")],
                     [first.replace("testAndroidHostTest", "test"), second, server],
                     [first, second, server.replace("\ttest\t", "\tdesktopTest\t")],
                     ["\t".join(wrong), second, server], [first[:-5], second, server],
                     [first.replace("home@test/kotlin", "shared@test/kotlin"), second, server]):
            self.manifest.write_text("\n".join(rows))
            self.run_cli()

    def test_native_capture_requires_isolated_classes_and_results(self):
        self.run_cli(capture=True)
        out = self.root / "build/classes/tandoor"
        out.parent.mkdir(parents=True)
        (self.root / ".tandoor").rename(out)
        rows = []
        for row, module in zip(self.rows, self.report["modules"]):
            fields = row.split("\t")
            fields[3] = fields[3].replace(".tandoor", "build/classes/tandoor")
            fields[-1] = encode(inventory.decode(fields[-1]).replace(".tandoor", "build/classes/tandoor"))
            rows.append("\t".join(fields))
            module["xml"] = module["xml"].replace(".tandoor", "build/classes/tandoor")
        self.manifest.write_text("\n".join(rows))
        self.host.write_text(json.dumps(self.report))
        self.run_cli(capture=True)
        for module in self.report["modules"]:
            ordinary = Path(module["xml"])
            capture = ordinary.with_name("capture-results")
            ordinary.rename(capture)
            module["xml"] = str(capture)
        self.host.write_text(json.dumps(self.report))
        self.run_cli(0, capture=True)
        self.run_cli()
        with self.assertRaises(ValueError):
            parity.collect(self.root, "native", self.sha, self.host)
        capture.rename(ordinary)
        capture.symlink_to(ordinary)
        self.run_cli(capture=True)

    def test_every_reported_class_must_still_be_in_its_own_discovery_roots(self):
        folder = self.xml.parent.parent / "kotlin"
        (folder / "Other.class").touch()
        target = folder / "PrivateClass.class"
        target.unlink()
        self.run_cli()
        target.symlink_to(folder / "Other.class")
        self.run_cli()
        target.unlink()
        package = folder / "org/example"
        package.mkdir(parents=True)
        (package / "Nested$Test.class").touch()
        for xml in (self.xml, self.root / "features/home/build/test-results/testAndroidHostTest" / self.xml.name):
            xml.write_text(XML.replace("PrivateClass", "org.example.Nested$Test"))
        self.ref.write_text(json.dumps(parity.collect(self.root, "full", self.sha)))
        self.run_cli(0)

    def test_sidecar_and_changed_lock(self):
        sidecar = Path(str(self.manifest) + ".env")
        sidecar.touch()
        self.run_cli()
        sidecar.unlink()
        self.lock.write_text(self.lock.read_text() + "\n# private")
        self.run_cli()

    def test_stale_native_duplicate_or_missing_modules(self):
        first, second, server = self.report["modules"]
        for modules in ([first, server], [first, first, server], [dict(first, same=True), second, server]):
            self.host.write_text(json.dumps(dict(self.report, modules=modules)))
            self.run_cli()

    def test_parameter_suffix_and_multiplicity_must_match_even_with_consistent_totals(self):
        for change in (CASE.replace("[1]", "[2]"), "", CASE * 2):
            total = 1 + change.count("<testcase")
            self.xml.write_text(XML.replace(CASE, change, 1).replace('tests="2"', f'tests="{total}"'))
            self.report["modules"][0]["passed"] = total
            self.report["passed"] = total + 4
            self.host.write_text(json.dumps(self.report))
            self.run_cli()

    def test_invalid_reference_and_wrong_checkout(self):
        for update in (dict(sha="0" * 40), dict(plan="selected"), dict(passed=5)):
            self.ref.write_text(json.dumps(dict(self.reference, **update)))
            self.run_cli()
        self.sha = "0" * 40
        self.ref.write_text(json.dumps(dict(self.reference, sha=self.sha)))
        self.run_cli()

    def test_invalid_xml_and_duplicate_json_are_redacted(self):
        self.xml.write_text("<private")
        self.run_cli()
        self.xml.write_text(XML)
        self.host.write_text('{"ok":true,' + self.host.read_text()[1:])
        self.run_cli()
