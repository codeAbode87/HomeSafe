"""Private native device baseline round trips with no APK or emulator."""
import contextlib
import io
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from scripts.ci import tandoor_device_cache as cache
from scripts.ci import test_tandoor_device_snapshot as fixture
from scripts.ci.test_tandoor_device_parity import SHA


class DeviceCache(unittest.TestCase):
    def setUp(self):
        self.record = fixture.DeviceSnapshot()
        self.addCleanup(self.record.doCleanups)
        self.record.setUp()
        self.cache = Path("cache")
        self.out = Path("plan")
        self.ids = self.record.ids
        self.enterContext(patch.object(cache.snapshot, "invoke", side_effect=lambda name, *_:
                                       SHA if name == "git" else cache.VERSION))
        self.probe = self.enterContext(patch.object(cache.snapshot, "probe_suite", side_effect=self.pack))
        self.enterContext(patch.object(cache, "stage", side_effect=contextlib.nullcontext))
        self.select = self.enterContext(patch.object(cache.snapshot, "select", return_value=set()))

    def pack(self, binary, suite, files, seen, known, *, packed_out):
        packed_out.write_text(suite)
        return (known if suite == "app" else set()), set()

    def command(self, mode, expected=0, sha=SHA):
        args = [mode, "--cache", str(self.cache), "--sha", sha]
        if mode == "save":
            args += ["--scratch", str(self.record.scratch), "--started-ns", str(self.record.started)]
        else:
            args += ["--out", str(self.out)]
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
            self.assertEqual(cache.main(args), expected)
        self.assertNotIn("Private", stream.getvalue())
        if expected:
            self.assertFalse(self.out.exists())
        else:
            return json.loads(stream.getvalue())

    def test_private_plan_matches_runner_and_preserves_always_cases(self):
        self.assertEqual(self.command("save"), dict(suites=6, tests=7, always=3))
        self.assertEqual(self.cache.stat().st_mode & 0o777, 0o700)
        self.assertTrue(all(p.stat().st_mode & 0o777 == 0o600 for p in self.cache.iterdir()))
        chosen = self.ids["core-data", "first"]
        self.select.side_effect = lambda binary, suite, packed, known: {chosen} if chosen in known else set()
        self.assertEqual(self.command("replay")["selected"], 4)
        self.assertEqual(self.select.call_count, 6)
        selected, index = self.out / "selected.txt", self.out / "suites.tsv"
        self.assertEqual(set(selected.read_text().splitlines()), {
            self.ids["app", "first"], self.ids["e2e", "first"], self.ids["shared", "second"], chosen})
        with contextlib.redirect_stdout(io.StringIO()):
            chosen, skipped = cache.runner.only_selected([(s, "", "", []) for s in cache.inventory()],
                                                          selected, index, native=True)
        self.assertEqual({s for s, *_ in chosen}, {"app", "shared", "core-data", "e2e"})
        self.assertGreater(skipped, 0)

    def test_cache_integrity_revision_and_permissions(self):
        self.command("save")
        self.command("replay", 1, "b" * 40)
        for path in self.cache.iterdir():
            original = path.read_bytes()
            path.write_bytes(original + b"x")
            self.command("replay", 1)
            path.write_bytes(original)
        self.cache.chmod(0o755)
        self.command("replay", 1)
        self.cache.chmod(0o700)
        (self.cache / "link").symlink_to("shared.axb")
        self.command("replay", 1)
        self.select.assert_not_called()

    def test_incompatible_lock_or_new_classes_preserve_full_run(self):
        self.command("save")
        lock = Path("tandoor.lock")
        data = lock.read_bytes()
        lock.write_bytes(data + b"\n")
        self.command("replay", 2)
        lock.write_bytes(data)
        path = Path(".tandoor/debug/shared@androidTest/kotlin/New.class")
        path.write_bytes(b"\xca\xfe\xba\xbe")
        self.command("replay", 2)
        self.select.assert_not_called()

    def test_previously_unrecorded_helper_gaining_test_requires_full_run(self):
        helper = Path(".tandoor/debug/shared@androidTest/kotlin/Helper.class")
        helper.write_bytes(b"\xca\xfe\xba\xbe")
        self.command("save")
        helper.write_bytes(helper.read_bytes() + b"Lorg/junit/Test;")
        self.command("replay", 2)
        self.select.assert_not_called()

    def test_changed_test_compilation_expands_suite(self):
        self.command("save")
        path = Path(".tandoor/debug/shared@androidTest/kotlin/Privateshared.class")
        path.write_bytes(path.read_bytes() + b"newmethod")
        self.command("replay")
        self.assertIn(self.record.test, (self.out / "selected.txt").read_text().splitlines())

    def test_failed_snapshot_or_foreign_selection_never_published(self):
        self.probe.side_effect = ValueError("Private")
        self.command("save", 1)
        self.assertFalse(self.cache.exists())
        self.probe.side_effect = self.pack
        self.command("save")
        self.select.return_value = {"Private#unknown"}
        self.command("replay", 1)


@unittest.skipUnless(os.environ.get("AXIOM_DEVICE_TEST_BIN"), "requires Axiom 0.14.0")
class PackedReplay(unittest.TestCase):
    def test_persisted_golden_selects_a_changed_method(self):
        staged = fixture.staging.DeviceStage()
        self.addCleanup(staged.doCleanups)
        staged.setUp()
        binary = Path(os.environ["AXIOM_DEVICE_TEST_BIN"])
        invoke = cache.snapshot.invoke

        def run(tool, *args):
            if tool == "git":
                return SHA
            return invoke(binary if tool == "axiom" else tool, *args)

        suite = Path("Suite.java")
        suite.write_text("package demo; public class Suite { public void first() {} }")
        invoke("javac", "-d", staged.test.parents[1], suite)

        def compile_value(value):
            shared = Path("Shared.java")
            shared.write_text(f"package demo; public class Shared {{ public int value() {{return {value};}} }}")
            invoke("javac", "-d", staged.prod.parents[1], shared)

        compile_value(1)
        test, smoke = "demo.Suite#first", "Instrument#launch"
        witness = Path("shared-12.jsonl")
        witness.write_text(fixture.witness(test))
        names = ["e2e", "shared"]
        recorded = (names, {smoke: "e2e", test: "shared"}, {"shared": [witness], "e2e": []},
                    {"shared": {test}, "e2e": set()}, {smoke})
        real_stage = cache.stage
        with (patch.object(cache.snapshot, "invoke", side_effect=run),
              patch.object(cache, "inventory", return_value=names),
              patch.object(cache.snapshot, "evidence", return_value=recorded),
              patch.object(cache.snapshot, "stage", side_effect=lambda suite: real_stage("shared")),
              patch.object(cache, "stage", side_effect=lambda suite: real_stage("shared"))):
            cache.save(Path("cache"), SHA, Path("scratch"), 1)
            cache.replay(Path("cache"), SHA, Path("unchanged"))
            self.assertEqual(Path("unchanged/selected.txt").read_text().splitlines(), [smoke])
            compile_value(2)
            cache.replay(Path("cache"), SHA, Path("changed"))
            self.assertEqual(set(Path("changed/selected.txt").read_text().splitlines()), {test, smoke})
