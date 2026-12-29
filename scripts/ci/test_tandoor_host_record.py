"""Run a stub capture, pack and selections against real lock, XML and manifest validators."""
import base64
from contextlib import chdir, redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts.ci import tandoor_host_record as record, tandoor_host_record_cache as cache


def encode(text):
    return base64.b64encode(text.encode()).decode()


class HostRecord(unittest.TestCase):
    def setUp(self):
        temp = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = temp / "app"
        self.scratch = temp / "scratch"
        self.cache = temp / "cache"
        self.root.mkdir()
        self.scratch.mkdir(mode=0o700)
        self.enterContext(chdir(self.root))
        for path in (record.control.SOURCE, record.control.TEST):
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(Path(__file__).resolve().parents[2] / path, path)
        self.original = record.control.SOURCE.read_bytes()
        Path("fake-frigate").mkdir()
        Path("fake-frigate/build.gradle.kts").touch()
        Path("tandoor.lock").write_text("[compile :core-model@test debug release]\n[compile :fake-frigate@test]\n")
        for args in (["init"], ["add", "."], ["-c", "user.name=test", "-c", "user.email=test@example.org",
                                              "-c", "commit.gpgsign=false", "commit", "-m", "fixture"]):
            subprocess.run(["git", *args], capture_output=True, check=True)
        sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        self.out = self.root / "build/classes/tandoor"
        self.enterContext(patch.dict(os.environ, AXIOM_HOME=str(temp / "axiom"), GITHUB_SHA=sha,
                                     TANDOOR_OUT=str(self.out), SECRET="private",
                                     TANDOOR_REV="b" * 40, GITHUB_RUN_ID="21"))
        self.original_command = record.tools.command
        self.enterContext(patch.object(record.tools, "command", self.command))
        self.storage = self.enterContext(patch.object(record, "storage"))
        self.storage.restore.side_effect = lambda _, golden: golden.write_bytes(b"packed")
        self.actions = []
        self.fault = None

    def export(self, target, capture):
        rows, modules = [], []
        for module, task in (("core-model", "testAndroidHostTest"), ("fake-frigate", "test")):
            out = self.out / "debug" / (module + "@test")
            classes = out / "kotlin"
            classes.mkdir(parents=True, exist_ok=True)
            (classes / "Private.class").write_bytes(b"class")
            project = self.root / module
            launch = (f"workingDir={project}\njavaExecutable=/java\ntmpDir={out}/tmp\n"
                      f"testClassesDir={classes}\ntestFramework=junit4\nforkEvery=0")
            rows.append("\t".join((":" + module, task, str(project), str(classes),
                                   encode(f"java.io.tmpdir={out}/tmp"), "1g", encode(launch))))
            if capture:
                folder = out / "capture-results"
                folder.mkdir()
                failed = int(self.fault == "xml")
                (folder / "TEST-Private.xml").write_text(
                    f'<testsuite tests="1" errors="0" failures="{failed}" skipped="0">'
                    '<testcase classname="Private" name="one"/></testsuite>')
                modules.append(dict(module=":" + module, same=False, xml=str(folder), passed=1, failed=0, skipped=0))
        if self.fault == "manifest" and target.name == "edited.tsv":
            rows.reverse()
        target.write_text("\n".join(rows))
        return modules

    def command(self, root, env, args, stdout=subprocess.DEVNULL):
        if args[0] == "git":
            return self.original_command(root, env, args, stdout)
        self.assertEqual(root, self.root)
        self.assertNotIn("SECRET", env)
        self.assertEqual(env["TANDOOR_OUT"], str(self.out))
        action = args[1]
        self.actions.append(action)
        if args[0] == "tandoor":
            self.assertIn("--locked", args)
            self.assertIn("--once", args)
            self.assertIn("--json", args)
            self.assertEqual(args[args.index("--variant") + 1], "debug")
            if action == "test":
                self.assertIn("--again", args)
                folder = args[args.index("--capture-axiom") + 1]
                (folder / "witnesses").mkdir(parents=True)
                (folder / "witnesses/one").write_bytes(b"w")
                modules = self.export(folder / "classpaths.tsv", True)
                data = dict(ok=True, passed=2, failed=0, skipped=0, modules=modules)
            else:
                manifest = args[args.index("--output") + 1]
                self.export(manifest, False)
                data = dict(ok=True, testsRun=False, modulesPrepared=[":core-model@test", ":fake-frigate@test"])
                if self.fault == "prepare":
                    data["modulesPrepared"].pop()
            stdout.write(json.dumps(data).encode())
            return
        target = args[args.index("--out") + 1]
        if action in ("snapshot", "pack"):
            target.write_bytes(b"packed")
            return
        self.assertEqual(action, "select")
        self.assertEqual(args[args.index("--golden") + 1].read_bytes(), b"packed")
        edited = target.stem == "edited"
        self.assertEqual(edited, record.control.SOURCE.read_bytes() != self.original)
        if edited and self.fault == "edit":
            raise ValueError("private")
        chosen = edited or (self.fault == "clean" and target.stem == "clean")
        target.write_text(record.control.EXPECTED if chosen else "")
        reasons = args[args.index("--reasons-out") + 1]
        reasons.write_text("tasks\treason\tlane\tselected\thistorical_us\n"
                           + ("private\tcode-change\tfast\t1\t1\n" if chosen and self.fault != "reason" else ""))

    def execute(self, mode, expected):
        log = StringIO()
        with redirect_stderr(log), redirect_stdout(log):
            code = record.main([mode, str(self.scratch), str(self.cache)])
        self.assertEqual(record.control.SOURCE.read_bytes(), self.original)
        self.assertNotIn("private", log.getvalue())
        self.assertNotIn(record.control.EXPECTED, log.getvalue())
        self.assertEqual(code, expected)
        if expected:
            self.storage.save.assert_not_called()
            self.storage.compare.assert_not_called()

    def test_record_after_clean_selection(self):
        self.execute("record", 0)
        self.assertEqual(self.actions, ["test", "snapshot", "pack"] + ["prepare-axiom", "select"] * 3)
        self.storage.save.assert_called_once_with(self.cache, self.scratch / "golden.axb", set(), {record.control.EXPECTED})

    def test_replay_does_not_capture(self):
        self.execute("replay", 0)
        self.assertEqual(self.actions, ["prepare-axiom", "select"] * 3)
        self.storage.restore.assert_called_once_with(self.cache, self.scratch / "golden.axb")
        self.storage.compare.assert_called_once_with(self.cache, set(), {record.control.EXPECTED})
        self.storage.save.assert_not_called()

    def test_real_cache_across_fresh_runs(self):
        with patch.object(record, "storage", cache), patch.dict(
                os.environ, TANDOOR_REV="b" * 40, GITHUB_RUN_ID="42", GITHUB_REF="refs/heads/main",
                GITHUB_EVENT_NAME="workflow_dispatch", GITHUB_REPOSITORY="codeAbode87/HomeSafe"):
            self.execute("record", 0)
            self.assertEqual({p.name for p in self.cache.iterdir()}, {"golden.axb", "receipt.json"})
            self.scratch = self.scratch.with_name("replay")
            self.scratch.mkdir(mode=0o700)
            relocated = self.root.with_name("relocated")
            subprocess.run(["git", "clone", "--no-local", ".", relocated], check=True, capture_output=True)
            self.root = relocated
            self.out = relocated / "build/classes/tandoor"
            self.actions.clear()
            with chdir(relocated), patch.dict(os.environ, GITHUB_RUN_ID="43", TANDOOR_OUT=str(self.out)):
                self.execute("replay", 0)
            self.assertEqual(self.actions, ["prepare-axiom", "select"] * 3)

    def test_check_is_uncached(self):
        self.execute("check", 0)
        self.assertEqual(self.storage.mock_calls, [])

    def test_bad_capture_blocks_pack(self):
        self.fault = "xml"
        self.execute("record", 1)
        self.assertEqual(self.actions, ["test"])

    def test_no_publish_on_incomplete_preparation(self):
        self.fault = "prepare"
        self.execute("record", 1)

    def test_no_publish_on_manifest_drift(self):
        self.fault = "manifest"
        self.execute("record", 1)

    def test_no_publish_on_reason_mismatch(self):
        self.fault = "reason"
        self.execute("record", 1)

    def test_restore_after_selection_failure(self):
        self.fault = "edit"
        self.execute("record", 1)

    def test_reject_stale_or_redirected_files(self):
        self.out.mkdir(parents=True)
        self.execute("record", 1)
        self.assertFalse(self.actions)
        shutil.rmtree(self.root / "build")
        (self.scratch / "golden.axb").symlink_to(self.scratch / "missing")
        self.execute("record", 1)
        self.assertFalse(self.actions)

    def test_restored_clean_selection_must_match(self):
        self.fault = "clean"
        self.execute("record", 1)
        self.assertEqual(self.actions.count("select"), 3)
