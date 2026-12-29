"""Exercise the relocation adapter with two local Git trees and stubbed build tools."""
from contextlib import chdir, redirect_stderr, redirect_stdout
from io import StringIO
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts.ci import tandoor_axiom_relocation as relocation


class Relocation(unittest.TestCase):
    def setUp(self):
        self.scratch = Path(self.enterContext(TemporaryDirectory(prefix="host-inventory."))).resolve()
        self.native = self.scratch / "native"
        self.root = self.scratch / "relocated"
        self.native.mkdir()
        self.enterContext(chdir(self.native))
        self.source = self.root / relocation.control.SOURCE
        for path in (relocation.control.SOURCE, relocation.control.TEST):
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(Path(__file__).resolve().parents[2] / path, path)
        self.original = relocation.control.SOURCE.read_bytes()
        (self.native / "tandoor.lock").write_text("fixture")
        for args in (["init"], ["add", "."], ["-c", "user.name=test", "-c", "user.email=test@example.org",
                     "-c", "commit.gpgsign=false", "commit", "-m", "fixture"],
                     ["clone", "--no-local", ".", str(self.root)]):
            subprocess.run(["git", *args], capture_output=True, check=True)
        sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        env = {key: str(self.scratch / key) for key in ("HOME", "TMPDIR", "JAVA_HOME", "ANDROID_HOME",
               "GRADLE_USER_HOME", "AXIOM_HOME")}
        self.enterContext(patch.dict(os.environ, **env, JAVA_TOOL_OPTIONS="", GRADLE_OPTS="",
                                     TANDOOR_OUT=str(self.native / "build/classes/tandoor"), TANDOOR_THREADS="2",
                                     TANDOOR_HEAP="1g", TANDOOR_STRICT_IMPORT="1", TANDOOR_CMDLINE_TOOLS="24.0",
                                     sha=sha, SECRET="private"))
        (self.scratch / "unchanged.txt").touch()
        (self.scratch / "edited.txt").write_text(relocation.control.EXPECTED)
        self.golden = self.scratch / "golden.axb"
        self.golden.write_bytes(b"golden")
        (self.scratch / "clean.receipt").write_bytes(b"verified")
        self.invoked = []
        self.original_command = relocation.command
        self.enterContext(patch.object(relocation, "command", self.dispatch))
        self.check = self.enterContext(patch.object(relocation, "check"))
        self.mode = None

    def dispatch(self, root, env, args, stdout=subprocess.DEVNULL):
        if args[0] == "git":
            return self.original_command(root, env, args, stdout)
        self.assertEqual(root, self.root)
        self.assertNotIn("SECRET", env)
        out = root / "build/classes/tandoor"
        self.assertEqual(env["TANDOOR_OUT"], str(out))
        phase = "unchanged" if self.source.read_bytes() == self.original else "edited"
        base = self.scratch / f"relocated-{phase}"
        self.invoked.append((phase, args[1]))
        if args[0] == "tandoor":
            self.assertEqual(args[1:], ["prepare-axiom", "--locked", "--once", "--variant", "debug", "--json",
                                       "--output", base.with_suffix(".tsv")])
            if phase == "unchanged":
                self.assertFalse(out.exists())
            out.mkdir(parents=True, exist_ok=True)
            self.assertEqual(Path(stdout.name), base.with_suffix(".json"))
            stdout.write(b"private")
            if self.mode != "missing":
                base.with_suffix(".tsv").write_text("private")
            return
        self.assertEqual(args, [Path(env["AXIOM_HOME"]) / "bin/axiom", "select", "--repo", ".", "--target",
                                "android", "--manifest", base.with_suffix(".tsv"), "--golden", self.golden,
                                "--reasons-out", base.with_suffix(".reasons.tsv"), "--out", base.with_suffix(".txt")])
        self.assertEqual(stdout, subprocess.DEVNULL)
        base.with_suffix(".txt").write_text(relocation.control.EXPECTED if phase == "edited" else "")
        base.with_suffix(".reasons.tsv").write_text("private")
        if phase == "edited":
            if self.mode == "failure":
                raise subprocess.CalledProcessError(1, "private")
            if self.mode == "changed":
                self.golden.write_bytes(b"changed")
            if self.mode == "drift":
                self.source.write_text("drift")

    def execute(self, expected):
        log = StringIO()
        with redirect_stdout(log), redirect_stderr(log):
            code = relocation.main([str(self.scratch)])
        self.assertEqual(code, expected)
        self.assertNotIn("private", log.getvalue())
        self.assertNotIn(relocation.control.EXPECTED, log.getvalue())
        self.assertEqual(self.source.read_bytes(), self.original)
        self.assertEqual(relocation.control.SOURCE.read_bytes(), self.original)
        self.assertEqual(os.environ["TANDOOR_OUT"], str(self.native / "build/classes/tandoor"))
        return log.getvalue()

    def test_two_preparations_and_selection_checks(self):
        self.assertIn("unchanged=0 edited=1", self.execute(0))
        self.assertEqual(self.invoked, [(phase, command) for phase in ("unchanged", "edited")
                                        for command in ("prepare-axiom", "select")])
        self.assertEqual([call.args for call in self.check.call_args_list],
                         [(self.scratch, phase) for phase in ("unchanged", "edited")])

    def test_no_reuse_of_dirty_tree_or_existing_outputs(self):
        for path in (self.root / "untracked", self.scratch / "relocated-unchanged.tsv"):
            path.touch()
            self.execute(1)
            path.unlink()
        (self.scratch / "relocated-unchanged.txt").symlink_to(self.scratch / "absent")
        self.execute(1)
        self.assertFalse(self.invoked)

    def test_missing_manifest(self):
        self.mode = "missing"
        self.execute(1)
        self.check.assert_not_called()

    def test_edit_restored_when_command_fails(self):
        self.mode = "failure"
        self.execute(1)
        self.assertEqual(len(self.invoked), 4)

    def test_golden_immutable(self):
        self.mode = "changed"
        self.execute(1)
        self.check.assert_called_once()

    def test_unexpected_source_drift(self):
        self.mode = "drift"
        self.execute(1)
        self.assertEqual(len(self.invoked), 4)

    def test_original_selection_cannot_change_during_relocation(self):
        self.check.side_effect = lambda *_: (self.scratch / "edited.txt").write_text("private.Class#method")
        self.execute(1)
        self.assertEqual(self.check.call_count, 2)

    def test_rejected_selection(self):
        self.check.side_effect = (None, ValueError("private"))
        self.execute(1)
        self.assertEqual(self.check.call_count, 2)
