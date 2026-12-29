"""Check the baseline workflow's fixture handoff without building or starting a server."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


WORKFLOW = (Path(__file__).resolve().parents[2] / ".github/workflows/tandoor-baseline.yml").read_text()


class BaselineFixture(unittest.TestCase):
    def test_locked_server_and_emulator_arguments(self):
        self.assertNotIn("./gradlew", WORKFLOW)
        self.assertNotIn("installDist", WORKFLOW)
        self.assertIn('build :fake-frigate --runtime-classpath --locked --json --once',
                      " ".join(WORKFLOW.replace("\\\n", " ").split()))
        self.assertIn('git diff --quiet "$GITHUB_SHA" -- tandoor.lock tandoor.xdl', WORKFLOW)
        self.assertIn('"$JAVA_HOME/bin/java" -cp "$cp_server" com.meticulouscreations.homesafe.fakefrigate.MainKt', WORKFLOW)
        self.assertIn('--port 8971 --host 127.0.0.1 --advertise 10.0.2.2 > "$scratch/server.log" 2>&1 &', WORKFLOW)

    def test_validate_in_server_clone_before_launch(self):
        run = WORKFLOW.split("<<'RUN'\n", 1)[1]
        script = run[:run.index('"$JAVA_HOME/bin/java"')] + 'printf "%s" "$cp_server"\n'
        with tempfile.TemporaryDirectory() as tmp:
            scratch = Path(tmp).resolve() / "qualification"
            validator = scratch / "server/scripts/ci/tandoor_benchmark_server.py"
            validator.parent.mkdir(parents=True)
            validator.write_text("""import os, sys
from pathlib import Path
scratch = Path.cwd().parent
assert Path.cwd().name == "server"
assert Path(os.environ["TANDOOR_STORE"]) == scratch / "store"
assert Path(os.environ["GRADLE_USER_HOME"]) == scratch / "gradle"
value = sys.stdin.read()
print(value)
sys.exit(value == "invalid")
""")
            for value in ("", "invalid", "first.jar:second.jar"):
                with self.subTest(value=value):
                    (scratch / "server.json").write_text(value)
                    result = subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                                            env=dict(PATH=os.environ["PATH"], RUNNER_TEMP=str(scratch.parent)))
                    self.assertEqual(result.returncode == 0, value.endswith(".jar"))
                    self.assertEqual(result.stdout, value if result.returncode == 0 else "")
