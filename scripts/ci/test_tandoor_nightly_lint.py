"""Exercise the nightly bridge with committed model files, synthetic services and fake lint."""
from contextlib import chdir, redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts.ci import tandoor_greenlight, tandoor_lint_parity as parity, tandoor_nightly_lint as nightly
from scripts.ci.tandoor_debug_services import synthetic_config


ROOT = Path(__file__).resolve().parents[2]
ENGINE = os.environ.get("TANDOOR_LINT_ENGINE")
CONFIG = "androidApp/google-services.json"
WRAPPERS = ("gradlew", "gradlew.bat", "gradle/wrapper/gradle-wrapper.jar")
HINT = '<issue id="LintBaseline" severity="Hint" message="2 errors and 3 warnings were filtered out"/>'
ISSUE = ('<issue id="PrivateRule" severity="Warning" message="Private finding">'
         '<location file="{}" line="7" column="1"/></issue>')


@unittest.skipUnless(ENGINE, "Set TANDOOR_LINT_ENGINE to the pinned engine directory")
class NightlyLint(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.source = self.root / "source"
        self.tools = self.root / "bin"
        self.tools.mkdir()
        self.tmp = self.root / "tmp"
        self.tmp.mkdir()
        names = subprocess.check_output(["git", "ls-files", "-z", "--", "*.xdl", "tandoor.lock",
                                         "*/tandoor.lock"], cwd=ROOT).decode().split("\0")
        self.tracked = set(filter(None, names)) | set(parity.PROTECTED) | set(WRAPPERS)
        for name in self.tracked:
            path = self.source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes((ROOT / name).read_bytes() if name.endswith((".xdl", ".lock")) else b"baseline")

        def git(*args):
            return subprocess.check_output(["git", "-c", "user.name=test", "-c", "user.email=test@example.com",
                                            "-c", "commit.gpgsign=false", *args], cwd=self.source, text=True).strip()

        self.git = git
        git("init", "-q", "--object-format=sha1")
        git("add", "-f", ".")
        git("commit", "-qm", "synthetic model")
        self.sha = git("rev-parse", "HEAD")
        self.config = self.source / CONFIG
        self.reference = self.source / parity.REFERENCE
        self.reference.parent.mkdir(parents=True)
        self.reference.write_text("<issues>" + HINT + 2 * ISSUE.format("../app/src/Private.kt") + "</issues>")
        tool = self.tools / "tandoor"
        tool.write_text(f"""#!/usr/bin/env python3
import json, os, shutil, subprocess, sys
from pathlib import Path
tools = Path(__file__).parent
fault = (tools / "fault").read_text()
assert sys.argv[1:3] == ["lint", ":androidApp"]
assert sys.argv[sys.argv.index("--variant") + 1] == "debug"
assert {{"--locked", "--once", "--json"}} <= set(sys.argv)
assert "GOOGLE_SERVICES_JSON" not in os.environ
assert not Path({str(parity.REFERENCE)!r}).exists()
store = Path(os.environ["TANDOOR_STORE"])
assert store == Path.cwd().parent / "store"
assert not any("Private-cache" in value for value in [*sys.argv, *os.environ.values()])
if fault == "warm":
    cached = [p for p in store.rglob("*") if p.is_file()]
    assert len(cached) == 1 and cached[0].name == "fixture.jar"
    assert cached[0].read_bytes() == b"fixture"
    cached[0].write_bytes(b"changed in the private clone")
elif fault == "cold":
    assert not any(p.is_file() for p in store.rglob("*"))
native_only = (tools / "native-only").exists()
for name in {WRAPPERS!r}:
    assert Path(name).exists() != native_only
if native_only:
    assert not Path(".gradle").exists()
    assert not any(Path(os.environ["GRADLE_USER_HOME"]).iterdir())
config = Path({CONFIG!r})
expected = tools / "expected"
assert config.exists() == expected.exists()
assert ("googleServices {{}}" in Path("androidApp/tandoor.xdl").read_text()) == expected.exists()
if expected.exists():
    assert config.read_bytes() == expected.read_bytes()
print("Private diagnostic", file=sys.stderr)
(tools / "ran").touch(exist_ok=False)
if fault == "failed":
    sys.exit(1)
if fault == "gradle":
    guard = Path(shutil.which("gradle")).resolve(strict=True)
    assert guard.is_relative_to(tools.parent / "tmp")
    assert subprocess.run([guard], check=False).returncode != 0
    (tools / "guard-ran").touch(exist_ok=False)
if fault == "gradle-home":
    (Path(os.environ["GRADLE_USER_HOME"]) / "cache").touch()
if fault == "reference":
    # Preserve every finding but invalidate the original report hash.
    reference = tools.parent / "source" / {str(parity.REFERENCE)!r}
    reference.write_bytes(reference.read_bytes() + b" ")
if fault.startswith("change:"):
    target = Path(fault.split(":", 1)[1])
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("changed")
reports = []
for name in {sorted(tandoor_greenlight.MODULES)!r}:
    path = Path.cwd() / ".tandoor/debug" / name / "lint/results.xml"
    path.parent.mkdir(parents=True)
    findings = ""
    if name == "androidApp":
        findings = {HINT!r}
        if fault == "baseline":
            findings = findings.replace("2 errors", "1 error")
    if name == "app":
        findings = (1 if fault == "count" else 2) * {ISSUE!r}.format(Path.cwd() / "app/src/Private.kt")
    path.write_text("<issues>" + findings + "</issues>")
    if name == "app":
        if fault == "malformed":
            path.write_text("<issues>Private")
        if fault in ("symlink", "hardlink"):
            other = path.rename(path.with_suffix(".other"))
            (path.symlink_to if fault == "symlink" else path.hardlink_to)(other)
        if fault == "absent":
            path.unlink()
    reports.append(dict(module=":" + name, files=[str(path)], ok=True))
if fault == "missing":
    reports.pop()
print(json.dumps(dict(ok=True, vital=False, reports=reports)))
""")
        tool.chmod(0o700)
        gate = self.tools / "greenlight"
        gate.write_text(f"""#!/usr/bin/env python3
import os, sys
from pathlib import Path
from xml.etree import ElementTree as ET
tools = Path(__file__).parent
assert (tools / "ran").is_file()
assert "GOOGLE_SERVICES_JSON" not in os.environ and os.environ["TANDOOR_CACHE"] == "off"
assert sys.argv[1:-1] == ["check", ".", "--imported-only", "--require-imports", "--import-lint"]
report = Path(sys.argv[-1]).resolve(strict=True)
assert report.is_relative_to(Path.cwd() / ".tandoor")
issues = ET.parse(report).getroot()
assert len(issues) == 2 and all(issue.get("id") == "PrivateRule" for issue in issues)
assert all(issue.find("location").get("file") == "app/src/Private.kt" for issue in issues)
assert Path({CONFIG!r}).exists() == (tools / "expected").exists()
print("Private Greenlight output")
print("Private Greenlight error", file=sys.stderr)
(tools / "gated").touch(exist_ok=False)
fault = (tools / "fault").read_text()
if fault == "reject":
    sys.exit(1)
if fault == "gate-gradle":
    Path(".gradle").mkdir()
if fault == "gate-reference":
    reference = tools.parent / "source" / {str(parity.REFERENCE)!r}
    reference.write_bytes(reference.read_bytes() + b" ")
if fault.startswith("gate-change:"):
    target = Path(fault.split(":", 1)[1])
    target.write_bytes(target.read_bytes() + b" ")
""")
        gate.chmod(0o700)

    def invoke(self, fault="", *, debug=False, success=False, ran=True, sha=None, native=False,
               downloads=None, seeded=0):
        args = ["--engine", ENGINE, "--sha", sha or self.sha]
        if downloads is not None:
            args.extend(["--downloads", str(downloads)])
        mode = self.tools / "native-only"
        mode.unlink(missing_ok=True)
        if native:
            mode.touch()
            args.append("--native-only")
        marker = self.tools / "ran"
        marker.unlink(missing_ok=True)
        gated = self.tools / "gated"
        gated.unlink(missing_ok=True)
        (self.tools / "fault").write_text(fault)
        expected = self.tools / "expected"
        expected.unlink(missing_ok=True)
        if debug:
            expected.write_bytes(self.config.read_bytes())
        env = dict(PATH=str(self.tools) + os.pathsep + os.environ["PATH"], HOME=str(self.root),
                   JAVA_HOME="/jdk", ANDROID_HOME="/sdk", TMPDIR=str(self.tmp),
                   GOOGLE_SERVICES_JSON="Private environment override")

        def snapshot():
            return {p: p.read_bytes() for p in [self.reference, self.config, *(self.source / n for n in self.tracked)]
                    if p.is_file()}

        before = snapshot()
        stdout, stderr = io.StringIO(), io.StringIO()
        with chdir(self.source), patch.dict(os.environ, env, clear=True), redirect_stdout(stdout), redirect_stderr(stderr), \
                patch.object(tandoor_greenlight, "gate_report", wraps=tandoor_greenlight.gate_report) as gate:
            code = nightly.main(args)
        logs = stdout.getvalue() + stderr.getvalue()
        for token in ("Private", "synthetic-", str(self.root), "google-services.json"):
            self.assertNotIn(token, logs)
        self.assertEqual(code, 0 if success else 1, logs)
        if native and not success:
            self.assertEqual(stdout.getvalue(), "")
            self.assertRegex(stderr.getvalue(), r"^Nightly native lint failed during [A-Za-z -]+\n$")
        self.assertEqual(marker.exists(), ran, logs)
        self.assertEqual(gated.exists(), success or fault == "reject" or fault.startswith("gate-"), logs)
        if gated.exists():
            gate.assert_called_once()
            self.assertIs(gate.call_args.kwargs["quiet"], True)
            self.assertNotIn("GOOGLE_SERVICES_JSON", gate.call_args.kwargs["env"])
        else:
            gate.assert_not_called()
        if fault in ("reference", "gate-reference"):
            before[self.reference] += b" "
        self.assertEqual(snapshot(), before)
        self.assertEqual(list(self.tmp.iterdir()), [])
        if success:
            counts = dict(modules=len(tandoor_greenlight.MODULES), active=2,
                          baseline_errors=1 if fault == "baseline" else 2, baseline_warnings=3, baseline_hints=0)
            if native:
                counts["mode"] = "native-only"
            self.assertEqual(json.loads(stdout.getvalue()), counts)
            self.assertEqual(stderr.getvalue(), "" if downloads is None else f"Verified cached downloads: {seeded}\n")

    def test_verified_downloads_are_copied_without_importing_shared_state(self):
        cache = self.root / "Private-cache"
        digest = hashlib.sha256(b"fixture").hexdigest()
        with (self.source / "tandoor.lock").open("a") as lock:
            lock.write(f"\nlibrary example:fixture:1 fixture.jar {digest} central\n")
        self.git("commit", "-qam", "synthetic library")
        self.sha = self.git("rev-parse", "HEAD")
        self.invoke("cold", downloads=cache, success=True)
        self.assertFalse(cache.exists())
        jar = cache / digest / "fixture.jar"
        jar.parent.mkdir(parents=True)
        jar.write_bytes(b"tampered")
        stale = cache / "host.json"
        stale.write_bytes(b"Private stale evidence")
        self.invoke("cold", downloads=cache, native=True, success=True)
        self.assertEqual(jar.read_bytes(), b"tampered")
        jar.write_bytes(b"fixture")
        self.invoke("warm", downloads=cache, seeded=1, success=True)
        self.reference.unlink()
        self.invoke("warm", downloads=cache, seeded=1, native=True, success=True)
        self.assertEqual(jar.read_bytes(), b"fixture")
        self.assertEqual(stale.read_bytes(), b"Private stale evidence")
        self.assertEqual({p for p in cache.rglob("*") if p.is_file()}, {jar, stale})

    def test_seeding_uses_the_staged_debug_lock_and_never_weakens_parity(self):
        self.config.write_text(json.dumps(synthetic_config()))
        original = (self.source / "tandoor.lock").read_bytes()
        cache = self.root / "Private-cache"
        seen = []

        def seed(lock, restored, dest):
            self.assertEqual(restored, cache)
            self.assertNotEqual(lock.read_bytes(), original)
            self.assertEqual(dest, lock.parent.parent / "store/files")
            self.assertFalse(dest.exists())
            self.assertFalse(list(dest.parent.iterdir()))
            seen.append(lock)
            return 0

        with patch.object(nightly.tandoor_downloads, "seed", side_effect=seed):
            self.invoke("count", debug=True, downloads=cache)
            self.invoke(debug=True, downloads=cache, native=True, success=True)
        self.assertEqual(len(seen), 2)

    def test_download_root_and_destination_must_be_independent_and_fresh(self):
        link = self.root / "Private-cache"
        link.symlink_to(self.root)
        for path in (Path("relative"), self.source / "files", self.root, link / "files", self.tmp):
            with self.subTest(path=path):
                self.invoke(downloads=path, native=True, ran=False)
        folder = self.root / "locked"
        project = folder / "app"
        project.mkdir(parents=True)
        store = folder / "store"
        cache = self.root / "cache"
        for dest in (cache, store):
            dest.mkdir()
            with self.assertRaises((OSError, ValueError)):
                nightly.seed_downloads(self.source, project, {"TANDOOR_STORE": str(dest)}, cache)
        with patch.object(nightly.tandoor_downloads, "seed", side_effect=ValueError("Private cache")):
            self.invoke(downloads=cache, native=True, ran=False)

    def test_native_only_without_gradle_in_all_services_modes(self):
        self.reference.unlink()
        self.invoke(native=True, success=True)
        config = synthetic_config()
        self.config.write_text(json.dumps(dict(config, client=config["client"][:1])))
        self.invoke(native=True, success=True)
        self.config.write_text(json.dumps(config))
        self.invoke(native=True, success=True, debug=True)
        self.config.write_text("Private malformed config")
        self.invoke(native=True, ran=False)

    def test_native_only_counts_are_independent_of_gradle(self):
        self.reference.write_text("Private invalid Gradle report")
        self.invoke("baseline", native=True, success=True)
        self.invoke("baseline")

    def test_native_only_requires_complete_reports_and_preserved_inputs(self):
        self.reference.unlink()
        self.config.write_text(json.dumps(synthetic_config()))
        for fault in ("failed", "missing", "absent", "malformed", "symlink", "hardlink", "reject",
                      "change:tandoor.lock", "change:androidApp/lint-baseline.xml", "change:" + CONFIG,
                      "gate-change:config/greenlight/baseline.txt", "gate-change:app/tandoor.xdl",
                      "gate-change:.tandoor/debug/app/lint/results.xml"):
            with self.subTest(fault=fault):
                self.invoke(fault, native=True, debug=True)
        self.invoke(native=True, sha="0" * 40, ran=False)

    def test_native_only_rejects_gradle_state_and_ignored_attempts(self):
        self.reference.unlink()
        for fault in ("gradle-home", "change:gradlew", "change:.gradle/cache", "gate-gradle", "gradle"):
            with self.subTest(fault=fault):
                self.invoke(fault, native=True)
        self.assertTrue((self.tools / "guard-ran").is_file())

    def test_absent_release_only_and_matching_debug_client(self):
        self.invoke(success=True)
        config = synthetic_config()
        self.config.write_text(json.dumps(dict(config, client=config["client"][:1])))
        self.invoke(success=True)
        self.config.write_text(json.dumps(config, indent=2))
        self.invoke(debug=True, success=True)

    def test_mismatches_missing_module_and_tool_failure_are_private(self):
        for fault in ("baseline", "count", "missing", "failed"):
            with self.subTest(fault=fault):
                self.invoke(fault)

    def test_greenlight_failure_and_rewrites_block_after_one_native_run(self):
        self.invoke("reject")
        self.invoke("gate-reference")
        self.config.write_text(json.dumps(synthetic_config()))
        for name in (*parity.PROTECTED, "app/tandoor.xdl", CONFIG, ".tandoor/debug/app/lint/results.xml"):
            with self.subTest(path=name):
                self.invoke("gate-change:" + name, debug=True)

    def test_rejects_reference_rewrite_even_with_identical_findings(self):
        self.invoke("reference")

    def test_disposable_model_baselines_and_services_cannot_drift(self):
        self.config.write_text(json.dumps(synthetic_config()))
        for name in (*parity.PROTECTED, "androidApp/tandoor.xdl", "app/tandoor.xdl", CONFIG, "unexpected/tandoor.xdl"):
            with self.subTest(path=name):
                self.invoke("change:" + name, debug=True)

    def test_invalid_or_missing_inputs_block_before_native_lint(self):
        self.invoke(sha="0" * 40, ran=False)
        lock = self.source / "tandoor.lock"
        original = lock.read_bytes()
        lock.write_bytes(original + b"changed")
        self.invoke(ran=False)
        lock.write_bytes(original)
        self.config.write_text("Private malformed config")
        self.invoke(ran=False)
        self.config.unlink()
        self.reference.unlink()
        self.invoke(ran=False)
