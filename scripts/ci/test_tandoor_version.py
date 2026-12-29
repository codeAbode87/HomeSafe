"""Every workflow and script must build the Tandoor revision in tandoor.version."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import textwrap
import unittest


ROOT = Path(__file__).resolve().parents[2]
PIN = re.compile(r"""(?:ENGINE_SHA|TANDOOR_REV)(?::| =) ["']?([0-9a-f]{40})\b"""
                 r"""|repository: aglose/tandoor\n +ref: ([0-9a-f]{40})\b"""
                 r"""|rev-parse HEAD\)" = ([0-9a-f]{40})\b""")


class TandoorVersionTest(unittest.TestCase):
    def test_every_pin_matches(self):
        pins = {}
        for path in (*(ROOT / ".github/workflows").glob("*.yml"), *(ROOT / "scripts/ci").glob("tandoor_*.py")):
            text = path.read_text()
            found = [next(filter(None, match)) for match in PIN.findall(text)]
            if "repository: aglose/tandoor" in text:
                self.assertTrue(found, f"{path.name} checks out Tandoor without a full commit ID")
            for pin in found:
                pins.setdefault(pin, set()).add(path.name)
        self.assertEqual(set(pins), {(ROOT / "tandoor.version").read_text().strip()}, f"Tandoor revisions differ: {pins}")


class PrebuiltTandoorTest(unittest.TestCase):
    ACTION = (ROOT / ".github/actions/tandoor-engine/action.yml").read_text()

    def step(self, wanted):
        steps = [s for s in self.ACTION.split("\n    - ") if wanted in s]
        self.assertEqual(len(steps), 1)
        return textwrap.dedent(steps[0].split("run: |\n", 1)[1])

    def test_only_jobs_near_the_upload_key_or_the_lock_compile_their_own(self):
        compiling, shared = set(), 0
        for path in (ROOT / ".github/workflows").glob("*.yml"):
            job = None
            for line in path.read_text().splitlines():
                if match := re.match(r"  ([\w-]+):\s*$", line):
                    job = match[1]
                shared += "/.github/actions/tandoor-engine" in line and "uses:" in line
                if "cargo build" in line:
                    compiling.add((path.name, job))
        self.assertEqual(compiling, {("ci.yml", "publish-internal"), ("tandoor-release.yml", "check"),
                                     ("dependency-updates.yml", "lock")})
        self.assertGreater(shared, 10)

    def test_key_names_the_commit_and_the_runner_image(self):
        self.assertIn("rev-parse HEAD", self.step("id: engine"))
        self.assertIn("${ImageOS:-$RUNNER_OS}-$RUNNER_ARCH-$revision", self.step("id: engine"))
        # A partial match would be another commit's engine.
        self.assertNotIn("restore-keys", self.ACTION)

    def test_compiles_once_and_then_reuses(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tandoor/engine").mkdir(parents=True)
            bin_ = root / "bin"
            bin_.mkdir()
            for name, text in (("cargo", 'echo built >> "$HOME/trace"\nmkdir -p target/release\n'
                                         'echo engine > target/release/tandoor'), ("nproc", "echo 4")):
                (bin_ / name).write_text("#!/bin/sh\nset -e\n" + text + "\n")
                (bin_ / name).chmod(0o755)
            env = dict(os.environ, HOME=tmp, PATH=f"{bin_}{os.pathsep}{os.environ['PATH']}",
                       GITHUB_WORKSPACE=tmp, ENGINE_PATH="tandoor")
            for saved in ("", "true"):
                binary = root / "tandoor/engine/target/release/tandoor"
                binary.unlink(missing_ok=True)
                subprocess.run(["bash", "-e", "-c", self.step("cargo build")], env=dict(env, SAVED=saved), check=True)
                self.assertEqual(binary.read_text(), "engine\n")
                self.assertTrue(os.access(binary, os.X_OK))
            self.assertEqual((root / "trace").read_text(), "built\n")


if __name__ == "__main__":
    unittest.main()
