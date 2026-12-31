"""Compiled outputs that cross CI runs: what is carried, how it is checked, and what is deleted."""
from contextlib import redirect_stderr, redirect_stdout
import io
import hashlib
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts.ci import output_caches as cleanup
from scripts.ci import tandoor_outputs as outputs
from scripts.ci import tandoor_outputs_check as checks
from scripts.ci import tandoor_stability_native as stability
from scripts.ci.tandoor_stability import MODULES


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

    def test_merge_adds_only_what_is_missing(self):
        actions, more = self.root / "actions", self.root / "more"
        self.entry(actions, "a", notes=["mine"])
        kept = self.entry(actions, "b").read_text()
        self.entry(more, "b", notes=["other"])
        self.entry(more, "c", content="d")
        (more / "ac/cc/name").write_text("no digest")
        with self.assertRaisesRegex(ValueError, "more than"):
            outputs.merge(more, actions, 3)
        self.assertEqual(outputs.results(actions).keys(), {"a" * 64, "b" * 64})
        outputs.merge(more, actions, 10**6)
        self.assertEqual(outputs.results(actions).keys(), {"a" * 64, "b" * 64, "c" * 64})
        self.assertEqual((actions / "ac/bb" / ("b" * 64)).read_text(), kept)
        self.assertFalse((actions / "ac/cc/name").exists())
        # What another folder lacks can be taken alone. These two share their blob.
        self.assertEqual(outputs.transfer(actions, self.root / "new", without=more)[0], 1)
        self.assertEqual(outputs.results(self.root / "new").keys(), {"a" * 64})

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
                   patch.object(checks, "packed", return_value=10**6), patch.object(checks, "add_analyzer", self.analyzer))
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

    def analyzer(self, source, sha, engine, output, classes, full, say):
        self.assertTrue(any(outputs.entries(output)))
        self.saved.append((sha, classes, full))
        self.entry(output, "f", content="analyzed")
        return "Reports are saved."

    def check(self, **options):
        checks.check("debug", self.root, self.root, "main", self.root / "output", say=self.said.append, **options)

    def test_push_builds_once_from_nothing(self):
        self.check()
        self.assertEqual(self.builds, [("main", False, True)])
        self.assertEqual(self.saved, [("main", {"app": "classes"}, False)])
        self.assertIn("Reports are saved.", self.said[-1])
        self.assertIn("4 files,", self.said[-1])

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

    def test_a_bad_entry_of_an_analyzed_module_fails(self):
        self.entry(self.earlier, "f", content="another report")
        with self.assertRaisesRegex(checks.Mismatch, "1 kotlin"):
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


