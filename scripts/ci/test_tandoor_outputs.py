"""Compiled outputs that cross CI runs: what is carried, how it is checked, and what is deleted."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts.ci import output_caches as cleanup
from scripts.ci import tandoor_outputs as outputs
from scripts.ci import tandoor_outputs_check as checks
from scripts.ci import tandoor_stability_reuse as reuse
from scripts.ci.tandoor_stability import MODULES, ROOT


class Scratch(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()

    def entry(self, actions, letter, content="classes", notes=()):
        """One result as the engine writes it: a manifest and the bytes it names."""
        key, blob = letter * 64, content[0] * 64 if content[0] in "abcdef" else "0" * 64
        body = json.dumps({"key": key, "files": [["A.class", len(content), blob]], "dirs": [], "notes": list(notes)})
        for kind, name, text in (("ac", key, f"{'1' * 64}\nkotlin {blob} {len(content)}\n{body}"), ("cas", blob, content)):
            path = actions / kind / name[:2] / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        return actions / "ac" / key[:2] / key


class Carrying(Scratch):
    def test_key_follows_the_engine_the_jdk_and_the_family(self):
        engine, java = self.root / "tandoor", self.root / "jdk"
        for path in (engine / "engine/target/release/tandoor", java / "release", java / "lib/modules"):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("1")
        first = outputs.prefix("debug", engine, java)
        self.assertRegex(first, r"^homesafe-tandoor-outputs-v1-debug-\w+-\w+-[0-9a-f]{16}-[0-9a-f]{16}-$")
        found = {first, outputs.prefix("benchmarkRelease", engine, java)}
        for path in (engine / "engine/target/release/tandoor", java / "release", java / "lib/modules"):
            path.write_text("2")
            found.add(outputs.prefix("debug", engine, java))
        self.assertEqual(len(found), 5)
        with self.assertRaises(ValueError):
            outputs.prefix("release", engine, java)

    def test_only_entries_of_the_cache_are_carried(self):
        source = self.root / "source"
        manifest = self.entry(source, "a")
        good = set(outputs.entries(source))
        self.assertEqual(len(good), 2)
        (source / "lock").write_text("")
        (source / "tmp").mkdir()
        (source / "tmp/half").write_text("half")
        (source / "ac/aa/name").write_text("no digest")
        (source / "ac/bb").mkdir()
        (source / "ac/bb" / ("c" * 64)).write_text("wrong folder")
        (source / "ac/dd").symlink_to(manifest.parent)
        (source / "ac/aa" / ("aa" + "e" * 62)).symlink_to(manifest)
        (source / "ac/aa" / ("aa" + "f" * 62)).write_text("linked twice")
        (source / "elsewhere").hardlink_to(source / "ac/aa" / ("aa" + "f" * 62))
        store = self.root / "store/actions"
        self.assertEqual(outputs.transfer(source, store)[0], 2)
        self.assertEqual({p.relative_to(store) for p in store.rglob("*") if p.is_file()}, good)
        with self.assertRaises(ValueError):
            outputs.transfer(source, store)

    def test_nothing_restored_leaves_an_empty_store_and_too_much_is_not_saved(self):
        self.assertEqual(outputs.transfer(self.root / "missing", self.root / "store/actions"), (0, 0))
        self.assertFalse((self.root / "store").exists())
        self.entry(self.root / "source", "a")
        with self.assertRaisesRegex(ValueError, "more than"):
            outputs.transfer(self.root / "source", self.root / "kept", limit=3)
        self.assertFalse((self.root / "kept").exists())

    def test_place_moves_into_the_home_store(self):
        self.entry(self.root / "source", "a")
        with patch.dict("os.environ", HOME=str(self.root)), redirect_stdout(io.StringIO()) as out:
            outputs.main(["place", str(self.root / "source"), "~/.cache/tandoor"])
        self.assertIn("Placed 2 files", out.getvalue())
        self.assertEqual(len(list(outputs.entries(self.root / ".cache/tandoor/actions"))), 2)
        self.assertEqual(list(outputs.entries(self.root / "source")), [])


class Checking(Scratch):
    def setUp(self):
        super().setUp()
        self.builds, self.whole, self.said, self.saved = [], [], [], []
        self.wrong = lambda number, start: False
        self.earlier = self.root / "earlier"
        patches = (patch.dict(checks.BUILD, debug=self.build), patch.object(checks, "edit", return_value="edited"),
                   patch.object(checks, "packed", return_value=10**6), patch.object(checks, "save_reports", self.reports))
        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def build(self, source, sha, work, store, engine, everything, whole):
        restored = any(outputs.entries(store / "actions"))
        self.builds.append((sha, restored, everything))
        self.whole.append(whole)
        (work / "head.apk").write_text(sha)
        if not restored:
            self.entry(store / "actions", "a")
        apk = sha + ("!" if self.wrong(len(self.builds), restored) else "")
        steps = [{"step": ":kit kotlin", "why": checks.RESTORED if restored else "first time", "seconds": 3.0}]
        compiled = not restored or sha == "edited"
        steps.append({"step": ":shared kotlin", "why": "first time" if compiled else checks.RESTORED, "seconds": 5.0})
        return checks.Built(1, steps, {"androidApp": apk}, {"app": "classes"})

    def reports(self, source, sha, engine, output, classes, earlier, full, say):
        # After the comparison of outputs, and from this build's own.
        self.assertTrue(any(outputs.entries(output)))
        self.saved.append((sha, classes, earlier, full))
        return "Reports are saved."

    def check(self, **options):
        checks.check("debug", self.root, self.root, "main", self.root / "output", say=self.said.append, **options)

    def test_push_builds_once_from_nothing(self):
        self.check()
        self.assertEqual(self.builds, [("main", False, True)])
        self.assertEqual(self.saved, [("main", {"app": "classes"}, None, False)])
        self.assertIn("Reports are saved.", self.said[-1])
        self.assertEqual(len(list(outputs.entries(self.root / "output"))), 2)

    def test_night_also_builds_from_what_main_saved_unchanged_and_edited(self):
        self.entry(self.earlier, "a", notes=["warnings may differ"])
        self.check(restored=self.earlier, full=True)
        self.assertEqual(self.builds, [("main", False, True), ("main", True, False), ("edited", False, False),
                                       ("edited", True, False)])
        # One build keeps what the fingerprint leaves out, and must make the same APK.
        self.assertEqual(self.whole, [False, True, False, False])
        self.assertIn("| From main's outputs | 1 | 2 of 2 |", self.said)
        self.assertIn("| The same edit, from those outputs | 1 | 1 of 2 |", self.said)

    def test_the_kept_apk_is_the_checked_clean_one(self):
        kept = self.root / "startup-saved.apk"
        with self.assertRaisesRegex(ValueError, "not the one"):
            self.check(apk=kept)
        with patch.object(checks, "sha256", return_value="main"), TemporaryDirectory(dir=self.root) as folder:
            checks.check("debug", self.root, self.root, "main", Path(folder) / "output", full=True, apk=kept, say=self.said.append)
        self.assertEqual(kept.read_text(), "main")
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            checks.main(["--family", "debug", "--engine", ".", "--sha", "a", "--output", "b", "--apk", "c"])

    def test_without_an_earlier_entry_the_clean_outputs_are_tried(self):
        self.check(restored=self.earlier, full=True)
        self.assertIn("| From the clean build's outputs | 1 | 2 of 2 |", self.said)

    def test_a_bad_entry_fails(self):
        self.entry(self.earlier, "a", content="bad")
        with self.assertRaisesRegex(checks.Mismatch, "1 kotlin\n  kotlin A.class: 7 bytes here, 3 saved, 1 lines only here"):
            self.check(restored=self.earlier)

    def test_only_the_log_that_varies_between_clean_builds_may_differ(self):
        def result(kind, blob, **files):
            return {"key": (kind, blob, [[f"r8/{n}.txt", len(text), text] for n, text in files.items()], [])}
        clean = result("shrink", "1", resources="a", mapping="b")
        for saved, same in ((result("shrink", "2", resources="other", mapping="b"), True),
                            (result("shrink", "2", resources="a", mapping="c"), False),
                            (result("shrink", "2", resources="other", mapping="c"), False),
                            (result("shrink", "2", mapping="b"), False),
                            (result("kotlin", "2", resources="other", mapping="b"), False)):
            mine = clean if saved["key"][0] == "shrink" else result("kotlin", "1", resources="a", mapping="b")
            with self.subTest(saved=saved), patch.object(outputs, "results", side_effect=[mine, saved]):
                if same:
                    self.assertEqual(checks.compare(self.root, self.root), (1, 1))
                else:
                    self.assertRaises(checks.Mismatch, checks.compare, self.root, self.root)

    def test_a_difference_is_described(self):
        said = lambda mine, saved: list(checks.describe({"r8/usage.txt": mine}, {"r8/usage.txt": saved}))
        self.assertEqual(said(b"a\nb\n", b"a\nb\n"), [])
        self.assertIn("the same lines in another order", *said(b"a\nb\n", b"b\na\n"))
        self.assertIn("1 lines only here and 1 only saved\n    here: b\n    saved: c", *said(b"a\nb\n", b"a\nc\n"))
        self.assertEqual(said(b"\0a", b"\0bc"), ["r8/usage.txt: 2 bytes here, 3 saved"])
        self.assertEqual(list(checks.describe({"a": b""}, {"b": b""})), ["a: only in this build", "b: only in the saved outputs"])

    def test_a_different_apk_fails_with_and_without_the_edit(self):
        for number in (2, 4):
            with self.subTest(number=number), TemporaryDirectory(dir=self.root) as folder:
                self.builds.clear()
                self.wrong = lambda count, restored: count == number
                with self.assertRaises(checks.Mismatch):
                    checks.check("debug", self.root, self.root, "main", Path(folder) / "output", full=True, say=self.said.append)

    def test_a_check_that_restored_nothing_or_compiled_no_edit_fails(self):
        with patch.object(checks, "RESTORED", "another reason"), patch.object(checks.Built, "restored", 0), \
                self.assertRaisesRegex(ValueError, "nothing was restored"):
            self.check(full=True)
        with patch.object(checks, "edit", return_value="main"), TemporaryDirectory(dir=self.root) as folder, \
                self.assertRaisesRegex(ValueError, "was not compiled"):
            checks.check("debug", self.root, self.root, "main", Path(folder) / "output", full=True, say=self.said.append)


class Reports(Scratch):
    """main saves the analyzer's reports only for the class files of its clean build."""
    def setUp(self):
        super().setUp()
        self.output, self.earlier = self.root / "output", self.root / "earlier"
        self.output.mkdir()
        self.earlier.mkdir()
        self.classes = {folder: folder for folder in reuse.models(ROOT)}
        self.runs, self.said = [], []
        self.change = lambda number, classes, reports: None

    def analyze(self, source, sha, engine, start, saved=None):
        """As if one composable of finance were edited in the second and third build."""
        self.runs.append((sha, saved))
        self.assertEqual(start, self.output)
        classes, reports = dict(self.classes), {module: self.report(module) for module in MODULES}
        if sha == "edited":
            classes["features/finance"] = "edited"
            reports["features/finance"] = self.report("edited")
        self.change(len(self.runs), classes, reports)
        modules = ("app", "features/finance") if saved else MODULES
        return 1, classes, reports, type("Made", (), {"modules": modules})

    @staticmethod
    def report(name):
        return json.dumps({"composables": [dict(qualifiedName=name, simpleName=name, visibility="public", returnType="Unit",
                                                skippable=True, restartable=True, parameters=[])]}).encode()

    def save(self, full=False):
        with patch.object(checks, "analyze", self.analyze), patch.object(checks, "edit", return_value="edited"), \
                redirect_stdout(io.StringIO()) as out:
            self.note = checks.save_reports(ROOT, "main", ROOT, self.output, self.classes, self.earlier, full,
                                            self.said.append)
        return out.getvalue()

    def test_a_push_analyzes_once_and_a_night_checks_an_edit_both_ways(self):
        self.save()
        self.assertEqual(self.runs, [("main", None)])
        self.assertIn("11 stability reports, 0 of them", self.note)
        saved = self.output / reuse.FOLDER
        self.assertEqual(set(reuse.plan(saved, ROOT)), set(MODULES))
        self.assertEqual(reuse.load(saved)[1:], (self.classes, {module: self.report(module) for module in MODULES}))
        # The next run finds the same.
        saved.rename(self.earlier / reuse.FOLDER)
        self.runs.clear()
        self.save(full=True)
        self.assertEqual(self.runs, [("main", None), ("edited", None), ("edited", saved)])
        self.assertIn("11 of them already saved", self.note)
        self.assertIn("| The same edit, with the saved reports | 1 | 2 of 11 modules analyzed |", self.said)

    def test_nothing_is_saved_if_the_analyzer_changes_a_class(self):
        self.change = lambda number, classes, reports: classes.update(kit="other")
        self.assertIn("::warning::The stability analyzer changed classes of kit,", self.save())
        self.assertFalse((self.output / reuse.FOLDER).exists())

    def test_other_reports_from_the_same_inputs_fail(self):
        self.save()
        (self.output / reuse.FOLDER).rename(self.earlier / reuse.FOLDER)
        self.change = lambda number, classes, reports: reports.update(kit=self.report("other"))
        with self.assertRaisesRegex(checks.Mismatch, "clean build's: kit$"):
            self.save()
        self.assertFalse((self.output / reuse.FOLDER).exists())
        # Other classes below it explain another report. :shared doesn't use :kit, so it is still compared.
        self.classes["kit"] = "new"
        self.save()
        self.assertIn("4 of them already saved", self.note)

    def test_an_edit_must_give_the_same_with_saved_reports_and_be_visible(self):
        def same(number, classes, reports):
            reports["features/finance"] = self.report("features/finance")
        for number, change in enumerate((
                (lambda n, classes, reports: reports.update(app=self.report("other")) if n == 3 else None),
                (lambda n, classes, reports: classes.update(app="other") if n == 3 else None), same)):
            self.change = change
            self.runs.clear()
            with self.subTest(number=number), self.assertRaises((checks.Mismatch, ValueError)):
                self.save(full=True)
            shutil.rmtree(self.output / reuse.FOLDER)


