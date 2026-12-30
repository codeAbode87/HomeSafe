"""Only main may save compiled outputs, pull request checks may restore them, and nothing near a release does."""
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
ACTION = (ROOT / ".github/actions/tandoor-outputs/action.yml").read_text()
USE = "/.github/actions/tandoor-outputs"
# Every job that may start from main's outputs. Adding one is a decision: see docs/ci-compiled-outputs.md.
# Not ci.yml's `gradle`: it compiles the classes that ci-green compares with what `native` may have restored.
RESTORING = {("ui-previews.yml", "previews"), ("clip-tests.yml", "clips"), ("android-lint-nightly.yml", "lint"),
             ("ci.yml", "startup-perf"), ("tandoor-native.yml", "native"), ("tandoor-native.yml", "checks"),
             ("android-cli-journeys.yml", "build")}
SEED = ("tandoor-outputs.yml", "outputs")
# What only a job that builds, signs, rehearses or publishes a release contains.
RELEASE = re.compile(r"tandoor_release\.py|ANDROID_KEY|PLAY_SERVICE_ACCOUNT|upload-google-play|environment:|gh release"
                     r"|scripts\.ci\.tandoor_preview\b|tandoor_preview\.py")


def jobs():
    found = {}
    for path in (ROOT / ".github/workflows").glob("*.yml"):
        body = "\n" + path.read_text().split("\njobs:\n", 1)[1]
        # Comment lines may name anything.
        body = re.sub(r"(?m)^ *#.*\n", "", body)
        parts = re.split(r"\n  ([\w-]+):[ ]*\n", body)
        found.update({(path.name, name): text for name, text in zip(parts[1::2], parts[2::2], strict=True)})
    return found


JOBS = jobs()


class Trust(unittest.TestCase):
    def test_no_release_job_uses_outputs_or_any_cache(self):
        release = {job for job, text in JOBS.items() if RELEASE.search(text) and job[0] in ("ci.yml", "tandoor-release.yml")}
        self.assertTrue({name for name, _ in release} >= {"ci.yml", "tandoor-release.yml"})
        self.assertIn(("ci.yml", "publish-internal"), release)
        release |= {job for job in JOBS if job[0] == "tandoor-release.yml"}
        for job in release:
            with self.subTest(job=job):
                self.assertNotIn(USE, JOBS[job])
                self.assertNotIn("actions/cache", JOBS[job])
        for job, text in JOBS.items():
            if RELEASE.search(text):
                self.assertNotIn(USE, text, job)

    def test_only_reviewed_jobs_restore(self):
        using = {job for job, text in JOBS.items() if USE in text}
        self.assertLessEqual(using, RESTORING | {SEED})
        self.assertIn(SEED, using)
        for job in using - {SEED}:
            steps = [step for step in re.split(r"\n      - ", JOBS[job]) if USE in step]
            self.assertEqual(len(steps), 1, job)
            self.assertIn("mode: restore,", steps[0], job)

    def test_nothing_goes_around_the_action(self):
        for path in [*(ROOT / ".github/workflows").glob("*.yml"), *(ROOT / ".github/actions").glob("*/action.yml")]:
            text = path.read_text()
            if path.parent.name != "tandoor-outputs":
                self.assertNotIn("homesafe-tandoor-outputs", text, path)
            # Other caches of a Tandoor store hold downloads alone, which are checked against the lock.
            for store in re.findall(r"(?m)^ +path: (.*(?:tandoor-store|\.cache/tandoor\b(?!-)).*)$", text):
                self.assertTrue(store.endswith("/files"), f"{path.name}: {store}")

    def test_only_main_saves_and_never_for_a_pull_request(self):
        steps = ACTION.split("\n    - ")
        save, = [step for step in steps if "actions/cache/save@" in step]
        self.assertTrue(save.startswith(
            "if: >-\n        inputs.mode == 'save' && github.ref == 'refs/heads/main' &&\n"
            "        (github.event_name == 'push' || github.event_name == 'schedule' || github.event_name == 'workflow_dispatch')\n"))
        self.assertNotRegex(ACTION, r"uses: actions/cache@")
        self.assertEqual(ACTION.count("uses:"), 2)

    def test_main_itself_never_restores_for_a_check(self):
        restore, = [step for step in ACTION.split("\n    - ") if "actions/cache/restore@" in step]
        self.assertIn("if: inputs.mode == 'verify' || (inputs.mode == 'restore' && github.ref != 'refs/heads/main')\n", restore)


class Seeding(unittest.TestCase):
    TEXT = (ROOT / ".github/workflows/tandoor-outputs.yml").read_text()

    def test_every_family_is_made_on_main_without_secrets(self):
        job = JOBS[SEED]
        for family in {match for text in JOBS.values() for match in re.findall(r"mode: restore, family: (\w+)", text)}:
            self.assertIn(f"- family: {family}\n", job)
        self.assertNotIn("secrets.", self.TEXT)
        self.assertIn("  push:\n    branches: [main]\n", self.TEXT)
        self.assertIn("  schedule:\n", self.TEXT)
        self.assertEqual(self.TEXT.count(": write"), 2)
        self.assertNotIn(": write", job)

    def test_saves_last_and_only_after_the_comparison(self):
        steps = re.split(r"\n      - ", JOBS[SEED])
        self.assertIn("mode: save,", steps[-1])
        self.assertIn("if: github.ref == 'refs/heads/main' && github.event_name != 'pull_request'\n", steps[-1])
        self.assertIn("scripts.ci.tandoor_outputs_check", steps[-2])
        self.assertNotIn("continue-on-error", JOBS[SEED])

    def test_a_failure_on_main_drops_everything_saved(self):
        job = JOBS["tandoor-outputs.yml", "distrust"]
        self.assertIn("if: failure() && github.ref == 'refs/heads/main' && github.event_name != 'pull_request'\n", job)
        self.assertIn("output_caches.py --all\n", job)


if __name__ == "__main__":
    unittest.main()
