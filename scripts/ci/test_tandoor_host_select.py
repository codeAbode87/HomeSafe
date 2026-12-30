"""Select and run host tests with fake tools against real class files, manifests, XML and Git."""
import base64
from contextlib import chdir, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import textwrap
import unittest
from unittest.mock import patch

from scripts.ci import tandoor_host_record_cache as storage, tandoor_host_select as select


WORKFLOWS = Path(__file__).resolve().parents[2] / ".github/workflows"
NATIVE = (WORKFLOWS / "tandoor-native.yml").read_text()
CI = (WORKFLOWS / "ci.yml").read_text()
RECORD = (WORKFLOWS / "tandoor-host-record.yml").read_text()
REV = "b" * 40
TASKS = {"core-model": "testAndroidHostTest", "fake-frigate": "test"}
TESTS = {"core-model": {("a.One", "first"), ("a.One", "second value"), ("a.Two", "only")},
         "fake-frigate": {("a.Three", "serves")}}
TOTAL = "of 4, for the changes since "


def encode(text):
    return base64.b64encode(text.encode()).decode()


def git(*args):
    return subprocess.check_output(["git", "-c", "user.name=test", "-c", "user.email=test@example.org",
                                    "-c", "commit.gpgsign=false", *args], text=True, stderr=subprocess.DEVNULL).strip()