class Editing(Scratch):
    def test_edit_is_one_commit_on_a_private_clone(self):
        source = self.root / "source"
        file = source / checks.EDITED / "A.kt"
        file.parent.mkdir(parents=True)
        file.write_text("package a\n")
        checks.git(source, "init", "--quiet")
        checks.git(source, "add", ".")
        checks.git(source, "commit", "--quiet", "--message", "app")
        sha = checks.git(source, "rev-parse", "HEAD")
        edited = checks.edit(source, sha, self.root / "tree")
        self.assertEqual(checks.git(self.root / "tree", "rev-parse", edited + "^"), sha)
        self.assertEqual(checks.git(self.root / "tree", "diff", "--name-only", sha, edited), checks.EDITED + "/A.kt")
        self.assertEqual(file.read_text(), "package a\n")
        checks.edit(source, sha, self.root / "other", "shared", checks.COMPOSABLE)
        self.assertEqual((self.root / "other" / checks.EDITED / "A.kt").read_text(), f"package a\n\n{checks.COMPOSABLE}\n")


class Deleting(unittest.TestCase):
    CACHES = [dict(id=i, key=f"homesafe-tandoor-outputs-v1-{family}-Linux-x86_64-{i}", size_in_bytes=10**9,
                   created_at=f"2026-12-{day:02}T00:00:00Z")
              for i, (family, day) in enumerate([("debug", 3), ("debug", 1), ("benchmarkRelease", 1), ("debug", 4)])]

    APKS = [dict(id=100 + i, key=f"startup-apk-v{version}-{i}", size_in_bytes=10**8, created_at=f"2026-12-{day:02}T00:00:00Z")
            for i, (version, day) in enumerate([(2, 1), (3, 9), (3, 8), (3, 7), (3, 6), (3, 5), (3, 4), (1, 2)])]

    def run_with(self, everything, failing=()):
        deleted = []

        def api(*args):
            if args[0] == "--paginate":
                prefix = args[1].split("&ref=refs/heads/main&key=")[1]
                self.assertIn(prefix, ("homesafe-tandoor-outputs-", "startup-apk-"))
                others = [dict(self.CACHES[0], id=9, key="homesafe-tandoor-files-v1-Linux")]
                return "".join(json.dumps(cache) + "\n" for cache in
                               [c for c in self.CACHES + self.APKS if c["key"].startswith(prefix)] + others)
            self.assertEqual(args[:2], ("--method", "DELETE"))
            number = int(args[2].rsplit("/", 1)[1])
            if number in failing:
                raise subprocess.CalledProcessError(1, "gh")
            deleted.append(number)
            return ""

        with patch.object(cleanup, "api", api), redirect_stdout(io.StringIO()):
            return deleted, cleanup.main("owner/repo", everything)

    def test_keeps_the_two_newest_of_each_family_and_six_startup_apks(self):
        self.assertEqual(self.run_with(False), ([1, 107, 100], 0))

    def test_distrust_deletes_every_output_and_nothing_else(self):
        deleted, failed = self.run_with(True, failing={0})
        self.assertEqual((sorted(deleted), failed), ([1, 2, 3, *range(100, 108)], 1))


if __name__ == "__main__":
    unittest.main()
