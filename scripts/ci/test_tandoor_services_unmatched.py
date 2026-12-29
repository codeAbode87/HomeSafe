"""Offline tests of the release-only fixture. All Android tool output is synthetic."""
from contextlib import chdir, redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts.ci import tandoor_services_unmatched as check


SKIPPED = b"> Task :androidApp:processDebugGoogleServices SKIPPED\n"
TABLE = b"    resource 0x7f100000 string/app_name\n"
SHA = "a" * 40
SIGNER = "b" * 64


class UnmatchedTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.source = self.root / "source"
        self.engine = self.root / "engine"
        self.driver_file = self.engine / "tests/homesafe.py"
        self.driver_file.parent.mkdir(parents=True)
        self.driver_file.touch()
        self.source.mkdir()
        self.log = SKIPPED
        self.resources = {"reference": TABLE, "project": TABLE}
        self.signers = dict.fromkeys(self.resources, SIGNER)
        self.change = None
        self.signed = True
        self.compared = 0
        self.fail_compare = False

    def checkout(self, source, reference, env, fixture):
        self.assertEqual(source, self.source)
        self.work = reference.parent
        self.assertFalse(self.work.is_relative_to(source))
        self.assertEqual(env["TANDOOR_STORE"], str(self.work / "store"))
        self.assertNotIn("PRIVATE_ENV", env)
        self.assertEqual((env["RUNNER_OS"], env["TANDOOR_THREADS"], env["TANDOOR_HEAP"]), ("Linux", "2", "3g"))
        self.assertEqual(env["TANDOOR_STRICT_IMPORT"], "1")
        config = json.loads(fixture.read_bytes())
        self.assertEqual(config["client"], check.services.synthetic_config()["client"][:1])
        (reference / "androidApp").mkdir(parents=True)
        (reference / check.CONFIG).write_bytes(fixture.read_bytes())

    def run_tool(self, root, env, command, stage):
        if command[0] == "git":
            self.project = self.work / "project"
            self.assertEqual(command, ["git", "clone", "--quiet", "--local", "--shared", "--",
                                       str(self.source), str(self.project)])
            (self.project / "androidApp").mkdir(parents=True)
            for name in ("tandoor.lock", "tandoor.xdl", "androidApp/tandoor.xdl"):
                (self.project / name).write_text("tracked")
        elif command[0] == "./gradlew":
            self.assertIn(":androidApp:processDebugGoogleServices", command)
            self.assertIn(":androidApp:assembleDebug", command)
            self.assertIn("--console=plain", command)
            self.reference = root / "androidApp/build/outputs/apk/debug/ref.apk"
            self.reference.parent.mkdir(parents=True)
            self.reference.touch()
            return self.log
        else:
            side = command[-1].relative_to(self.work).parts[0]
            if command[0].name == "apksigner":
                self.assertEqual(command[1:-1], ["verify", "--verbose", "--print-certs"])
                return f"Number of signers: 1\nSigner #1 certificate SHA-256 digest: {self.signers[side]}\n".encode()
            self.assertEqual(command[0].name, "aapt2")
            self.assertEqual(command[1:-1], ["dump", "resources"])
            return self.resources[side]

    def build(self, project, env, *args):
        self.assertEqual(args, ("build", "debug", ":androidApp", "--once", "--locked"))
        self.assertEqual(project, self.project)
        self.assertFalse((project / check.CONFIG).exists())
        apk = project / check.APK
        apk.parent.mkdir(parents=True)
        apk.touch()
        if self.change:
            path = self.work / self.change
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("private")
        return {"signed": self.signed, "apk": str(check.APK)}

    def compare(self, reference, apk, env):
        self.assertEqual(reference, self.reference)
        self.assertEqual(apk, self.project / check.APK)
        self.compared += 1
        if self.fail_compare:
            raise ValueError("private")

    def execute(self, expected):
        stream = io.StringIO()
        driver = SimpleNamespace(
            __file__=str(self.driver_file), checkout=self.checkout, run=self.run_tool,
            isolate_build_home=lambda env, work: env.update(HOME=str(work / "home")),
            tandoor=self.build, compare=self.compare,
        )
        with (chdir(self.source), patch.object(check.services, "revision") as revision,
              patch.object(check.preview, "export_debug_keystore_sha256", return_value=SIGNER) as signer,
              patch.object(check.importlib, "import_module", return_value=driver),
              patch.dict(os.environ, ANDROID_HOME="sdk", RUNNER_OS="Linux", PRIVATE_ENV="private"),
              redirect_stdout(stream), redirect_stderr(stream)):
            status = check.main(["--engine", str(self.engine), "--sha", SHA])
        self.assertEqual(status, expected, stream.getvalue())
        self.assertFalse(self.work.exists())
        self.assertNotIn("private", stream.getvalue())
        self.assertNotIn(str(self.root), stream.getvalue())
        revision.assert_any_call(self.engine, check.services.ENGINE_SHA)
        revision.assert_any_call(self.source, SHA)
        signer.assert_called_once()
        self.assertEqual(signer.call_args.args[0], self.project / "androidApp/debug-signing.ks")

    def test_release_only_uses_two_clones_and_compares_apks(self):
        self.execute(0)
        self.assertEqual(self.compared, 1)

    def test_positive_skip_proof_required(self):
        for log in (b"", SKIPPED * 2, SKIPPED.replace(b"SKIPPED", b"UP-TO-DATE"), SKIPPED.replace(b"SKIPPED", b"")):
            self.log = log
            self.execute(1)
        self.assertEqual(self.compared, 0)

    def test_both_tables_must_exist_without_google_values(self):
        for side in self.resources:
            self.resources[side] = b""
            self.execute(1)
            for key in (b"gcm_defaultSenderId", b"google_app_id", b"google_api_key",
                        b"google_crash_reporting_api_key", b"project_id"):
                self.resources[side] = TABLE + b"    resource 0x7f100064 string/" + key + b"\n"
                self.execute(1)
            self.resources[side] = TABLE
        self.assertEqual(self.compared, 0)

    def test_model_or_generated_files_fail(self):
        for self.change in ("project/tandoor.lock", "project/androidApp/tandoor.xdl", "project/androidApp/google-services.json",
                            check.services.GRADLE, check.services.NATIVE):
            self.execute(1)
        self.assertEqual(self.compared, 0)

    def test_wrong_signers_unsigned_and_comparison_error(self):
        for side in self.signers:
            self.signers[side] = "c" * 64
            self.execute(1)
            self.signers[side] = SIGNER
        self.signed = False
        self.execute(1)
        self.assertEqual(self.compared, 0)
        self.signed = True
        self.fail_compare = True
        self.execute(1)
        self.assertEqual(self.compared, 1)
