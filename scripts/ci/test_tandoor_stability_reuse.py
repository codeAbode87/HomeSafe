"""main's stability reports may replace the analyzer only where the build proves that nothing it saw differs."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts.ci import tandoor_stability_native as native
from scripts.ci import tandoor_stability_reuse as reuse
from scripts.ci.tandoor_services_mode import synthetic_config
from scripts.ci.tandoor_stability import MODULES, ROOT

APK = native.artifacts.APK


def text(name):
    return json.dumps({"composables": [dict(
        qualifiedName=name, simpleName=name, visibility="public", returnType="Unit", skippable=True, restartable=True,
        parameters=[])]})


class Reuse(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.tmp = Path(scratch.name).resolve()
        # The real models, so that a new kind of reference between modules shows here.
        self.root = self.tmp / "root"
        names = subprocess.check_output(["git", "ls-files", "-z", "--", "*tandoor.xdl", *reuse.SHARED, "*.stability"],
                                        cwd=ROOT).decode().split("\0")[:-1]
        for name in {*names, *reuse.SHARED}:
            self.write(name, (ROOT / name).read_bytes())
        self.git("init", "--quiet")
        self.commit()
        self.folders = reuse.models(self.root)
        self.built = self.compiled(self.root)
        shutil.rmtree(self.root / ".tandoor")
        reports = self.tmp / "made"
        for module in MODULES:
            path = reports / module / "stability-info.json"
            path.parent.mkdir(parents=True)
            path.write_text(text("main." + Path(module).name))
        self.outputs = self.tmp / "outputs"
        self.outputs.mkdir()
        self.saved = self.outputs / reuse.FOLDER
        reuse.record(self.saved, self.root, self.built, reports)

    def write(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def git(self, *args):
        return subprocess.run(["git", "-c", "user.name=ci", "-c", "user.email=ci@example.org", *args], cwd=self.root,
                              check=True, stdout=subprocess.PIPE, text=True).stdout.strip()

    def commit(self):
        self.git("add", "--all", "--force")
        self.git("commit", "--quiet", "--message", "app")
        return self.git("rev-parse", "HEAD")

    def compiled(self, checkout, changed=()):
        """The classes a build leaves. `testing` isn't part of the app."""
        for folder in reuse.models(checkout):
            if folder == "testing":
                continue
            path = checkout / ".tandoor/debug" / Path(folder).name / "kotlin/A.class"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(folder + " edited" * (folder in changed))
        return reuse.fingerprints(checkout)

    def test_plans_from_the_sources_of_a_module_and_all_it_uses(self):
        everything = set(MODULES)
        for files, analyzed in (
            ((), set()),
            (("docs/a.md", "features/finance/README.md", ".github/workflows/ci.yml", "greenlight.toml"), set()),
            (("shared/src/iosMain/kotlin/A.kt", "shared/src/commonTest/kotlin/A.kt", "shared/stability/x.stability"), set()),
            (("androidApp/src/main/kotlin/A.kt",), set()),
            (("app/src/commonMain/kotlin/A.kt",), {"app"}),
            (("features/finance/src/commonMain/kotlin/A.kt",), {"app", "features/finance"}),
            (("features/finance/src/iosMain/kotlin/A.kt", "features/home/src/androidMain/kotlin/A.kt"), {"app", "features/home"}),
            (("kit/src/commonMain/kotlin/A.kt",),
             everything - {"shared", "features/car3d", "features/charging", "features/home"}),
            (("shared/src/commonMain/kotlin/A.kt",), everything),
            (("database/schemas/3.json",), everything),
            (("a-new-kind-of-source/A.kt", "shared/src/another/A.kt"), everything),
            *(((name,), everything) for name in reuse.SHARED),
        ):
            with self.subTest(files=files):
                before = self.git("rev-parse", "HEAD")
                for name in files:
                    self.write(name, (self.root / name).read_bytes() + b"\n" if (self.root / name).exists() else b"new")
                if files:
                    self.commit()
                reused = reuse.plan(self.saved, self.root)
                self.assertEqual(set(reused), everything - analyzed)
                # No reused module sits on an analyzed one.
                self.assertFalse(any(reuse.closure(self.folders, module) & analyzed for module in reused))
                self.git("reset", "--quiet", "--hard", before)

    def test_every_reference_to_a_module_is_seen(self):
        for folder in self.folders:
            model = (ROOT / folder / "tandoor.xdl").read_text()
            self.assertEqual(len(re.findall(r"\bprojects\b", model)), len(re.findall(r":projects\.[\w-]+", model)), folder)
            # A path into another module is only seen if the module also uses that one.
            for other in re.findall(r'"\.\./([^"/]+)', model):
                self.assertIn(other, reuse.closure(self.folders, folder), folder)

    def test_unusable_reports_are_not_planned_with(self):
        self.assertEqual(reuse.plan(None, self.root), ())
        self.assertEqual(reuse.plan(self.tmp / "missing", self.root), ())
        index, report = self.saved / reuse.INDEX, self.saved / "reports/app/stability-info.json"
        for path, broken in ((index, "{"), (index, "[]"), (index, '{"sources":{},"classes":{}}'),
                             (report, "{}"), (report, '{"composables":[]}')):
            good = path.read_text()
            path.write_text(broken)
            with self.subTest(path=path.name, broken=broken):
                self.assertEqual(reuse.plan(self.saved, self.root), ())
            path.write_text(good)
        report.unlink()
        self.assertEqual(reuse.plan(self.saved, self.root), ())

    def restore(self, modules=("features/finance", "shared"), why=reuse.RESTORED, changed=(), steps=None):
        checkout = self.tmp / "checkout"
        shutil.rmtree(checkout, ignore_errors=True)
        subprocess.run(["git", "clone", "--quiet", str(self.root), str(checkout)], check=True)
        self.compiled(checkout, changed)
        self.reports = checkout / "reports"
        if steps is None:
            steps = [dict(step=f":{Path(module).name} kotlin", why=why) for module in modules]
        reuse.restore(self.saved, checkout, steps, modules, self.reports)

    def test_takes_reports_of_restored_modules_on_the_same_classes(self):
        self.restore()
        found = {path.relative_to(self.reports).as_posix(): path.read_text() for path in self.reports.rglob("*.json")}
        self.assertEqual(found, {f"{module}/stability-info.json": text("main." + Path(module).name)
                                 for module in ("features/finance", "shared")})
        # What finance doesn't use may differ.
        self.restore(("features/finance",), changed=("app", "features/home"))

    def test_refuses_anything_that_was_not_proven(self):
        for name, options in {
            "compiled here": dict(why="first time"),
            "no evidence": dict(steps=[]),
            "one of two": dict(steps=[dict(step=":shared kotlin", why=reuse.RESTORED)]),
            "another step": dict(steps=[dict(step=f":{name} dex", why=reuse.RESTORED) for name in ("finance", "shared")]),
            "own classes": dict(changed=("features/finance",)),
            "classes far below": dict(changed=("resources",)),
        }.items():
            with self.subTest(name=name), self.assertRaises(reuse.Stale):
                self.restore(**options)
            self.assertFalse(self.reports.exists())
        index = json.loads((self.saved / reuse.INDEX).read_text())
        del index["classes"]["icons"]
        (self.saved / reuse.INDEX).write_text(json.dumps(index))
        with self.assertRaises(reuse.Stale):
            self.restore()

    def deliver(self, sha, wrong=()):
        """The whole private delivery, with a Tandoor that writes classes and reports as the real one does."""
        analyzed, builds = [], []

        def overlay(checkout, reports, compiler, modules):
            analyzed.append(modules)
            self.where = reports

        def tandoor(checkout, env, expected):
            services = (checkout / "androidApp/google-services.json").exists()
            builds.append((env["TANDOOR_CACHE"], services))
            self.assertEqual((Path(env["TANDOOR_STORE"]) / "actions/ac/aa" / ("a" * 64)).read_text(), "entry")
            self.assertFalse((Path(env["TANDOOR_STORE"]) / reuse.FOLDER).exists())
            modules = analyzed[-1] if analyzed else ()
            if not services:
                self.compiled(checkout, {*modules, *(wrong if len(modules) < len(MODULES) else ())})
                for module in modules:
                    path = self.where / module / "stability-info.json"
                    path.parent.mkdir(parents=True)
                    path.write_text(text("new." + Path(module).name))
            path = checkout / APK
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"apk")
            steps = [dict(step=f":{Path(module).name} kotlin", why="first time" if module in modules else reuse.RESTORED,
                          start=0, seconds=1) for module in MODULES]
            return path, dict(ok=True, steps=steps)

        def export(checkout, apk, output, env):
            (output / APK.name).write_bytes(apk.read_bytes())

        services = self.tmp / "services/androidApp"
        services.mkdir(parents=True, exist_ok=True)
        (services / "google-services.json").write_text(json.dumps(synthetic_config()))
        entry = self.outputs / "ac/aa" / ("a" * 64)
        entry.parent.mkdir(parents=True, exist_ok=True)
        entry.write_text("entry")
        output, times = self.tmp / f"out-{sha}", self.tmp / f"times-{sha}"
        with (patch.object(native.gate, "ROOT", self.root), patch.object(native, "artifact"),
              patch.object(native, "overlay", overlay), patch.object(native, "verify_lock"),
              patch.object(native, "tandoor", tandoor), patch.object(native, "payload", return_value={}),
              patch.object(native.artifacts, "export_apk", export), patch.object(native.gate, "compare", return_value=0) as compare,
              redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO())):
            real = subprocess.run

            def run(command, **options):
                return None if command[:2] == ["tandoor", "lock"] else real(command, **options)
            with patch.object(native.subprocess, "run", run):
                code = native.main(["--sha", sha, "--jars", str(self.tmp), "--services-root", str(services.parent),
                                    "--output", str(output), "--outputs", str(self.outputs), "--times", str(times)])
        self.assertEqual(code, 0, times.read_text())
        reports = {module: json.loads((output / "reports" / module / "stability-info.json").read_text())
                   ["composables"][0]["simpleName"].split(".")[0] for module in MODULES}
        # The comparison covers every module, wherever its report comes from.
        rows = compare.call_args.args[0]
        self.assertEqual({row.split("\t")[0] for row in rows if "\tcurrent\t" in row}, set(MODULES))
        return analyzed, builds, reports, times.read_text()

    def test_a_delivery_analyzes_only_what_changed(self):
        self.write("features/finance/src/commonMain/kotlin/A.kt", b"new")
        analyzed, builds, reports, times = self.deliver(self.commit())
        self.assertEqual(analyzed, [("app", "features/finance")])
        # Only the build without services uses the outputs or may add to them.
        self.assertEqual(builds, [("on", False), ("off", True)])
        self.assertEqual({module for module, made in reports.items() if made == "new"}, {"app", "features/finance"})
        self.assertIn("add the analyzer to 2 of 11 modules: ", times)
        self.assertIn("9 of 11 steps restored", times)

    def test_a_delivery_without_changes_needs_no_analyzer(self):
        analyzed, builds, reports, _ = self.deliver(self.git("rev-parse", "HEAD"))
        self.assertEqual((analyzed, set(reports.values())), ([], {"main"}))
        self.assertEqual(builds, [("on", False), ("off", True)])

    def test_a_delivery_that_cannot_prove_it_analyzes_everything(self):
        self.write("features/finance/src/commonMain/kotlin/A.kt", b"new")
        analyzed, builds, reports, times = self.deliver(self.commit(), wrong=("shared",))
        self.assertEqual(analyzed, [("app", "features/finance"), MODULES])
        self.assertEqual(builds, [("on", False), ("on", False), ("off", True)])
        self.assertEqual(set(reports.values()), {"new"})
        self.assertIn("main's reports don't fit, so every module is analyzed: ", times)


if __name__ == "__main__":
    unittest.main()
