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

    def test_only_the_lock_job_compiles_its_own(self):
        compiling, shared = set(), 0
        for path in (ROOT / ".github/workflows").glob("*.yml"):
            job = None
            for line in path.read_text().splitlines():
                if match := re.match(r"  ([\w-]+):\s*$", line):
                    job = match[1]
                shared += "/.github/actions/tandoor-engine" in line and "uses:" in line
                if "cargo build" in line:
                    compiling.add((path.name, job))
        self.assertEqual(compiling, {("dependency-updates.yml", "lock")})
        self.assertGreater(shared, 10)

    def test_releases_have_a_reviewed_pin_for_this_revision(self):
        pin = (ROOT / ".github/actions/tandoor-engine/linux-x64.pin").read_text().strip()
        self.assertRegex(pin, r"^[a-f0-9]{40}:[a-f0-9]{64}$")
        self.assertEqual(pin.split(":")[0], (ROOT / "tandoor.version").read_text().strip())

    def test_key_names_the_commit_and_the_runner_image(self):
        self.assertIn("rev-parse HEAD", self.step("id: engine"))
        self.assertIn("${ImageOS:-$RUNNER_OS}-$RUNNER_ARCH-$revision", self.step("id: engine"))
        # A partial match would be another commit's engine.
        self.assertNotIn("restore-keys", self.ACTION)

    def test_release_requires_a_matching_pin_and_linux_x64(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            git = path / "git"
            revision = "a" * 40
            digest = "1" * 64
            git.write_text("#!/bin/sh\necho " + revision + "\n")
            git.chmod(0o755)
            output = path / "outputs"
            pin = path / "linux-x64.pin"
            env = dict(PATH=tmp + os.pathsep + os.environ["PATH"], GITHUB_WORKSPACE=tmp,
                       ENGINE_PATH="engine", GITHUB_ACTION_PATH=tmp, GITHUB_OUTPUT=str(output))
            for value, system, arch, expected in [
                (None, "Linux", "X64", False),
                ("b" * 40 + ":" + digest, "Linux", "X64", False),
                (revision + ":" + digest, "Linux", "ARM64", False),
                (revision + ":" + digest, "macOS", "X64", False),
                (revision + ":" + digest, "Linux", "X64", True),
            ]:
                output.write_text("")
                if value:
                    pin.write_text(value + "\n")
                subprocess.run(["bash", "-c", self.step("id: engine")], check=True,
                               env=dict(env, RUNNER_OS=system, RUNNER_ARCH=arch))
                self.assertEqual("digest=" + digest in output.read_text().splitlines(), expected)
            pin.write_text(revision + ":broken")
            self.assertNotEqual(subprocess.run(["bash", "-c", self.step("id: engine")],
                                env=dict(env, RUNNER_OS="Linux", RUNNER_ARCH="X64")).returncode, 0)

    def test_release_verification_failure_cannot_use_the_cache_or_cargo(self):
        self.assertEqual(self.ACTION.count("if: steps.engine.outputs.digest == ''"), 3)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "engine").mkdir()
            script = root / "engine/install_prebuilt.py"
            script.write_text("import sys\nassert sys.argv[1:] == ['rev', '--sha256', 'pin']\nsys.exit(3)\n")
            result = subprocess.run(["bash", "-c", self.step("install_prebuilt.py")],
                                    env=dict(PATH=os.environ["PATH"], GITHUB_WORKSPACE=tmp,
                                             ENGINE_PATH=".", REVISION="rev", DIGEST="pin"))
            self.assertEqual(result.returncode, 3)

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
