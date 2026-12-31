"""The class fingerprint changes with any compiled file and refuses incomplete builds."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from scripts.ci import tandoor_stability_classes as classes
from scripts.ci.tandoor_stability import MODULES, ROOT


class ClassFingerprint(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.build(self.root)
        self.file = self.root / ".tandoor/debug/atlas/kotlin/pkg/A.class"

    def build(self, root):
        for module in MODULES:
            out = root / ".tandoor/debug" / Path(module).name / "kotlin"
            (out / "pkg").mkdir(parents=True)
            (out / "META-INF").mkdir()
            (out / "pkg/A.class").write_bytes(b"class")
            (out / "META-INF/main.kotlin_module").write_bytes(b"module")

    def test_same_classes_in_another_folder_match(self):
        first = classes.digest(self.root)
        self.assertRegex(first, r"^[0-9a-f]{64}$")
        with TemporaryDirectory() as other:
            self.build(Path(other).resolve())
            # Neither the place nor anything beside the compiler's output counts.
            (Path(other) / ".tandoor/debug/atlas/abi.jar").touch()
            command = [sys.executable, "-B", "-m", "scripts.ci.tandoor_stability_classes", other]
            self.assertEqual(subprocess.check_output(command, cwd=ROOT, text=True), first + "\n")

    def test_every_change_shows(self):
        seen = {classes.digest(self.root)}
        for change in (lambda: self.file.write_bytes(b"traced"),
                       lambda: self.file.rename(self.file.with_name("B.class")),
                       lambda: (self.file.parent / "Extra.class").write_bytes(b"class"),
                       lambda: (self.file.parents[1] / "META-INF/main.kotlin_module").write_bytes(b"other")):
            change()
            seen.add(classes.digest(self.root))
        self.assertEqual(len(seen), 5)

    def test_each_module_has_a_fingerprint_of_its_own(self):
        first = classes.fingerprints(self.root)
        self.assertEqual(first.keys(), {Path(module).name for module in MODULES})
        java = self.root / ".tandoor/debug/androidApp/javac"
        java.mkdir(parents=True)
        (java / "B.class").write_bytes(b"java")
        (self.root / ".tandoor/debug/resources").mkdir()
        self.file.write_bytes(b"traced")
        second = classes.fingerprints(self.root)
        self.assertEqual(second.keys() - first.keys(), {"androidApp"})
        self.assertEqual({name for name in first if first[name] != second[name]}, {"atlas"})
        java.rename(self.root / "moved")
        java.symlink_to(self.root / "moved")
        with self.assertRaisesRegex(ValueError, "redirected"):
            classes.fingerprints(self.root)

    def test_missing_empty_or_redirected_output_fails(self):
        outside = self.root / "elsewhere"
        self.file.rename(outside)
        with self.assertRaisesRegex(ValueError, "no classes for atlas"):
            classes.digest(self.root)
        self.file.symlink_to(outside)
        with self.assertRaisesRegex(ValueError, "redirected"):
            classes.digest(self.root)
        self.file.unlink()
        folder = self.file.parents[1]
        folder.rename(self.root / "moved")
        with self.assertRaises(FileNotFoundError):
            classes.digest(self.root)
        folder.symlink_to(self.root / "moved")
        with self.assertRaisesRegex(ValueError, "redirected"):
            classes.digest(self.root)


if __name__ == "__main__":
    unittest.main()
