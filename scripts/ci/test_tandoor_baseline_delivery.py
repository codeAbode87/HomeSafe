"""Exercise live-only profile delivery with synthetic inputs and independent Git checkouts."""
from contextlib import chdir, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

if __package__:
    from . import tandoor_baseline_delivery as delivery
else:
    import tandoor_baseline_delivery as delivery

gate = delivery.gate
RULES = (b"HSPLcom/meticulouscreations/homesafe/MainActivity;->onCreate(Landroid/os/Bundle;)V\n"
         b"PLcom/meticulouscreations/homesafe/weather/ui/WeatherAppKt;->WeatherApp("
         b"Landroidx/compose/runtime/Composer;II)V\n")
DIGEST = hashlib.sha256(RULES).hexdigest()


class Delivery(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, JAVA_HOME="jdk", ANDROID_HOME="sdk"))
        self.source = self.root / "checkout"
        self.source.mkdir()
        self.enterContext(chdir(self.source))
        self.session = self.root / "session"
        self.export = self.root / "export"
        self.target = self.root / "publisher"
        self.app = self.session / "app"
        self.dest = self.target / delivery.DEST
        weather = "".join(f'        private const val {k} = "{v}"\n' for k, v in gate.weather.ORIGINS.items())
        for directory in (self.source, self.app):
            path = directory / gate.weather.WEATHER_API
            path.parent.mkdir(parents=True)
            path.write_text(weather)
        (self.source / delivery.DEST).mkdir(parents=True)
        for name in gate.PROFILES:
            (self.source / delivery.DEST / name).write_bytes(b"old")
        delivery.git("init", "-q")
        delivery.git("add", ".")
        delivery.git("-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid",
                     "commit", "-q", "-m", "fixture")
        self.sha = delivery.git("rev-parse", "HEAD").decode().strip()
        delivery.git("clone", "--quiet", "--no-local", "--", str(self.source), str(self.target))
        (self.app / "androidApp").mkdir()
        self.lock = self.app / "tandoor.lock"
        self.lock.write_bytes(b"lock")
        self.pair = {}
        self.paths = gate.apk_paths(self.session, gate.environment(self.session))
        for key, path in self.paths.items():
            path.parent.mkdir(parents=True)
            path.write_bytes(key.encode())
            self.pair[key] = gate.digest(path)
        self.receipt = self.session / "completed.json"

    def services(self, project):
        config = self.app / "androidApp/google-services.json"
        gate.firebase.fixture(config)
        if project != "synthetic":
            config.write_text(config.read_text().replace("synthetic", project).replace("123456789", "987654321"))
        values = self.paths["apk"].parent / "generated-res/google-services/values/values.xml"
        values.parent.mkdir(parents=True)
        expected = gate.firebase._expected(config.read_bytes())
        values.write_text("<resources>" + "".join(
            f'<string name="{k}" translatable="false">{v}</string>' for k, v in expected.items()) + "</resources>")

    def capture(self, *, failure=False):
        proof = self.session / "qualified.json"
        proof.write_text(json.dumps(dict(sha=self.sha, pair=self.pair, lock=gate.digest(self.lock),
                                         **gate.inputs(self.app))))
        (self.session / "reference.sha256").write_text(gate.digest(proof) + "\n")
        folder = self.session / "capture"
        dated = folder / "inputs/dated.txt"

        def generate(*args):
            dated.parent.mkdir(parents=True)
            dated.write_bytes(RULES)
            rows = []
            for name in gate.PROFILES:
                path = folder / name
                path.write_bytes(RULES)
                rows.append(dict(path=str(path), rules=2))
            return dict(ok=True, passed=1, failed=0, skipped=0, profiles=rows)

        with patch.object(gate, "engine", side_effect=generate), patch.object(gate, "inspect_pair", return_value=self.pair), \
                patch.object(gate, "run", side_effect=lambda *args: "34" if args[-1].endswith("sdk") else "1"), \
                patch.object(gate.tandoor_baseline_merge, "compare", return_value=[] if failure else [dated]), \
                patch.object(gate.weather, "weather_server"), redirect_stdout(io.StringIO()):
            gate.capture(self.session, "emulator-5554")

    def cli(self, action, *args, fail=False):
        cwd = self.source if action == "export" else self.target
        result = subprocess.run(["python3", "-B", delivery.__file__, action, *args], cwd=cwd,
                                capture_output=True, text=True, timeout=15)
        if fail:
            self.assertEqual((result.returncode, result.stdout, result.stderr),
                             (1, "", "Baseline profile delivery failed\n"))
        else:
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, DIGEST + "\n" if action == "export" else "")

    def send(self, mode="absent", fail=False):
        self.cli("export", self.session, self.export, "--sha", self.sha, "--services-mode", mode, fail=fail)

    def install(self, digest=DIGEST, fail=False):
        self.cli("install", self.export, "--sha", self.sha, "--digest", digest, fail=fail)

    def test_independent_install_and_clean_source(self):
        self.capture()
        self.assertEqual(self.receipt.stat().st_mode & 0o777, 0o600)
        self.send()
        self.send(fail=True)
        self.assertEqual({p.name for p in self.export.iterdir()}, gate.PROFILES)
        self.install()
        self.assertEqual(delivery.git("status", "--porcelain"), b"")
        self.assertEqual(delivery.pair(self.dest), RULES)
        self.install(fail=True)

    def test_weekly_requires_matching_mode(self):
        self.services("weekly-example")
        self.capture()
        self.send(fail=True)
        self.send("weekly")
        self.install()

    def test_synthetic_services_rejected(self):
        self.services("synthetic")
        self.capture()
        self.send("weekly", fail=True)
        self.assertFalse(self.export.exists())

    def test_weather_fixture_rejected(self):
        weather = self.app / gate.weather.WEATHER_API
        for url in gate.weather.ORIGINS.values():
            weather.write_text(weather.read_text().replace(url, gate.weather.BASE_URL))
        self.capture()
        self.send(fail=True)

    def test_unmodified_live_endpoint_declarations_are_insufficient(self):
        weather = self.app / gate.weather.WEATHER_API
        weather.write_text(weather.read_text() + "// changed\n")
        self.capture()
        self.send(fail=True)

    def test_wrong_revision_or_redirected_output(self):
        self.capture()
        self.cli("export", self.session, self.export, "--sha", "b" * 40, "--services-mode", "absent", fail=True)
        self.assertFalse(self.export.exists())
        self.export.symlink_to(self.root / "other")
        self.send(fail=True)
        self.assertFalse((self.root / "other").exists())

    def test_failed_merge_has_no_receipt(self):
        with self.assertRaises(gate.Blocked):
            self.capture(failure=True)
        self.assertFalse(self.receipt.exists())

    def test_rejects_stale_capture(self):
        self.capture()
        self.send("weekly", fail=True)
        for path in (self.receipt, self.session / "qualified.json", self.session / "reference.sha256",
                     self.lock, *self.paths.values(), self.session / "profiles/startup-prof.txt"):
            with self.subTest(path=path.name):
                original = path.read_bytes()
                path.write_bytes(b"private invalid input")
                self.send(fail=True)
                self.assertFalse(self.export.exists())
                path.write_bytes(original)
        self.receipt.unlink()
        self.send(fail=True)

    def test_rejects_unexpected_download_and_stale_destination(self):
        self.capture()
        self.send()
        self.install("0" * 64, fail=True)
        extra = self.export / "other"
        extra.touch()
        self.install(fail=True)
        extra.unlink()
        path = self.dest / "startup-prof.txt"
        path.unlink()
        path.symlink_to(self.dest / "baseline-prof.txt")
        self.install(fail=True)
        self.assertEqual((self.dest / "baseline-prof.txt").read_bytes(), b"old")

    def test_rejects_linked_or_invalid_profiles_even_with_matching_hash(self):
        self.capture()
        self.send()
        path = self.export / "startup-prof.txt"
        path.unlink()
        path.hardlink_to(self.export / "baseline-prof.txt")
        self.install(fail=True)
        path.unlink()
        for name in gate.PROFILES:
            (self.export / name).write_bytes(b"Lother/Package;")
        self.install(hashlib.sha256(b"Lother/Package;").hexdigest(), fail=True)

    def test_second_write_failure_restores_first_file(self):
        self.capture()
        self.send()
        replace = os.replace

        def interrupt(source, destination):
            if source.name == "startup-prof.txt":
                raise OSError
            replace(source, destination)

        with chdir(self.target), patch.object(os, "replace", interrupt), self.assertRaises(OSError):
            delivery.install(self.export, self.sha, DIGEST)
        for name in gate.PROFILES:
            self.assertEqual((self.dest / name).read_bytes(), b"old")
