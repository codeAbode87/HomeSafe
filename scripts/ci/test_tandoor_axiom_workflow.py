"""Exercise the workflow shell with disposable Git repositories and fake tools."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

from scripts.ci import tandoor_axiom_control as control


ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = (ROOT / ".github/workflows/tandoor-axiom.yml").read_text()
REV = (ROOT / "tandoor.version").read_text().strip()
SCRIPT = textwrap.dedent(WORKFLOW.rsplit("        run: |\n", 1)[1])


class AxiomWorkflow(unittest.TestCase):
    def test_relocation_only_reads_variables_the_job_passes(self):
        # Its env -i drops everything else, and a missing one fails after half an hour of builds.
        script = (Path(__file__).parent / "tandoor_axiom_relocation.py").read_text()
        needed = re.findall(r'"([A-Z_]+)"', script.split("env = {k: os.environ[k] for k in (", 1)[1].split(")}", 1)[0])
        self.assertIn("GRADLE_USER_HOME", needed)
        passed = WORKFLOW.split("env -i ", 1)[1].split("bash -euo pipefail", 1)[0]
        self.assertEqual([name for name in needed if f"{name}=" not in passed], [])

    def test_scope_pins_and_permissions(self):
        self.assertIn("  workflow_dispatch:\n  pull_request:\n    paths:", WORKFLOW)
        self.assertIn("'.github/workflows/tandoor-axiom.yml'", WORKFLOW)
        self.assertIn("'scripts/ci/tandoor_axiom*.py'", WORKFLOW)
        self.assertIn("permissions:\n  contents: read\n\n", WORKFLOW)
        self.assertIn("  inventory:\n    if: github.event_name == 'workflow_dispatch' || "
                      "github.event.pull_request.head.repo.full_name == github.repository\n"
                      "    runs-on: ubuntu-24.04", WORKFLOW)
        for path in ("bin/axiom", "libexec/axiom-agent-all.jar", "libexec/axiom-boot.jar"):
            self.assertIn(f'"$AXIOM_HOME/{path}"', WORKFLOW)
        self.assertIn('AXIOM_HOME="$AXIOM_HOME"', SCRIPT)
        self.assertEqual(WORKFLOW.count("persist-credentials: false"), 2)
        self.assertIn("ref: ${{ github.sha }}", WORKFLOW)
        self.assertIn("ref: ${{ env.TANDOOR_REV }}", WORKFLOW)
        self.assertIn('test "$(git rev-parse HEAD)" = "$TANDOOR_REV"', WORKFLOW)
        self.assertIn(f"TANDOOR_REV: {REV}\n", WORKFLOW)
        self.assertIn("aglose/axiomatic@6cd12f3843db7dc00dcaba9ddb4ef6e43cdb2a7f", WORKFLOW)
        self.assertIn("version: v0.14.0", WORKFLOW)
        for line in WORKFLOW.splitlines():
            if "uses:" in line and "uses: ./app/.github/actions/" not in line:
                self.assertRegex(line, r"@[0-9a-f]{40} ")
        for forbidden in ("pull_request_target", "secrets.", "upload-artifact", "actions/cache",
                          "GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY", "continue-on-error", "self-hosted"):
            self.assertNotIn(forbidden, WORKFLOW)

    def test_commands(self):
        self.assertIn("working-directory: app", WORKFLOW)
        self.assertIn("python3 -B -m unittest discover -s scripts/ci -p 'test_tandoor_axiom*.py'", WORKFLOW)
        for command in ("tandoor_host_parity.py --host", "tandoor test --capture-axiom", "--locked --again --once --variant debug --json",
                        'TANDOOR_OUT="$PWD/build/classes/tandoor"', "axiom snapshot --repo . --target android",
                        'axiom pack --golden "$scratch/golden.axg"', "tandoor prepare-axiom --locked",
                        'axiom select --repo . --target android --manifest "$scratch/$2.tsv"'):
            self.assertIn(command, SCRIPT)
        self.assertEqual(SCRIPT.count("tandoor prepare-axiom --locked --once --variant debug --json"), 2)
        self.assertIn('bash -euo pipefail "$scratch/inventory.sh" </dev/null', SCRIPT)
        self.assertIn('git clone --quiet --no-local --no-tags --depth=1 app "$scratch/$tree"', SCRIPT)
        self.assertEqual(SCRIPT.count("axiom pack --golden"), 1)
        self.assertNotIn("--only", SCRIPT)
        self.assertNotIn("axiom run", SCRIPT)

    def test_reason_totals_are_allowlisted_and_match_selection(self):
        header = "tasks\treason\tlane\tselected\thistorical_us\n"
        row = ":Private\tcode-change\theavy\t2\t1024\n"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder).resolve() / "selection.reasons.tsv"
            path.write_text(header)
            self.assertEqual(control.reason_summary(path, 0), "")
            path.write_text(header + row + ":Other\tcode-change\tfast\t1\t98\n"
                            + "(unattributed)\tunsealed\tfast\t5\t0\n")
            self.assertEqual(control.reason_summary(path, 8), "code-change=3, unsealed=5")
            for data in (header + row, row, header + row.replace("code-change", "private test name"),
                         header + row.replace("heavy", "unknown"), header + row.replace("1024", "-1"),
                         header + row.replace("\t2\t", "\t-2\t"), header + row.replace("1024", "0\t1")):
                with self.subTest(data=data), self.assertRaises(ValueError):
                    path.write_text(data)
                    control.reason_summary(path, 1 if data == header + row else 2)

    def test_revision_outputs_redaction_and_cleanup(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            app = root / "app"
            app.mkdir()
            tools = root / "tools"
            tools.mkdir()
            # The stub log lives outside the disposable clones so we can check
            # the exact sequence even after the workflow has cleaned up.
            repo = Path(__file__).resolve().parents[2]
            for path in (control.SOURCE, control.TEST, Path("scripts/ci/tandoor_axiom_control.py")):
                (app / path).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(repo / path, app / path)
            (tools / "realpython").symlink_to(sys.executable)
            (tools / "expected").write_text(control.EXPECTED)
            for tool in ("python3", "tandoor", "axiom"):
                command = tools / tool
                command.write_text("""#!/bin/bash
