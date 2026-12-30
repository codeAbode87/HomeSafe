"""Offline baseline merge contract. Set PROFILE_TEST_ANDROIDX to a folder with both downloads for the real task."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

if __package__:
    from . import tandoor_baseline_merge as gate
else:
    import tandoor_baseline_merge as gate

PREFIX = "BaselineProfileGenerator_generate-"
SUFFIX = "-prof-2026-12-28-10-11-12.txt"
START = b"Ldemo/Z;\nSLdemo/Z;->b()V\n"
# A cold, hot and startup rule collide. The hot rule sorts first and wins.
BASE = b"Ldemo/A;\nLdemo/Z;->b()V\nHLdemo/Z;->b()V\n"
MERGED = b"Ldemo/A;\nLdemo/Z;\nHLdemo/Z;->b()V"


class Merge(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve()
        self.output = self.work / "capture"
        self.inputs = self.output / "inputs"
        self.inputs.mkdir(parents=True)
        self.startup = self.inputs / (PREFIX + "startup" + SUFFIX)
        self.startup.write_bytes(START)
        self.baseline = self.inputs / (PREFIX + "baseline" + SUFFIX)
        self.baseline.write_bytes(BASE)
        (self.output / "baseline-prof.txt").write_bytes(MERGED)
        (self.output / "startup-prof.txt").write_bytes(START.rstrip())
        self.env = {"JAVA_HOME": "/jdk", "PATH": "/bin", "PRIVATE": "must not inherit"}

    def compare(self):
        return gate.compare(self.work, self.env, self.output)

    def simulate(self, root, env, lib, plugin):
        self.assertEqual(gate.inventory(root / "dated"), {self.startup.name: START, self.baseline.name: BASE})
        self.assertEqual(root.stat().st_mode & 0o777, 0o700)
        merged = root / "merged"
        merged.mkdir()
        (merged / "baseline-prof.txt").write_bytes(MERGED)
        (merged / "startup-prof.txt").write_bytes(START.rstrip())

    def test_separate_private_merge_leaves_validated_originals(self):
        with patch.object(gate, "tools", return_value=(None, None)), patch.object(gate, "merge", self.simulate):
            self.assertEqual(set(self.compare()), {self.startup, self.baseline})
        self.assertEqual(self.startup.read_bytes(), START)
        self.assertEqual(self.baseline.read_bytes(), BASE)
        self.assertEqual(list(self.work.iterdir()), [self.output])

    def test_reject_corrupt_dated_inputs_before_running_plugin(self):
        for name in (None, "startup-prof.txt", self.startup.name.replace("12-28", "02-30"),
                     self.startup.name.replace("generate", "other")):
            with self.subTest(name=name):
                path = self.inputs / name if name else self.work / "outside"
                self.startup.rename(path)
                with self.assertRaises(ValueError):
                    gate.inventory(self.inputs)
                path.rename(self.startup)
        alias = self.inputs / self.startup.name.replace("12-28", "12-27")
        alias.write_bytes(START)
        with self.assertRaises(ValueError):
            gate.inventory(self.inputs)
        alias.unlink()
        self.startup.unlink()
        self.startup.symlink_to(self.baseline)
        with self.assertRaises(ValueError):
            gate.inventory(self.inputs)

    def test_reject_missing_or_tampered_downloads(self):
        with patch.object(gate, "merge") as run:
            with self.assertRaises(ValueError):
                self.compare()
            folder = self.work / "androidx"
            folder.mkdir()
            for name in gate.DOWNLOADS:
                (folder / name).write_bytes(b"changed")
            with self.assertRaises(ValueError):
                self.compare()
            run.assert_not_called()

    def test_downloads_are_checked_and_see_no_private_environment(self):
        def fetch(args, **options):
            self.assertIn("=https", args)
            self.assertEqual(set(options["env"]), {"HOME", "PATH"})
            Path(args[args.index("--output") + 1]).write_bytes(b"data")

        digest = "3a6eb0790f39ac87c94f3856b2dd2c5d110e6811602261a9a923d3bb23adc8b7"
        for checksum in (digest, "0" * 64):
            with self.subTest(checksum), patch.object(subprocess, "run", side_effect=fetch), \
                    patch.dict(gate.DOWNLOADS, {name: (url, checksum) for name, (url, _) in gate.DOWNLOADS.items()}):
                work = self.work / checksum[:4]
                work.mkdir()
                if checksum == digest:
                    gate.download(work, dict(self.env, HOME="/home"))
                    self.assertEqual({path.name for path in (work / "androidx").iterdir()}, set(gate.DOWNLOADS))
                else:
                    with self.assertRaises(ValueError):
                        gate.download(work, dict(self.env, HOME="/home"))

    def test_reject_output_difference_and_input_mutation(self):
        for target in ("merged/baseline-prof.txt", "merged/startup-prof.txt",
                       "dated/" + self.startup.name, self.baseline, self.output / "startup-prof.txt"):
            def change(root, *args):
                self.simulate(root, *args)
                with (root / target).open("ab") as stream:
                    stream.write(b"\n")

            with self.subTest(target=target), patch.object(gate, "tools", return_value=(None, None)), \
                    patch.object(gate, "merge", change), self.assertRaises(ValueError):
                self.compare()
            self.baseline.write_bytes(BASE)

    def test_child_logs_private_and_credentials_excluded(self):
        with patch.object(gate, "tools", return_value=(self.work, b"jar")), \
                patch.object(subprocess, "run") as run, self.assertRaisesRegex(ValueError, "^AndroidX baseline merge comparison failed$"):
            run.return_value.returncode = 1
            self.compare()
        args = run.call_args.kwargs
        self.assertEqual(set(args["env"]), {"HOME", "PATH"})
        for fd in ("stdin", "stdout", "stderr"):
            self.assertEqual(args[fd], subprocess.DEVNULL)

    @unittest.skipUnless(os.environ.get("PROFILE_TEST_ANDROIDX"), "requires both downloads")
    def test_real_androidx_merge(self):
        self.env = dict(JAVA_HOME=os.environ["JAVA_HOME"], PATH=os.environ["PATH"])
        folder = Path(os.environ["PROFILE_TEST_ANDROIDX"]).resolve()
        real = gate.tools
        with patch.object(gate, "tools", lambda _, root: real(folder, root)):
            self.assertEqual(set(self.compare()), {self.startup, self.baseline})
            self.baseline.unlink()
            (self.output / "baseline-prof.txt").write_bytes(START.rstrip())
            self.assertEqual(self.compare(), (self.startup,))