class Select(unittest.TestCase):
    def setUp(self):
        temp = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root, self.cache, self.scratch = temp / "app", temp / "cache", temp / "scratch"
        self.root.mkdir()
        self.enterContext(chdir(self.root))
        for module in TASKS:
            Path(module).mkdir()
            Path(module, "Code.kt").write_text("before")
        Path("tandoor.lock").write_text("[compile :core-model@test debug release]\n[compile :fake-frigate@test]\n")
        Path(".gitignore").write_text("build/\n.tandoor/\n")
        git("init", "-q")
        git("add", ".")
        git("commit", "-qm", "recorded")
        self.sha = git("rev-parse", "HEAD")
        self.enterContext(patch.dict(os.environ, AXIOM_HOME=str(temp / "axiom"), TANDOOR_REV=REV, GITHUB_RUN_ID="1",
                                     GITHUB_SHA=self.sha, GITHUB_REPOSITORY="codeAbode87/HomeSafe",
                                     GITHUB_EVENT_NAME="push", GITHUB_REF="refs/heads/main"))
        source = temp / "golden"
        source.write_bytes(b"packed")
        storage.save(self.cache, source, set(), {storage.EXPECTED})
        os.environ.update(GITHUB_EVENT_NAME="pull_request", GITHUB_REF="refs/pull/1/merge", GITHUB_RUN_ID="2")
        self.commit("core-model/Code.kt")
        self.real = subprocess.run
        self.enterContext(patch.object(select.subprocess, "run", self.command))
        # Reading class files has its own tests (test_tandoor_host_methods.py).
        self.enterContext(patch.object(select.methods, "compiled", lambda path: TESTS[path.name.removesuffix("@test")]))
        self.ids, self.ran, self.fault = ["a.One#first"], None, None

    def commit(self, path):
        file = Path(path)
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("after")
        git("add", ".")
        git("commit", "-qm", "change")

    def module(self, name):
        return self.root / "build/classes/tandoor/debug" / (name + "@test")

    def command(self, args, **options):
        done = subprocess.CompletedProcess(args, 0, b"")
        if args[0] == "git":
            return self.real(args, **options)
        self.assertEqual(options["env"]["TANDOOR_OUT"], str(self.root / "build/classes/tandoor"))
        if args[1] == "--version":
            done.stdout = b"axiom 0.14.0\n" if self.fault == "version" else b"axiom 0.17.0\n"
        elif args[1] == "prepare-axiom":
            if self.fault == "compile":
                raise subprocess.CalledProcessError(1, args)
            self.prepare(args[args.index("--output") + 1])
            modules = [f":{name}@test" for name in TASKS]
            options["stdout"].write(json.dumps(dict(
                ok=True, testsRun=False, modulesPrepared=modules[:1] if self.fault == "prepare" else modules)).encode())
        elif args[1] == "select":
            if self.fault == "select":
                raise subprocess.CalledProcessError(4, args)
            if self.fault != "no output":
                args[args.index("--out") + 1].write_text("".join(i + "\n" for i in self.ids))
            count = len(self.ids) + (self.fault == "reasons")
            args[args.index("--reasons-out") + 1].write_text(
                "tasks\treason\tlane\tselected\thistorical_us\n" + (f"private\tcode-change\tfast\t{count}\t1\n" if count else ""))
        else:
            self.assertEqual(args[:2], ["tandoor", "test"])
            for flag in ("--again", "--locked", "--once", "--json"):
                self.assertIn(flag, args)
            self.ran = ([a for a in args[2:] if a.startswith(":")],
                        [b for a, b in zip(args, args[1:]) if a == "--only"])
            done.returncode = self.run_tests(*self.ran, options["stdout"])
        return done

    def prepare(self, manifest):
        rows = []
        for name, task in TASKS.items():
            out, project = self.module(name), self.root / name
            classes = out / "kotlin"
            classes.mkdir(parents=True)
            (classes / "Any.class").touch()
            launch = (f"workingDir={project}\njavaExecutable=/java\ntmpDir={out}/tmp\n"
                      f"testClassesDir={classes}\ntestFramework=junit4\nforkEvery=0")
            rows.append("\t".join((f":{name}", task, str(project), str(classes),
                                   encode(f"java.io.tmpdir={out}/tmp"), "1g", encode(launch))))
        manifest.write_text("\n".join(rows))

    def run_tests(self, modules, only, output):
        if self.fault == "crash":
            return 1
        entries, failed, broken = [], int(self.fault == "fail"), [{"step": "private"}] if self.fault == "broken" else []
        for name in modules:
            folder = self.module(name[1:]) / "results"
            folder.mkdir()
            cases = {t for t in TESTS[name[1:]] if t[0] in only or ".".join(t) in only}
            if self.fault == "missing":
                cases = set(sorted(cases)[1:])
            elif self.fault == "extra":
                cases = TESTS[name[1:]]
            for cls in {cls for cls, _ in cases}:
                own = [f'<testcase classname="{c}" name="{m}"/>' for c, m in sorted(cases) if c == cls]
                (folder / f"TEST-{cls}.xml").write_text(
                    f'<testsuite name="{cls}" tests="{len(own)}" errors="0" failures="0" '
                    f'skipped="{int(self.fault == "skipped")}">{"".join(own)}</testsuite>')
            entries.append(dict(module=name, same=self.fault == "stale", xml=str(folder), passed=len(cases),
                                failed=0, skipped=0))
        if self.fault == "module":
            entries.pop()
        ok = not failed and not broken
        output.write(json.dumps(dict(ok=ok, passed=sum(e["passed"] for e in entries), failed=failed, skipped=0, modules=entries,
                                     failures=[{"message": "private"}] * failed, broken=broken)).encode())
        return 0 if ok else 1

    def execute(self):
        log = StringIO()
        with redirect_stdout(log):
            code = select.main([str(self.cache), str(self.scratch)])
        for private in ("private", "a.One", "first", str(self.root)):
            self.assertNotIn(private, log.getvalue())
        return code, log.getvalue().strip()

    def every(self, reason):
        code, text = self.execute()
        self.assertEqual((code, text), (select.ALL, reason))

    def test_only_the_selected_tests_run_in_one_go(self):
        self.ids = ["a.One#second value", "a.Three#serves"]
        self.assertEqual(self.execute(), (0, f"Host tests: selected, 2 {TOTAL}{self.sha[:7]} (code-change=2)"))
        # A class of which every test is wanted goes by its name.
        self.assertEqual(self.ran, ([":core-model", ":fake-frigate"], ["a.One.second value", "a.Three"]))

    def test_nothing_runs_only_after_a_successful_empty_selection(self):
        self.ids = []
        self.assertEqual(self.execute(), (0, f"Host tests: selected, 0 {TOTAL}{self.sha[:7]} (they reach no test)"))
        self.assertIsNone(self.ran)
        for fault in ("select", "no output", "reasons", "prepare", "compile", "version"):
            with self.subTest(fault=fault):
                self.fault = fault
                self.reset()
                self.every("the selection could not be completed")
                self.assertIsNone(self.ran)

    def reset(self):
        for path in (self.scratch, self.root / "build"):
            subprocess.call(["rm", "-rf", str(path)])

    def test_renamed_test_runs_the_rest_of_its_class(self):
        self.ids = ["a.One#renamed"]
        code, text = self.execute()
        self.assertEqual(code, 0)
        self.assertIn("selected, 2 of 4", text)
        self.assertEqual(self.ran, ([":core-model"], ["a.One"]))

    def test_failure_fails_and_is_no_reason_to_run_the_rest(self):
        for fault, counts in (("fail", "cases=1 broken steps=0"), ("broken", "cases=0 broken steps=1")):
            with self.subTest(fault=fault):
                self.fault = fault
                self.reset()
                code, text = self.execute()
                self.assertEqual(code, select.FAILED)
                self.assertIn(f"Native host tests failed: failed {counts}", text)
                self.assertIn("Host tests: selected, 1 of 4", text)

    def test_incomplete_or_wrong_results_run_everything(self):
        self.ids = ["a.One#first", "a.One#second value"]
        for fault in ("missing", "extra", "skipped", "stale", "module", "crash"):
            with self.subTest(fault=fault):
                self.fault = fault
                self.reset()
                self.every("the selection could not be completed")
                self.assertIsNotNone(self.ran)

    def test_ids_that_name_no_runnable_test_run_everything(self):
        for ids, reason in ((["a.Gone#first"], "a selected test is in no compiled test class"),
                            (["[engine:junit-jupiter]/[class:a.One]"], "a selected test is in no compiled test class"),
                            (["not an id"], "the selection could not be completed")):
            with self.subTest(ids=ids):
                self.ids = ids
                self.reset()
                self.every(reason)
                self.assertIsNone(self.ran)

    def test_names_that_tandoor_would_read_as_patterns(self):
        for test in (("a.One", "all*"), ("Unpackaged", "first")):
            with self.subTest(test=test), self.assertRaises(ValueError):
                select.patterns({":x": {test}}, {":x": {test, (test[0], "other")}})

    def test_no_recording(self):
        subprocess.check_call(["rm", "-r", str(self.cache)])
        self.every("main has no recording for this engine, Axiomatic version and lock")

    def test_unreadable_recording_or_other_inputs(self):
        reason = "main's recording is unreadable or for other inputs"
        with patch.dict(os.environ, TANDOOR_REV="c" * 40):
            self.every(reason)
        self.reset()
        with patch.object(storage, "AXIOM", "0.18.0"):
            self.every(reason)
        self.reset()
        packed = self.cache / "golden.axb"
        packed.write_bytes(b"broken")
        self.every(reason)
        self.reset()
        packed.write_bytes(b"packed")
        (self.cache / "receipt.json").write_text("{}")
        self.every(reason)
        self.assertIsNone(self.ran)

    def test_other_lock(self):
        # A restore by prefix cannot return this, but the receipt is what counts.
        Path("tandoor.lock").write_text("other")
        git("add", ".")
        git("commit", "-qm", "lock")
        self.every("main's recording is unreadable or for other inputs")

    def test_build_definitions_and_the_check_itself(self):
        reason = f"build definitions or this check changed since {self.sha[:7]}"
        for path in ("tandoor.xdl", "features/home/tandoor.xdl", "app/build.gradle.kts", "scripts/x.main.kts",
                     "gradle/libs.versions.toml", "gradle.properties", "tandoor.version", "buildSrc/src/main/kotlin/A.kt",
                     ".github/workflows/ci.yml", ".github/workflows/tandoor-native.yml",
                     ".github/workflows/tandoor-host-record.yml", ".github/actions/tandoor-engine/action.yml",
                     "scripts/ci/tandoor_host_select.py", "scripts/ci/tandoor_hosts.py", "scripts/ci/tandoor_checks.py",
                     "scripts/ci/tandoor_axiom_control.py", "scripts/ci/tandoor_device_methods.py"):
            with self.subTest(path=path):
                git("reset", "-q", "--hard", self.sha)
                self.commit(path)
                self.reset()
                self.every(reason)
        for path in ("core-model/src/commonMain/kotlin/A.kt", "docs/testing.md", "relay/relay.py",
                     "scripts/ci/tandoor_device_full.py", "resources/src/commonMain/composeResources/values/strings.xml"):
            self.assertFalse(select.selects_all(path), path)

    def test_changes_on_main_since_the_recording_count_too(self):
        git("reset", "-q", "--hard", self.sha)
        self.commit("tandoor.xdl")
        self.commit("core-model/Code.kt")
        self.every(f"build definitions or this check changed since {self.sha[:7]}")

    def test_recorded_commit_out_of_reach(self):
        shallow = self.root.with_name("shallow")
        self.real(["git", "clone", "-q", "--depth=1", f"file://{self.root}", str(shallow)], check=True)
        with chdir(shallow):
            self.root = shallow
            # A shallow pull request checkout fetches the commit it needs.
            self.assertEqual(self.execute()[0], 0)
            self.reset()
            self.real(["git", "clone", "-q", "--depth=1", f"file://{shallow}", str(shallow / "again")], check=True)
        self.root = shallow / "again"
        with chdir(self.root):
            git("remote", "set-url", "origin", "file:///missing")
            self.every("the recorded commit could not be compared with this one")

    def test_other_build_output_in_the_checkout(self):
        Path(".tandoor").mkdir()
        self.every("the selection could not be completed")