set -eu
case "$*" in
  *control.py*) exec "$AXIOM_HOME/realpython" "$@" ;;
esac
echo "private test name" >&2
case "$*" in
  *host_parity.py*) test "$PWD" = "$scratch/reference"; stage=reference ;;
  test\ --locked*)
    test "$PWD" = "$scratch/reference"
    test -z "${TANDOOR_OUT-}${PRIVATE_SENTINEL-}"
    # A build may drain stdin and exit successfully. Even so, a failed
    # selection below must fail the job, and no parent input may leak in.
    cat > "$AXIOM_HOME/stdin"
    stage=ordinary ;;
  *suite.py*)
    test "$PWD" = "$scratch/native"
    test "$*" = "-B scripts/ci/tandoor_axiom_suite.py $3 $scratch"
    test ! -e "$scratch/inventory-complete"
    case "$3" in
      unchanged) test -f "$scratch/unchanged.txt"; test ! -e "$scratch/edited.txt" ;;
      edited|clean) test -f "$scratch/edited.txt" ;;
      *) exit 1 ;;
    esac
    stage="$3-suite"
    if [[ $(cat "$AXIOM_HOME/mode") == "$stage" ]]; then exit 1; fi
    if [[ $3 == clean && $(cat "$AXIOM_HOME/mode") == dirty ]]; then
      touch "$scratch/relocated/untracked"
    fi ;;
  *relocation.py*)
    test "$PWD" = "$scratch/native"
    test "$TANDOOR_OUT" = "$scratch/native/build/classes/tandoor"
    test "$#" = 4
    test "$*" = "-I -B scripts/ci/tandoor_axiom_relocation.py $scratch"
    test ! -e "$scratch/inventory-complete"
    test "$(tail -1 "$AXIOM_HOME/log")" = clean-suite
    test "$(cat "$scratch/golden.axb")" = "private golden"
    test "$(git -C "$scratch/relocated" rev-parse HEAD)" = "$sha"
    test ! -L "$scratch/relocated"
    test ! -e "$scratch/relocated/build"
    test ! -e "$scratch/relocated/.git/objects/info/alternates"
    for tree in reference native; do
      test ! "$scratch/relocated/scripts/ci/tandoor_axiom_control.py" -ef "$scratch/$tree/scripts/ci/tandoor_axiom_control.py"
    done
    echo "private test name"
    if [[ $(cat "$AXIOM_HOME/mode") == relocation ]]; then exit 1; fi
    stage=relocation ;;
  *execution.py*)
    test "$PWD" = "$scratch/native"
    test "$*" = "-B scripts/ci/tandoor_axiom_execution.py $scratch"
    test ! -e "$scratch/inventory-complete"
    tail -n 1 "$scratch/edited.txt" | cmp - "$AXIOM_HOME/expected"
    echo "private test name"
    if [[ $(cat "$AXIOM_HOME/mode") == rejected ]]; then exit 1; fi
    stage=execution ;;
  *inventory.py*)
    test "$PWD" = "$scratch/native"
    case "$*" in
      *" --manifest $scratch/capture/classpaths.tsv") ;;
      *" --manifest $scratch/prepared.tsv --preparation $scratch/prepare.json") ;;
      *" --manifest $scratch/edited.tsv --preparation $scratch/edited.json") ;;
      *) exit 1 ;;
    esac
    stage=inventory ;;
  *)
    test "$PWD" = "$scratch/native"
    test "$TANDOOR_OUT" = "$PWD/build/classes/tandoor"
    test "$TANDOOR_STRICT_IMPORT" = 1
    stage=$1
    echo "private test name"
    mode=$(cat "$AXIOM_HOME/mode")
    if [[ $stage == test ]]; then
      mkdir "$scratch/capture"
      echo "private test name launch" > "$scratch/capture/classpaths.tsv"
    elif [[ $stage == pack ]]; then
      test "${!#}" = "$scratch/golden.axb"
      echo "private golden" > "${!#}"
    elif [[ $stage == prepare-axiom ]]; then
      cp "$scratch/capture/classpaths.tsv" "${!#}"
      if [[ ${!#} == */"$mode".tsv ]]; then echo "private test name change" >> "${!#}"; fi
    elif [[ $stage == select ]]; then
      reasons="${!#%.txt}.reasons.tsv"
      test "${10}" = "--reasons-out"
      test "${11}" = "$reasons"
      if [[ ${!#} == */edited.txt && $mode != miss ]]; then
        if [[ $mode == extra ]]; then cat "$scratch/unchanged.txt" > "${!#}"; fi
        cat "$AXIOM_HOME/expected" >> "${!#}"
      else
        case "$mode" in
          missing) ;;
          extra|dropped) echo "Private#private test name" > "${!#}" ;;
          always) cat "$AXIOM_HOME/expected" > "${!#}" ;;
          same_class) sed 's/#.*/#unrelated/' "$AXIOM_HOME/expected" > "${!#}" ;;
          failed) exit 1 ;;
          symlink) ln -s /dev/null "${!#}" ;;
          empty|miss|rejected|edited|prepared|relocation|dirty|*-suite) touch "${!#}" ;;
        esac
      fi
      if [[ -f ${!#} ]]; then
        echo 'tasks\treason\tlane\tselected\thistorical_us' > "$reasons"
        count=$(awk 'END {print NR}' "${!#}")
        if [[ $count != 0 ]]; then
          echo "private test name\tcode-change\tfast\t$count\t0" >> "$reasons"
        fi
      fi
    fi ;;
esac
echo "$stage" >> "$AXIOM_HOME/log"
""")
                command.chmod(0o755)

            def git(*args):
                return subprocess.check_output(["git", "-c", "user.name=test", "-c", "user.email=test@example.com",
                                                "-c", "commit.gpgSign=false", *args], cwd=app, text=True).strip()

            git("init", "-q")
            git("add", ".")
            git("commit", "-qm", "fixture")
            sha = git("rev-parse", "HEAD")
            env = dict(os.environ, PATH=f"{tools}:{os.environ['PATH']}", RUNNER_TEMP=folder, GITHUB_WORKSPACE=folder,
                       AXIOM_HOME=str(tools), JAVA_HOME=folder, ANDROID_HOME=folder, TANDOOR_HEAP="3g",
                       TANDOOR_THREADS="2", TANDOOR_CMDLINE_TOOLS="24.0", PRIVATE_SENTINEL="private")
            for mode in ("empty", "missing", "extra", "failed", "stale", "miss", "symlink", "truncated", "rejected",
                         "edited", "prepared", "dropped", "always", "same_class",
                         "unchanged-suite", "edited-suite", "clean-suite", "relocation", "dirty"):
                with self.subTest(mode=mode):
                    (tools / "mode").write_text(mode)
                    (tools / "log").write_text("")
                    env["GITHUB_SHA"] = "0" * 40 if mode == "stale" else sha
                    script = SCRIPT
                    if mode == "truncated":
                        # Simulate a shell that stops after the reference without failing.
                        script = SCRIPT.replace('cd "$scratch/native"', "exit 0")
                    result = subprocess.run(["bash", "-c", script], cwd=root, env=env,
                                            input="parent input", capture_output=True, text=True)
                    self.assertEqual(result.returncode == 0, mode in ("empty", "extra"), result.stderr)
                    failures = {
                        **{f"{phase}-suite": f"Failed during {phase} suite execution"
                           for phase in ("unchanged", "edited", "clean")},
                        "relocation": "Failed during native golden relocation",
                        "dirty": "Failed during native golden relocation",
                        "dropped": "edited selection validation",
                        "always": "unchanged selection validation",
                        "same_class": "unchanged selection validation",
                        "prepared": "prepared inventory comparison",
                        "edited": "edited inventory comparison",
                        "rejected": "Failed during selected test execution",
                        "missing": "unchanged selection validation", "failed": "unchanged selection",
                        "stale": "Application revision mismatch", "miss": "edited selection validation",
                        "symlink": "unchanged selection validation", "truncated": "Inventory script did not complete",
                    }
                    if mode in failures:
                        self.assertIn("::error::", result.stdout)
                        self.assertIn(failures[mode], result.stdout)
                    self.assertEqual("Verified selected test execution" in result.stdout, mode in ("empty", "extra"))
                    self.assertNotIn("private test name", result.stdout + result.stderr)
                    self.assertNotIn("private golden", result.stdout + result.stderr)
                    self.assertFalse(list(root.glob("host-inventory.*")))
                    stages = (tools / "log").read_text().splitlines()
                    if mode != "stale":
                        self.assertEqual((tools / "stdin").read_bytes(), b"")
                    if mode == "truncated":
                        self.assertEqual(stages, ["ordinary", "reference"])
                    elif mode == "stale":
                        self.assertFalse(stages)
                    if mode == "extra":
                        self.assertIn("::warning::1 unrelated tests selected", result.stdout)
                        self.assertIn("code-change=1", result.stdout)
                        self.assertIn("code-change=2", result.stdout)
                    if mode in ("empty", "extra"):
                        self.assertEqual(stages, ["ordinary", "reference", "test", "inventory", "snapshot", "pack",
                                                  "prepare-axiom", "inventory", "select", "unchanged-suite",
                                                  "prepare-axiom", "inventory", "select", "edited-suite",
                                                  "execution", "clean-suite", "relocation"])
