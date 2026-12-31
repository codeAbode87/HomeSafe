"""main keeps lint's results only from a clean run, and a night proves that reuse gives the same reports."""
from contextlib import redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts.ci import tandoor_greenlight as greenlight
from scripts.ci import tandoor_outputs as outputs
from scripts.ci import tandoor_outputs_lint as lint


class SavedLint(unittest.TestCase):
    """With a Tandoor that keeps one result for each module, as the real one does."""
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.tmp = Path(scratch.name).resolve()
        self.root, self.store, self.output = self.tmp / "app", self.tmp / "store", self.tmp / "output"
        self.source = self.root / lint.EDITED / "A.kt"
        self.source.parent.mkdir(parents=True)
        self.source.write_text("package a\n")
        self.store.mkdir()
        self.home = self.tmp / "home"
        self.runs, self.said = [], []
        self.missing = False
        self.lost = ()
        self.wrong = lambda number, module: False
        for item in (patch.object(lint, "compile_hosts", self.hosts), patch.object(greenlight, "offline", self.offline),
                     patch.object(greenlight, "online", self.online), patch.object(lint, "packed", return_value=10**6),
                     patch.dict(os.environ, HOME=str(self.home), RUNNER_TEMP=str(self.tmp))):
            item.start()
            self.addCleanup(item.stop)

    def hosts(self, root):
        (root / ".tandoor/debug").mkdir(parents=True)
        self.runs.append("hosts")

    def offline(self, root, env=None):
        self.runs.append("offline")
        if self.missing:
            self.missing = False
            raise greenlight.Missing("a-1.0.aar")
        return self.lint(root, (env or os.environ).get("TANDOOR_CACHE") != "off")

    def online(self, root, env=None):
        self.runs.append("online")
        self.assertEqual(env["TANDOOR_CACHE"], "off")
        (self.home / ".android/cache").mkdir(parents=True, exist_ok=True)
        (self.home / ".android/cache/heard").write_text("news")
        return self.lint(root, False)

    def lint(self, root, cache):
        heard = (self.home / ".android/cache/heard").exists()
        reused, rows, number = 0, [], len(self.runs)
        for module in sorted(greenlight.MODULES):
            edited = module in ("atlas", "app", "androidApp") and self.source.read_text() != "package a\n"
            key = hashlib.sha256(f"{module} {edited} {heard}".encode()).hexdigest()
            kept = self.store / "actions/ac" / key[:2] / key
            text = '<issues><issue id="LintBaseline" severity="Hint" message="1"/></issues>' + "<!-- edited -->" * edited
            if cache and kept.exists():
                reused += 1
            elif cache and module not in self.lost:
                kept.parent.mkdir(parents=True, exist_ok=True)
                blob = hashlib.sha256(text.encode()).hexdigest()
                kept.write_text(f"{'1' * 64}\nlint {blob} {len(text)}\n" + json.dumps(
                    {"key": key, "files": [["results.xml", len(text), blob]], "dirs": []}))
                (self.store / "actions/cas" / blob[:2]).mkdir(parents=True, exist_ok=True)
                (self.store / "actions/cas" / blob[:2] / blob).write_text(text)
            folder = root / ".tandoor/debug" / module / "lint"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "results.xml").write_text(text + "<!-- wrong -->" * self.wrong(number, module))
            rows.append({"module": ":" + module, "ok": True, "files": [str(folder / "results.xml")]})
        return {"ok": True, "vital": False, "reused": reused, "warnings": [], "reports": rows}

    def check(self, **options):
        with redirect_stdout(io.StringIO()):
            lint.check(self.root, self.store, self.output, say=self.said.append, **options)

    def test_a_push_lints_once_from_nothing(self):
        self.check()
        self.assertEqual(self.runs, ["hosts", "offline"])
        self.assertEqual(len(outputs.results(self.output)), 17)
        self.assertRegex(self.said[1], r"^\| Clean \| \d+ \| 0 of 17 \|$")

    def test_a_missing_library_is_fetched_and_what_lint_heard_forgotten(self):
        self.missing = True
        self.check()
        self.assertEqual(self.runs, ["hosts", "offline", "online", "offline"])
        self.assertFalse((self.home / ".android/cache").exists())
        first = outputs.results(self.output)
        # The same keys as on a runner that needed nothing.
        shutil.rmtree(self.root / ".tandoor")
        shutil.rmtree(self.store / "actions")
        self.output = self.tmp / "second"
        self.check()
        self.assertEqual(outputs.results(self.output), first)

    def test_what_the_runner_image_had_heard_stays(self):
        old = self.home / ".android/cache/old"
        old.parent.mkdir(parents=True)
        old.write_text("image")
        self.missing = True
        self.check()
        self.assertEqual([path.name for path in old.parent.iterdir()], ["old"])

    def test_a_night_reuses_all_then_all_but_an_edit(self):
        self.check(full=True)
        self.assertEqual(self.runs, ["hosts", "offline", "hosts", "offline", "offline", "offline"])
        self.assertRegex(self.said[2], r"^\| From the saved results \| \d+ \| 17 of 17 \|$")
        self.assertRegex(self.said[3], r"14 of 17 \|$")
        self.assertRegex(self.said[4], r" 0 of 17 \|$")
        self.assertEqual(self.source.read_text(), "package a\n")
        # Nothing made after the clean run is saved.
        self.assertEqual(len(outputs.results(self.output)), 17)

    def test_any_difference_fails(self):
        for number in (4, 5, 6):
            with self.subTest(number=number), self.assertRaises(lint.Mismatch):
                self.wrong = lambda run, module: run == number and module == "kit"
                self.runs.clear()
                for path in (self.root / ".tandoor", self.store / "actions", self.output):
                    shutil.rmtree(path, ignore_errors=True)
                self.check(full=True)
            self.assertEqual(self.source.read_text(), "package a\n")

    def test_a_saved_result_that_differs_fails(self):
        self.check()
        name = min(name for name in outputs.entries(self.output) if name.parts[0] == "ac")
        earlier = self.tmp / "earlier"
        outputs.transfer(self.output, earlier)
        text = (earlier / name).read_text()
        for path in (self.root / ".tandoor", self.store / "actions", self.output):
            shutil.rmtree(path)
        (earlier / name).write_text(text.replace('"results.xml", ', '"results.xml", 1'))
        with self.assertRaises(lint.Mismatch):
            self.check(restored=earlier)

    def test_a_run_that_is_not_clean_or_not_kept_fails(self):
        self.lost = ("kit",)
        with self.assertRaisesRegex(ValueError, "kept only 16"):
            self.check()
        self.assertFalse(self.output.exists())
        with self.assertRaisesRegex(ValueError, "clean checkout"):
            self.check()
        shutil.rmtree(self.root / ".tandoor")
        with self.assertRaisesRegex(ValueError, "without an action cache"):
            self.check()

    def test_reuse_on_the_clean_run_fails(self):
        real = self.lint
        with patch.object(self, "lint", lambda root, cache: dict(real(root, cache), reused=1)), \
                self.assertRaisesRegex(ValueError, "clean run reused"):
            self.check()


if __name__ == "__main__":
    unittest.main()
