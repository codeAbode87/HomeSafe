"""Offline two-run host evidence fixtures with a real local Git lock."""
import contextlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

if __package__:
    from . import tandoor_host_record_cache as store
else:
    import tandoor_host_record_cache as store


class Cache(unittest.TestCase):
    def git(self, *args):
        return subprocess.check_output(["git", *args], text=True).strip()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.parent = Path(temp.name).resolve()
        root = self.parent / "app"
        root.mkdir()
        self.enterContext(contextlib.chdir(root))
        self.lock = root / "tandoor.lock"
        self.lock.write_text("private lock\n")
        self.git("init", "-q")
        self.git("add", "tandoor.lock")
        self.git("-c", "user.name=test", "-c", "user.email=test@example.invalid", "commit",
                 "--no-gpg-sign", "-qm", "fixture")
        self.enterContext(patch.dict(os.environ, GITHUB_SHA=self.git("rev-parse", "HEAD"),
                                     GITHUB_EVENT_NAME="workflow_dispatch", GITHUB_REF="refs/heads/main",
                                     GITHUB_REPOSITORY="codeAbode87/HomeSafe", TANDOOR_REV="a" * 40,
                                     GITHUB_RUN_ID="123"))
        self.source = self.parent / "source.axb"
        self.source.write_bytes(b"synthetic packed data")
        self.cache = self.parent / "cache"
        self.copy = self.parent / "copy.axb"
        self.receipt = self.cache / "receipt.json"
        self.packed = self.cache / "golden.axb"
        self.before = {"Private#a", "Private#b"}
        self.after = self.before | {store.EXPECTED}

    def record(self):
        store.save(self.cache, self.source, self.before, self.after)
        os.environ["GITHUB_RUN_ID"] = "124"

    def reject_restore(self):
        with self.assertRaises((ValueError, OSError)):
            store.restore(self.cache, self.copy)
        self.assertFalse(os.path.lexists(self.copy))

    def test_private_cross_run_restore_and_selection_check(self):
        self.record()
        self.assertEqual(set(self.cache.iterdir()), {self.packed, self.receipt})
        for path in (self.cache, self.packed, self.receipt):
            self.assertEqual(path.stat().st_mode & 0o077, 0)
        text = self.receipt.read_text()
        for private in ("Private", store.EXPECTED, "private lock", "synthetic packed data", str(self.parent)):
            self.assertNotIn(private, text)
        store.restore(self.cache, self.copy)
        self.assertEqual(self.copy.read_bytes(), self.source.read_bytes())
        self.assertFalse(self.copy.samefile(self.packed))
        self.assertEqual(self.copy.stat().st_mode & 0o077, 0)
        store.compare(self.cache, self.before, self.after)
        for before, after in ((self.before, self.after | {"Private#extra"}),
                              ({"Private#a"}, self.after), (self.before, self.before)):
            with self.assertRaises(ValueError):
                store.compare(self.cache, before, after)

    def test_unambiguous_selection_digests_and_empty_baseline(self):
        a = {"a", "bc"}
        b = {"ab", "c"}
        self.assertNotEqual(store.selections(a, a | {store.EXPECTED}), store.selections(b, b | {store.EXPECTED}))
        self.before, self.after = set(), {store.EXPECTED}
        self.record()
        store.restore(self.cache, self.copy)
        store.compare(self.cache, set(), self.after)

    def test_file_checks_apply_to_same_run_readback_and_independent_replay(self):
        store.save(self.cache, self.source, self.before, self.after)
        store.validate_files(self.cache)
        self.reject_restore()  # This run can check the files but cannot claim a replay.
        os.environ["GITHUB_RUN_ID"] = "124"
        for path in (self.cache, self.packed, self.receipt):
            mode = path.stat().st_mode & 0o777
            for extra in (0o040, 0o002):
                path.chmod(mode | extra)
                with self.assertRaises(ValueError):
                    store.validate_files(self.cache)
                self.reject_restore()
            path.chmod(mode)
        store.restore(self.cache, self.copy)
        self.assertEqual(self.copy.read_bytes(), self.source.read_bytes())

    def test_wrong_context_and_same_run_replay(self):
        self.record()
        for key, value in (("GITHUB_EVENT_NAME", "pull_request"), ("GITHUB_REF", "refs/heads/feature"),
                           ("GITHUB_REPOSITORY", "other/HomeSafe"), ("GITHUB_SHA", "b" * 40),
                           ("GITHUB_RUN_ID", "123"), ("GITHUB_RUN_ID", "0123"), ("TANDOOR_REV", "b" * 40)):
            with self.subTest(key=key), patch.dict(os.environ, {key: value}):
                self.reject_restore()
        for name, event in enumerate(("pull_request", "schedule", "pull_request_target")):
            with patch.dict(os.environ, GITHUB_EVENT_NAME=event), self.assertRaises(ValueError):
                store.save(self.parent / f"fresh{name}", self.source, self.before, self.after)
        with patch.dict(os.environ, GITHUB_EVENT_NAME="push"):
            store.save(self.parent / "fresh", self.source, self.before, self.after)

    def test_pull_request_selects_with_an_older_commit_of_the_same_inputs_only(self):
        self.record()
        sha = os.environ["GITHUB_SHA"]
        repository, rev = "codeAbode87/HomeSafe", "a" * 40
        with patch.dict(os.environ, GITHUB_EVENT_NAME="pull_request", GITHUB_REF="refs/pull/1/merge", GITHUB_SHA="f" * 40):
            self.assertEqual(store.restore_for_selection(self.cache, self.copy, repository, rev), sha)
            self.assertEqual(self.copy.read_bytes(), self.source.read_bytes())
            self.copy.unlink()
            for args in (("other/HomeSafe", rev), (repository, "b" * 40), (repository, "")):
                with self.assertRaises(ValueError):
                    store.restore_for_selection(self.cache, self.copy, *args)
            with patch.object(store, "AXIOM", "0.18.0"), self.assertRaises(ValueError):
                store.restore_for_selection(self.cache, self.copy, repository, rev)
            self.packed.write_bytes(b"wrong")
            with self.assertRaises(ValueError):
                store.restore_for_selection(self.cache, self.copy, repository, rev)
        self.assertFalse(self.copy.exists())

    def test_dirty_lock_and_staged_lock(self):
        self.record()
        original = self.lock.read_bytes()
        self.lock.write_bytes(b"changed")
        self.reject_restore()
        self.git("add", "tandoor.lock")
        self.lock.write_bytes(original)
        self.reject_restore()

    def test_stale_partial_or_malformed_record(self):
        self.record()
        valid = self.receipt.read_bytes()
        record = json.loads(valid)
        for raw in (b"", valid[:-2], b'{"run":"987",' + valid[1:],
                    store.canonical(dict(record, version=True)),
                    store.canonical(dict(record, inputs=dict(record["inputs"], axiom="other"))),
                    store.canonical(dict(record, ids=["private"]))):
            self.receipt.write_bytes(raw)
            self.reject_restore()
        self.receipt.write_bytes(valid)
        extra = self.cache / "raw.tsv"
        extra.touch()
        self.reject_restore()
        extra.unlink()
        self.receipt.unlink()
        self.reject_restore()

    def test_corruption_before_restore_and_after_use(self):
        self.record()
        self.packed.write_bytes(b"wrong")
        self.reject_restore()
        self.packed.write_bytes(self.source.read_bytes())
        store.restore(self.cache, self.copy)
        self.packed.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            store.compare(self.cache, self.before, self.after)

    def test_refuse_existing_files_links_and_redirects(self):
        self.record()
        with self.assertRaises(ValueError):
            store.save(self.cache, self.source, self.before, self.after)
        self.copy.write_bytes(b"keep")
        with self.assertRaises(ValueError):
            store.restore(self.cache, self.copy)
        self.assertEqual(self.copy.read_bytes(), b"keep")
        self.copy.unlink()
        self.copy.symlink_to(self.parent / "missing")
        with self.assertRaises(ValueError):
            store.restore(self.cache, self.copy)
        self.assertTrue(self.copy.is_symlink())
        self.copy.unlink()
        link = self.parent / "alternate"
        link.symlink_to(self.parent, target_is_directory=True)
        with self.assertRaises(ValueError):
            store.restore(self.cache, link / "file")
        self.copy.hardlink_to(self.packed)
        with self.assertRaises(ValueError):
            store.compare(self.cache, self.before, self.after)
        self.copy.unlink()
        self.packed.unlink()
        self.packed.symlink_to(self.source)
        self.reject_restore()

    def test_interruption_never_publishes_partial_file(self):
        with patch.object(store.os, "fsync", side_effect=[None, KeyboardInterrupt()]), self.assertRaises(KeyboardInterrupt):
            store.save(self.cache, self.source, self.before, self.after)
        self.assertFalse(self.cache.exists())
        self.record()
        with patch.object(store.os, "fsync", side_effect=KeyboardInterrupt()), self.assertRaises(KeyboardInterrupt):
            store.restore(self.cache, self.copy)
        self.assertFalse(self.copy.exists())
        self.assertEqual(set(self.parent.iterdir()), {Path.cwd(), self.cache, self.source})

    def test_concurrent_destination_is_not_replaced(self):
        self.record()
        link = os.link

        def race(source, dest, **kwargs):
            dest.write_bytes(b"other run")
            return link(source, dest, **kwargs)

        with patch.object(store.os, "link", side_effect=race), self.assertRaises(FileExistsError):
            store.restore(self.cache, self.copy)
        self.assertEqual(self.copy.read_bytes(), b"other run")