class Workflow(unittest.TestCase):
    def step(self, name):
        return NATIVE.split(f"      - name: {name}\n", 1)[1].split("\n      - ", 1)[0]

    def test_pull_requests_read_what_only_main_saves(self):
        key = ("homesafe-host-golden-v2-${{ runner.os }}-${{ runner.arch }}-${{ env.TANDOOR_REV }}-axiom-0.17.0-"
               "${{ hashFiles('app/tandoor.lock') }}-")
        restore = self.step("Restore main's recording of the host tests")
        self.assertIn("actions/cache/restore@", restore)
        self.assertIn(f"key: {key}${{{{ github.event.pull_request.base.sha }}}}\n", restore)
        self.assertTrue(restore.rstrip().endswith(f"restore-keys: {key}") or f"restore-keys: {key}\n" in restore)
        self.assertEqual(RECORD.count(f"key: {key}${{{{ github.sha }}}}\n"), 3)
        install = self.step("Install Axiomatic to select host tests")
        for step in (restore, install):
            self.assertIn("if: github.event_name == 'pull_request'\n", step)
            self.assertIn("continue-on-error: true\n", step)
        self.assertIn(f"version: v{storage.AXIOM}", install)
        # Same path on both sides, or the cache never matches.
        for text in (restore, RECORD):
            self.assertIn("path: ${{ runner.temp }}/host-record-cache\n", text)
        for name, text in ((p.name, p.read_text()) for p in WORKFLOWS.glob("*.yml")):
            if name != "tandoor-host-record.yml":
                for step in text.split("\n      - "):
                    self.assertFalse("actions/cache/save@" in step and "host-golden" in step, name)

    def test_selection_precedes_other_builds_and_leaves_nothing_for_the_device_checks(self):
        host = self.step("Build and run all Android host and JVM server tests")
        self.assertLess(host.index("tandoor_host_select.py"), host.index("tandoor build :androidApp"))
        self.assertLess(NATIVE.index("- name: Stage native host diagnostics"), NATIVE.index("- name: Remove the selection's"))
        self.assertLess(NATIVE.index("- name: Remove the selection's"), NATIVE.index("- name: Gate locked lint"))

    def run_step(self, status, event="pull_request", text="line", full=0):
        script = textwrap.dedent(self.step("Build and run all Android host and JVM server tests").split("        run: |\n", 1)[1])
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "tandoor").write_text(f'#!/bin/sh\necho "$1" >> "{temp}/ran"\n[ "$1" = build ] || exit {full}\n')
            (root / "python3").write_text(f'''#!/bin/sh
case "$*" in
  *tandoor_host_select.py*) echo select >> "{temp}/ran"; [ -z "{text}" ] || echo "{text}"; echo noise >&2; exit {status} ;;
  *tandoor_hosts.py*) echo "full: $4" ;;
esac
''')
            for name in ("tandoor", "python3"):
                (root / name).chmod(0o755)
            result = subprocess.run(["bash", "-e", "-c", script], capture_output=True, text=True, cwd=temp,
                                    env=dict(os.environ, PATH=temp + os.pathsep + os.environ["PATH"], RUNNER_TEMP=temp,
                                             GITHUB_OUTPUT=f"{temp}/output", GITHUB_EVENT_NAME=event))
            self.assertNotIn("noise", result.stdout + result.stderr)
            return result.returncode, result.stdout.strip(), (root / "ran").read_text().split()

    def test_step(self):
        self.assertEqual(self.run_step(0), (0, "line", ["select", "build"]))
        self.assertEqual(self.run_step(select.FAILED), (1, "line", ["select"]))
        # Every other status, a crash of Python (1), its usage error (2) and a kill (137) among them.
        for status in (select.ALL, 1, 2, 137):
            self.assertEqual(self.run_step(status), (0, "full: line", ["select", "build", "test"]))
        self.assertEqual(self.run_step(1, text=""), (0, "full: the selection stopped", ["select", "build", "test"]))
        self.assertEqual(self.run_step(select.ALL, full=3)[0], 3)

    def test_main_nightly_and_dispatched_runs_never_select(self):
        for event in ("push", "schedule", "workflow_dispatch"):
            self.assertEqual(self.run_step(0, event), (0, "full: this is not a pull request", ["build", "test"]))

    def test_main_runs_every_host_test_where_the_pull_request_counted(self):
        job = CI.split("\n  host-tests:\n", 1)[1].split("\n  tandoor-preview:\n", 1)[0]
        self.assertIn("if: github.ref == 'refs/heads/main' && needs.already-tested.outputs.skip == 'true'\n", job)
        self.assertIn('tandoor test --variant debug --locked --again --once --json > "$RUNNER_TEMP/host.json"', job)
        self.assertIn('tandoor_hosts.py "$RUNNER_TEMP/host.json"', job)
        for word in ("continue-on-error", "--only", "tandoor_host_select", "axiom"):
            self.assertNotIn(word, job)
        publish = CI.split("\n  publish-internal:\n", 1)[1].split("\n    steps:\n", 1)[0]
        self.assertIn("&& needs.host-tests.result == 'success'))\n", publish)

    def test_recording_cannot_fail_or_delay_main(self):
        self.assertIn("continue-on-error: ${{ github.event_name == 'push' }}\n", RECORD)
        self.assertNotIn("tandoor-host-record", CI)


if __name__ == "__main__":
    unittest.main()
