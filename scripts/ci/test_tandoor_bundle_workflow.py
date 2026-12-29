"""Exercise the release fixture workflow without Gradle, the SDK or credentials."""
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import textwrap
import unittest


WORKFLOWS = Path(__file__).resolve().parents[2] / ".github/workflows"
WORKFLOW = (WORKFLOWS / "tandoor.yml").read_text()
SCRIPT = textwrap.dedent(WORKFLOW.rsplit("        run: |\n", 1)[1])


class BundleWorkflow(unittest.TestCase):
    def test_routes_and_isolation(self):
        paths = WORKFLOW.split("    paths:\n", 1)[1].split("\npermissions:", 1)[0]
        for path in ("scripts/ci/tandoor_bundle_*.py", "scripts/ci/test_tandoor_bundle_*.py",
                     "scripts/ci/tandoor_preview.py", "scripts/ci/tandoor_debug_services.py",
                     "scripts/ci/tandoor_services_locked.py", "scripts/ci/tandoor_services_mode.py",
                     "scripts/ci/tandoor_services_overlay.py", "androidApp/build.gradle.kts",
                     "gradle/libs.versions.toml"):
            self.assertIn(f"      - {path}\n", paths)
        self.assertIn("github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main' && "
                      "github.ref_protected", WORKFLOW)
        self.assertIn("github.event_name == 'pull_request' && "
                      "github.event.pull_request.head.repo.full_name == github.repository", WORKFLOW)
        self.assertIn("matrix.check != 'release-fixture' && 45 || 120", WORKFLOW)
        pr = ["release-import", "committed-debug", "release-fixture"]
        self.assertEqual([json.loads(x) for x in re.findall(r"'(\[.*?\])'", WORKFLOW)],
                         [["debug-lint", "device", *pr], pr])
        self.assertIn("permissions:\n  contents: read\n\njobs:", WORKFLOW)
        self.assertEqual(WORKFLOW.count("persist-credentials: false"), 2)
        for word in ("secrets.", "github.token", "environment:", "upload-artifact", "actions/cache",
                     "pull_request_target", "continue-on-error"):
            self.assertNotIn(word, WORKFLOW)

    def test_fixture_uses_protected_engine_pin(self):
        protected = (WORKFLOWS / "tandoor-release.yml").read_text()
        sha = re.search(r"repository: aglose/tandoor\s+ref: ([a-f0-9]{40})\n", protected)[1]
        self.assertIn(f"matrix.check == 'release-fixture' &&\n            '{sha}' || ", WORKFLOW)
        self.assertIn('ref: ${{ env.ENGINE_SHA }}', WORKFLOW)
        self.assertIn('test "$(git rev-parse HEAD)" = "$ENGINE_SHA"', WORKFLOW)
        self.assertIn('ref: ${{ github.sha }}', WORKFLOW)

    def test_only_release_fixture_uses_protected_bundletool_pin(self):
        protected = (WORKFLOWS / "tandoor-release.yml").read_text()
        url = re.search(r"https://github.com/google/bundletool/releases/download/[^\s]+", protected)[0]
        digest = re.search(r"[a-f0-9]{64}  bundletool.jar", protected)[0]
        fixture = SCRIPT.split("release-fixture)", 1)[1].split(";;", 1)[0]
        for value in (url, digest, "TANDOOR_BUNDLETOOL=", "sha256sum --check",
                      "curl --fail --silent --show-error --location --retry 3 --proto '=https'"):
            self.assertIn(value, fixture)
            self.assertEqual(WORKFLOW.count(value), 1)

    def test_fixture_shell(self):
        stages = ["tests", "download", "checksum", "fixture"]
        for failure in ("none", *stages, "sha"):
            with self.subTest(failure=failure), TemporaryDirectory() as tmp:
                workspace = Path(tmp).resolve() / "workspace with spaces"
                app = workspace / "app"
                engine = workspace / "tandoor/engine"
                runner = workspace / "temp"
                tools = engine / "target/release"
                tools.mkdir(parents=True)
                app.mkdir()
                runner.mkdir()
                (app / "fail").write_text(failure)
                (tools / "python3").write_text("""#!/bin/bash
set -eu
test "$PWD" = "$GITHUB_WORKSPACE/app"
test "${PATH%%:*}" = "$GITHUB_WORKSPACE/tandoor/engine/target/release"
test -z "${UNRELATED_ENV-}${RUNNER_TEMP-}${MODE-}"
test -z "${GOOGLE_SERVICES_JSON-}${ANDROID_KEYSTORE_BASE64-}"
test "$GITHUB_SHA/$GITHUB_RUN_NUMBER" = revision/39
test "$JAVA_HOME/$ANDROID_HOME/$TANDOOR_CMDLINE_TOOLS" = java/sdk/24.0
test -d "$HOME" && test -d "$TMPDIR"
test "$HOME" != "$TMPDIR"
case "$*" in
  '-B -m unittest discover -s scripts/ci -p test_tandoor_bundle_*.py')
    test -z "${TANDOOR_BUNDLETOOL-}"
    stage=tests ;;
  '-I -B scripts/ci/tandoor_bundle_fixture.py')
    test "$TANDOOR_BUNDLETOOL" = "${TMPDIR%/tmp}/bundletool.jar"
    test "$(cat "$TANDOOR_BUNDLETOOL")" = public-fixture
    stage=fixture ;;
  *) exit 99 ;;
esac
echo "$stage" >> calls
if [ "$stage" = "$(cat fail)" ]; then exit 17; fi
""")
                (tools / "python3").chmod(0o755)
                for tool in ("curl", "sha256sum"):
                    (tools / tool).write_text("""#!/bin/bash
set -eu
test "$PWD/tmp" = "$TMPDIR"
test -z "${GOOGLE_SERVICES_JSON-}${ANDROID_KEYSTORE_BASE64-}${TANDOOR_BUNDLETOOL-}"
case "${0##*/}" in
  curl)
    test ! -e bundletool.jar
    test "${10}" = bundletool.jar
    echo public-fixture > bundletool.jar
    stage=download ;;
  sha256sum)
    test "$*" = --check
    read -r digest name
    test "${#digest}" = 64
    test "$name" = bundletool.jar
    test "$(cat "$name")" = public-fixture
    stage=checksum ;;
esac
echo "$stage" >> "$GITHUB_WORKSPACE/app/calls"
if [ "$stage" = "$(cat "$GITHUB_WORKSPACE/app/fail")" ]; then exit 17; fi
""")
                    (tools / tool).chmod(0o755)
                env = dict(os.environ, TANDOOR_BUNDLETOOL="excluded",
                           GITHUB_SHA="wrong" if failure == "sha" else "revision",
                           GITHUB_RUN_NUMBER="39", GITHUB_WORKSPACE=str(workspace), RUNNER_TEMP=str(runner),
                           TANDOOR_CMDLINE_TOOLS="24.0", JAVA_HOME="java", ANDROID_HOME="sdk",
                           GOOGLE_SERVICES_JSON="excluded", ANDROID_KEYSTORE_BASE64="excluded",
                           UNRELATED_ENV="excluded", MODE="release-fixture")
                commands = 'git() { echo revision; }\n' + SCRIPT
                result = subprocess.run(["bash", "-c", commands], cwd=engine, env=env, capture_output=True,
                                        text=True, timeout=10)
                self.assertEqual(result.returncode, {"none": 0, "sha": 1}.get(failure, 17), result.stderr)
                calls = app / "calls"
                self.assertEqual(calls.read_text().splitlines() if calls.exists() else [],
                                 stages[:stages.index(failure) + 1] if failure in stages
                                 else [] if failure == "sha" else stages)
                self.assertEqual(list(runner.iterdir()), [])
