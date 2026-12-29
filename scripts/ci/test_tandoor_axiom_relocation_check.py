"""A relocated preparation exports launch metadata but has no JUnit reports."""
import base64
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts.ci import tandoor_axiom_relocation_check as proof


def encode(text):
    return base64.b64encode(text.encode()).decode()


class RelocatedEvidence(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="host-inventory.")
        self.addCleanup(tmp.cleanup)
        self.scratch = Path(tmp.name).resolve()
        self.original = self.scratch / "native"
        self.other = self.scratch / "relocated"
        self.original.mkdir()
        (self.original / "tandoor.lock").write_text(
            "[compile :core-model@test debug release]\n[compile :fake-frigate@test]\n")

        def git(*args):
            return subprocess.check_output(["git", *args], cwd=self.original).decode().strip()

        git("init", "-q")
        git("add", "tandoor.lock")
        git("-c", "user.name=Fixture", "-c", "user.email=test@example.invalid", "commit", "-qm", "first",
            "--no-gpg-sign")
        git("clone", "-q", "--no-local", ".", self.other)
        self.enterContext(patch.dict(os.environ, sha=git("rev-parse", "HEAD")))
        self.jar = self.scratch / "external.jar"
        self.jar.touch()
        (self.scratch / "capture").mkdir()
        report = dict(ok=True, testsRun=False, modulesPrepared=[":core-model@test", ":fake-frigate@test"])
        for label in ("prepare", "edited", "relocated-unchanged", "relocated-edited"):
            (self.scratch / (label + ".json")).write_text(json.dumps(report))
        native = self.manifest(self.original)
        self.relocated = self.manifest(self.other)
        self.path = self.scratch / "relocated-edited.tsv"
        for name in ("prepared", "edited", "capture/classpaths"):
            (self.scratch / f"{name}.tsv").write_text(native)
        for phase in ("unchanged", "edited"):
            (self.scratch / f"relocated-{phase}.tsv").write_text(self.relocated)
            for prefix in ("", "relocated-"):
                ids = ["Private#unrelated"]
                if phase == "edited":
                    ids.append(proof.control.EXPECTED)
                self.selection(prefix + phase, ids if not prefix else ids[::-1])

    def selection(self, label, ids):
        (self.scratch / (label + ".txt")).write_text("".join(case + "\n" for case in ids))
        (self.scratch / (label + ".reasons.tsv")).write_text(
            "tasks\treason\tlane\tselected\thistorical_us\n"
            f":core-model\tcode-change\tfast\t{len(ids)}\t100\n")

    def manifest(self, root):
        rows = []
        for module, task in (("core-model", "testAndroidHostTest"), ("fake-frigate", "test")):
            project = root / module
            project.mkdir()
            out = root / "build/classes/tandoor/debug" / (module + "@test")
            classes = out / "kotlin"
            classes.mkdir(parents=True)
            (classes / "Private.class").touch()
            (out / "tmp").mkdir()
            launch = (f"workingDir={project}\njavaExecutable=/usr/bin/java\ntmpDir={out}/tmp\n"
                      f"testClassesDir={classes}\ntestFramework=junit4\nforkEvery=0\njvmArg=-ea")
            props = f"file.encoding=UTF-8\njava.io.tmpdir={out}/tmp"
            rows.append("\t".join([":" + module, task, str(project), f"{classes}:{self.jar}",
                                   encode(props), "512m", encode(launch)]))
        return "\n".join(rows) + "\n"

    def reject(self):
        with self.assertRaises((ValueError, OSError)):
            proof.check(self.scratch, "edited")

    def test_complete_without_xml_and_empty_unchanged(self):
        for phase in ("unchanged", "edited"):
            self.assertIsNone(proof.check(self.scratch, phase))
        for label in ("unchanged", "relocated-unchanged"):
            self.selection(label, [])
        proof.check(self.scratch, "unchanged")

    def test_missing_and_duplicate_tasks_and_sidecar(self):
        first, second = self.relocated.splitlines()
        for text in (first, first + "\n" + first + "\n" + second, self.relocated.replace("testAndroidHostTest", "test")):
            self.path.write_text(text)
            self.reject()
        self.path.write_text(self.relocated)
        Path(str(self.path) + ".env").symlink_to("missing")
        self.reject()

    def test_original_paths_order_and_launch_drift(self):
        first, other = self.relocated.splitlines()
        fields = first.split("\t")
        props, launch = map(proof.inventory.decode, (fields[4], fields[6]))
        jar = self.scratch / "different.jar"
        jar.touch()
        for idx, value in ((2, str(self.original / "core-model")),
                           (3, fields[3].replace(str(self.other), str(self.original))),
                           (3, fields[3].replace(str(self.jar), str(jar))),
                           (3, ":".join(reversed(fields[3].split(":")))),
                           (4, encode(props.replace(str(self.other), str(self.original)))),
                           (4, encode(props.replace("UTF-8", "other"))), (5, "2g"),
                           (6, encode(launch.replace(str(self.other), str(self.original)))),
                           (6, encode(launch.replace("-ea", "-Xint")))):
            changed = fields.copy()
            changed[idx] = value
            self.path.write_text("\t".join(changed) + "\n" + other)
            self.reject()

    def test_ids_control_and_reason_totals(self):
        for ids in (["Private#other", proof.control.EXPECTED], ["Private#unrelated"] * 2):
            self.selection("relocated-edited", ids)
            self.reject()
        for label in ("edited", "relocated-edited"):
            self.selection(label, ["Private#unrelated", "Private#other"])
        self.reject()
        for label in ("edited", "relocated-edited"):
            self.selection(label, ["Private#unrelated", proof.control.EXPECTED])
        (self.scratch / "relocated-edited.reasons.tsv").write_text(
            "tasks\treason\tlane\tselected\thistorical_us\n")
        self.reject()

    def test_wrong_sha_lock_preparation_and_original_manifest(self):
        with patch.dict(os.environ, sha="0" * 40):
            self.reject()
        report = self.scratch / "relocated-edited.json"
        saved = report.read_bytes()
        report.write_text(json.dumps(dict(ok=True, testsRun=False, modulesPrepared=[])))
        self.reject()
        report.write_bytes(saved)
        original = self.scratch / "edited.tsv"
        original.write_text(self.relocated)
        self.reject()
        original.write_bytes((self.scratch / "prepared.tsv").read_bytes())
        (self.other / "tandoor.lock").write_text("stale")
        self.reject()