class Analyzer(Scratch):
    """main also saves the modules as the stability analyzer compiles them, if their classes are those of its clean build."""
    def setUp(self):
        super().setUp()
        self.output = self.root / "output"
        self.entry(self.output, "a")
        self.classes = {Path(module).name: module for module in (*MODULES, "icons")}
        self.runs, self.said = [], []
        self.change = lambda number, classes, reports: None
        self.analyzed = ("app", "shared", checks.ANALYZED)
        self.lost = ()

    def analyze(self, source, sha, engine, start, new=None):
        """As if a composable of finance and a body in :shared were edited in the second and third build."""
        self.assertEqual(start, self.output)
        self.runs.append((sha, len(outputs.results(start))))
        classes, reports = dict(self.classes), {module: module.encode() for module in MODULES}
        if sha == "edited":
            classes.update(finance="edited", shared="edited")
            reports[checks.ANALYZED] = b"edited"
        self.change(len(self.runs), classes, reports)
        if new is not None:
            for number, module in enumerate(MODULES):
                if module not in self.lost:
                    self.result(new, f"{number:064x}", module, reports[module])
        return 1, classes, reports, self.analyzed if len(self.runs) == 3 else MODULES

    @staticmethod
    def result(actions, key, module, report):
        blob = hashlib.sha256(report).hexdigest()
        path = f"{stability.FOLDER}/{stability.REPORT}"
        body = json.dumps({"key": key, "files": [["kotlin/A.class", 0, "0" * 64], [path, len(report), blob]], "dirs": []})
        for kind, name, data in (("ac", key, f"{'1' * 64}\nkotlin {blob} {len(report)}\n{body}".encode()), ("cas", blob, report)):
            file = actions / kind / name[:2] / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(data)

    def add(self, full=False):
        self.edits = []

        def edit(source, sha, project, folder, added, body):
            self.edits.append((folder, added, body))
            return "edited"
        with patch.object(checks, "analyze", self.analyze), patch.object(checks, "edit", edit), \
                redirect_stdout(io.StringIO()) as out:
            self.note = checks.add_analyzer(self.root, "main", self.root, self.output, self.classes, full, self.said.append)
        return out.getvalue()

    def test_a_push_analyzes_once_and_adds_the_results(self):
        self.add()
        self.assertEqual(self.runs, [("main", 1)])
        self.assertEqual(len(outputs.results(self.output)), 12)
        self.assertEqual(len(checks.kept_reports(self.output)), 11)
        self.assertIn("11 modules were also compiled", self.note)

    def test_a_night_compares_two_edits_analyzed_in_full_and_from_the_saved_results(self):
        self.add(full=True)
        # The full analysis starts before the analyzer's results are there.
        self.assertEqual(self.runs, [("main", 1), ("edited", 1), ("edited", 12)])
        self.assertEqual(self.edits, [(checks.ANALYZED + "/src/commonMain/kotlin", checks.COMPOSABLE, True)])
        self.assertIn("| The same edits, from those outputs | 1 | 3 of 11 modules analyzed |", self.said)

    def test_nothing_is_added_if_the_analyzer_changes_a_class(self):
        self.change = lambda number, classes, reports: classes.update(kit="other")
        self.assertIn("::warning::The stability analyzer changed classes of kit,", self.add())
        self.assertEqual(len(outputs.results(self.output)), 1)

    def test_every_module_must_be_kept(self):
        self.lost = ("kit",)
        with self.assertRaisesRegex(ValueError, "didn't keep"):
            self.add()
        self.assertEqual(len(outputs.results(self.output)), 1)

    def test_reuse_must_give_the_same_and_be_real(self):
        def on(run, **changes):
            def change(number, classes, reports):
                if number in run:
                    reports.update({key: value for key, value in changes.items() if key in reports and isinstance(value, bytes)})
                    classes.update({key: value for key, value in changes.items() if isinstance(value, str)})
            return change
        some = self.analyzed
        for name, change, analyzed in (
                ("another report", on((3,), app=b"other"), some), ("another class", on((3,), app="other"), some),
                ("hidden composable", on((2, 3), **{checks.ANALYZED: checks.ANALYZED.encode()}), some),
                ("hidden body", on((2, 3), shared="shared"), some),
                ("nothing restored", on(()), MODULES), ("edit not analyzed", on(()), ("app", checks.ANALYZED))):
            with self.subTest(name=name), TemporaryDirectory(dir=self.root) as folder:
                self.output = Path(folder)
                self.entry(self.output, "a")
                self.change, self.analyzed = change, analyzed
                self.runs.clear()
                with self.assertRaises((checks.Mismatch, ValueError)):
                    self.add(full=True)
                self.assertEqual(len(self.runs), 3)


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
        with self.assertRaisesRegex(ValueError, "no function"):
            checks.edit(source, sha, self.root / "none", body=True)
        (file.parent / "B.kt").write_text("inline fun a() {\n}\nfun b() {\n}\n")
        (file.parent / "C.kt").write_text("fun c() = 1\nclass C {\n    private suspend fun d(a: Int): Int {\n        return a\n    }\n}\n")
        checks.git(source, "add", ".")
        checks.git(source, "commit", "--quiet", "--message", "more")
        checks.edit(source, checks.git(source, "rev-parse", "HEAD"), self.root / "body", body=True)
        self.assertEqual(checks.git(self.root / "body", "diff", "--name-only", "HEAD^"), f"{checks.EDITED}/A.kt\n{checks.EDITED}/C.kt")
        self.assertIn('fun d(a: Int): Int {\n        println("outputs check")\n        return a\n',
                      (self.root / "body" / checks.EDITED / "C.kt").read_text())


class Deleting(unittest.TestCase):
    CACHES = [dict(id=i, key=f"homesafe-tandoor-outputs-v1-{family}-Linux-x86_64-{i}", size_in_bytes=10**9,
                   created_at=f"2026-12-{day:02}T00:00:00Z")
              for i, (family, day) in enumerate([("debug", 3), ("debug", 1), ("benchmarkRelease", 1), ("debug", 4),
                                                ("lint", 1), ("lint", 2), ("lint", 5)])]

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
        self.assertEqual(self.run_with(False), ([1, 4, 107, 100], 0))

    def test_distrust_deletes_every_output_and_nothing_else(self):
        deleted, failed = self.run_with(True, failing={0})
        self.assertEqual((sorted(deleted), failed), ([1, 2, 3, 4, 5, 6, *range(100, 108)], 1))


if __name__ == "__main__":
    unittest.main()
