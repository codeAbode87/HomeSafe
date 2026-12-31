"""Test local stability dump publication with synthetic reports and no builds."""
from contextlib import redirect_stderr
from io import StringIO
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts.ci import tandoor_stability as gate
from scripts.ci import tandoor_stability_dump as dump
from scripts.ci import tandoor_stability_export as export
from scripts.ci import tandoor_stability_native as native
from scripts.ci.test_tandoor_stability import BASE, CARD, RUNTIME, data


class NativeDump(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.target = self.root / "dump"
        self.checkout = self.root / "project"
        self.reports = self.root / "reports"
        self.reports.mkdir()
        self.marker = self.reports / "started"
        self.marker.touch()
        os.utime(self.marker, (1, 1))
        self.args = ["--sha", "a" * 40, "--jars", str(self.root), "--dump-dir", str(self.target)]
        for module in gate.MODULES:
            path = self.checkout / module / "stability" / (Path(module).name + ".stability")
            path.parent.mkdir(parents=True)
            path.write_text(BASE)
            (self.checkout / module / "tandoor.xdl").write_text(RUNTIME)
            report = self.reports / module / "stability-info.json"
            report.parent.mkdir(parents=True)
            report.write_text(data(dict(CARD, qualifiedName=Path(module).name + ".Card")))
        self.rows = list(gate.inputs(self.checkout, self.reports, self.marker))

    def test_complete_review_tree_preserves_regression_status(self):
        def build(checkout, env, lock, *, instrumented, output=None):
            if instrumented:
                os.utime(checkout.parent / "started", (1, 1))
                for module in gate.MODULES:
                    target = checkout / ".tandoor/debug" / Path(module).name / native.FOLDER / native.REPORT
                    target.parent.mkdir(parents=True)
                    target.write_bytes((self.reports / module / native.REPORT).read_bytes())
            return {}, [dict(step=f":{Path(module).name} kotlin", why="first time") for module in gate.MODULES]

        lock = self.checkout / "tandoor.lock"
        lock.write_bytes((gate.ROOT / "tandoor.lock").read_bytes())
        with (patch.object(gate, "ROOT", self.checkout), patch.object(native, "checked_clone", return_value=lock),
              patch.object(native, "artifact"), patch.object(native, "overlay"), patch.object(native, "build", build),
              patch.object(native.subprocess, "run"), patch.object(native, "verify_lock"),
              patch.object(gate, "compare", return_value=1) as compare):
            self.assertEqual(native.main(self.args), 1)
            self.assertEqual(compare.call_args.args[0], self.rows)
        files = set()
        for module in gate.MODULES:
            relative = Path(module) / "stability" / (Path(module).name + ".stability")
            files.add(relative)
            text = (self.reports / module / "stability-info.json").read_text()
            path = self.target / relative
            self.assertEqual(path.read_bytes(), dump.render(module, text))
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual((self.checkout / relative).read_text(), BASE)
        self.assertEqual(self.target.stat().st_mode & 0o777, 0o700)
        self.assertEqual({p.relative_to(self.target) for p in self.target.rglob("*") if p.is_file()}, files)

    def test_refuse_private_mode_and_unsafe_paths_before_build(self):
        link = self.root / "link"
        link.symlink_to(self.root)
        broken = self.root / "broken"
        broken.symlink_to(self.target)
        with patch.object(native, "artifact") as artifact:
            for path in (self.checkout, self.marker, broken, link / "dump", gate.ROOT / "new",
                         self.root / "missing" / "dump", Path("relative")):
                with self.subTest(path=path), self.assertRaises(ValueError):
                    native.main([*self.args[:-1], str(path)])
            with self.assertRaises(ValueError):
                native.main([*self.args, "--output", str(self.target)])
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as exc:
                native.main([*self.args, "--services-root", str(self.checkout)])
            self.assertEqual(exc.exception.code, 2)
            artifact.assert_not_called()
        self.assertFalse(self.target.exists())

    def test_reject_changed_stale_linked_or_unrenderable_last_report(self):
        report = self.reports / gate.MODULES[-1] / "stability-info.json"
        saved = self.root / "saved"
        report.rename(saved)
        for mode in ("malformed", "changed", "stale", "link", "hardlink", "unrenderable"):
            with self.subTest(mode=mode):
                if mode == "link":
                    report.symlink_to(saved)
                elif mode == "hardlink":
                    report.hardlink_to(saved)
                elif mode == "stale":
                    report.write_bytes(saved.read_bytes())
                    os.utime(report, (1, 1))
                elif mode == "unrenderable":
                    report.write_text(saved.read_text().replace('"public"', '"invalid"'))
                else:
                    report.write_text(data(CARD) if mode == "changed" else "{")
                with self.assertRaises(ValueError):
                    export.export(self.reports, self.marker, self.rows, self.target)
                report.unlink()
                self.assertFalse(self.target.exists())
                self.assertFalse(list(self.root.glob(".stability-*")))

    def test_interruption_cleans_stage_and_concurrent_empty_directory_wins(self):
        with patch.object(export, "publish", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            export.export(self.reports, self.marker, self.rows, self.target)
        self.assertFalse(self.target.exists())
        self.assertFalse(list(self.root.glob(".stability-*")))
        publish = export.publish

        def race(staged, target):
            target.mkdir()
            publish(staged, target)

        with patch.object(export, "publish", race), self.assertRaises(FileExistsError):
            export.export(self.reports, self.marker, self.rows, self.target)
        self.assertEqual(list(self.target.iterdir()), [])
        self.assertFalse(list(self.root.glob(".stability-*")))
