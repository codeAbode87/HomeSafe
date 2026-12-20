"""`nines init DIR`: write a starter adapter for an app (a commented model, an inventory config, a README and the
calibration stubs). Nothing is overwritten: if any file exists, nothing is written.

    nines init journeys --package com.example.app --apk app/build/outputs/apk/debug/app-debug.apk
"""
from __future__ import annotations

import argparse
import os
import re
import sys

NINES_YAML = """\
# The model of {name}: its screens (nodes), the actions between them (edges), and how a test run is set up (scene).
# Start from a crawl instead of writing this by hand (see README.md), then edit what the crawl got wrong.
# Reference: docs/model.md in the nines repository. `nines check nines.yaml` lists every problem at once.
app:
  name: {name}
{package_line}\
{apk_line}\

# Scene parameters, fixed for a whole walk; every valid combination is a candidate scene. One is enough to start.
# Add an axis per thing the app behaves differently on: a role, a data set, a flag.
contexts:
  data: [default]

scene:
  # Backends the app talks to, started before the walks and stopped after (a fake server, a local database):
  # services:
  #   - cmd: "./fake-backend --port 8971"
  #     ready: {{tcp: 8971}}
  launch:
    fresh: true                  # no app data at the start of every walk
    # options: ["--no-network"]  # the executor's own command line (apksim's)
  # Steps from the launcher to the start node: sign in, accept a permission, skip an onboarding.
  # start:
  #   - tap: {{text: "Continue"}}
  #   - type: {{into: {{id: user}}, text: "tester"}}
  #   - wait: {{present: {{id: home_feed}}, timeout_ms: 20000}}

oracles:
  log_fail: ["FATAL EXCEPTION", "\\\\bANR in\\\\b"]   # a log line matching one of these fails the step
  unknown_screen: warn           # fail | warn | ignore: arriving where no node matches

# The node a walk begins on, after the scene's start steps. Fill this in (for example `home`); the model does not
# load until it names a node that exists below.
start: CHANGE_ME

nodes:
  # CHANGE_ME:
  #   title: Home
  #   match: {{all: [{{id: home_feed}}]}}     # how the screen is recognised (a test tag, a text, a class)
  #   checks: [{{present: {{id: bottom_nav}}}}]
  #   sources: ["app/src/**/Home*.kt"]      # the files that draw it: --changed plans only what a diff reaches

edges:
  # - {{id: home_to_settings, from: CHANGE_ME, to: settings, do: [{{tap: {{text: Settings}}}}]}}

# What the app has that no node covers is a blind spot. `nines inventory` + `nines audit` list them; say here which
# inventory items are deliberately no node:
# inventory:
#   ignore:
#     "route:debug/*": debug-only screens
"""

INVENTORY_YAML = """\
# What the app declares, read from its sources: `nines inventory --config inventory.yaml --out inventory.json`.
# Reference: docs/inventory.md. Paths are relative to `base` (default: the directory you run the command from).
# base: .
roots: ["app/src/main", "app/src/commonMain"]      # globs of source folders: Kotlin, Java and XML are read
exclude: ["**/*Preview*", "**/*Fixtures*", "**/*Test*/**"]
skip_annotated: ["@Preview"]                        # ignore code inside functions carrying these

rules:
  # --- Jetpack Compose --------------------------------------------------------------------------------------------
  # Screens: composable functions named ...Screen at the top level of a file.
  - {{kind: screen, functions: ".*Screen$", annotated: "@Composable", top_level: true}}
  # Dialogs, sheets and menus, by call site (the id names the file and the function that shows it).
  - {{kind: modal, calls: [AlertDialog, ModalBottomSheet, DropdownMenu, DatePickerDialog, Dialog, Popup]}}
  # Tabs and pages: the entries of enums and the subtypes of sealed types that name destinations. Edit the names.
  # - {{kind: tab, enum: [MainTab]}}
  # - {{kind: page, sealed: [Destination], enum: [SettingsTopic]}}
  # - {{kind: page, declarations: ".*Route$", id_prefix: "route."}}
  # Every state the UI distinguishes: the subtypes of sealed UiState types, the entries of status enums.
  # - {{kind: state, sealed_matching: ".*UiState", enum_matching: ".*Status"}}
  # - {{kind: deeplink, declarations: ".*DeepLink$"}}

  # --- Fragments, Activities and Jetpack Navigation (XML) -----------------------------------------------------------
  # - {{kind: page, xml_tags: [fragment, activity, dialog], in: ["**/res/navigation/*.xml"], id_attr: "android:id"}}
  # - {{kind: screen, manifest_activities: true}}
  # - {{kind: screen, classes_extending: [Fragment, AppCompatActivity, ComponentActivity]}}

# Optional counts, per source root, of whatever a regular expression finds (group 1 is the value):
# stats: {{test_tags: 'testTag\\("([^"]+)"\\)'}}
"""

MUTANTS_YAML = """\
# Seeded faults for `nines calibrate MODEL plan.json --mutants mutants.yaml`: builds of the app with one deliberate
# fault each. The share the walks catch is the measured detection rate. Each needs exactly one of `apk` or `build`
# (a command, run in this folder, whose last line of output is the APK's path).
[]
# - id: wrong-destination
#   description: the settings row opens the profile page
#   build: ./make-mutant.sh wrong-destination
# - id: state-lost-on-rotation
#   description: the draft is cleared when the screen rotates
#   apk: mutants/state-lost-on-rotation.apk
"""

ESCAPES_YAML = """\
# The ledger of bugs that reached users, for `nines calibrate ... --escapes escapes.yaml`. File each under the level
# of coverage that would have caught it (J1 .. J7), or `none` when the model had no node, parameter or edge for it:
# `none` is the model's own gap, and the reason to keep reconciling it with a crawl.
[]
# - id: BUG-123
#   title: the receipt screen crashed for an empty order
#   level: J2
"""

README_MD = """\
# Journey tests for {name}

A model-based UI journey suite, run by [nines](https://github.com/aglose/nines). `nines.yaml` is the model of the
app, `inventory.yaml` says how to count what the app declares, and `mutants.yaml` / `escapes.yaml` measure how
sure the suite is. Paths below are relative to this folder; run them from the repository root when `inventory.yaml`
globs are relative to it.

## The five commands, in the order to adopt them

1. **Crawl, then import.** Let the app's screens find themselves, and get a draft model from them.

   ```bash
   nines crawl {apk} --out crawl -- --no-captures --max-seconds 300
   nines import-crawl crawl/crawl.json -o nines.yaml
   ```

   Compare it with the starter in this folder, fill the `start:` node, and run `nines check nines.yaml`.

2. **Test.** Plan the walks, run them on a device, read the report.

   ```bash
   nines test nines.yaml --apk {apk} --out out
   open out/coverage.html
   ```

   Then make the model say what the app means: names, selectors, parameters, checks, `sources:` per node.

3. **Inventory and audit.** Count what the code declares, and list what no node covers.

   ```bash
   nines inventory --config inventory.yaml --out inventory.json
   nines audit nines.yaml --inventory inventory.json --strict
   ```

   Declare an unwritten screen as a node with `pending: "reason"` and `covers: [item id]`; it counts in the
   denominator before any walk can reach it.

4. **Gate pull requests.** Run only what a change can reach, and require that a new screen comes with verified
   coverage. `ci/pr.sh` and `ci/github/pr.yml` in the nines repository are templates: copy them in, set the
   `NINES_*` variables.

5. **Nightly.** Run everything, sample depth with a seed that changes daily, and audit the model against the code
   and a crawl. `ci/nightly.sh`, `ci/github/nightly.yml`, or `ci/local-nightly.md` for a developer machine.

Calibration (`nines calibrate`, with `mutants.yaml` and `escapes.yaml`) comes last, once the walks are stable: it
turns coverage into a measured chance that a bug gets caught.
"""


def _name(package: str | None, dest: str) -> str:
    if package:
        return package.rsplit(".", 1)[-1]
    return re.sub(r"[^\w.-]", "-", os.path.basename(os.path.abspath(dest))) or "app"


def files_for(dest: str, package: str | None = None, apk: str | None = None) -> dict[str, str]:
    """{file name: content} of the starter adapter."""
    name = _name(package, dest)
    apk_path = apk or "app.apk"
    package_line = f"  package: {package}\n" if package else "  # package: com.example.app      # needed by the adb executor\n"
    apk_line = (f"  apk: {apk}\n" if apk else
                "  # apk: build/outputs/apk/debug/app-debug.apk   # relative to this file; --apk overrides it\n")
    return {
        "nines.yaml": NINES_YAML.format(name=name, package_line=package_line, apk_line=apk_line),
        "inventory.yaml": INVENTORY_YAML.format(),
        "README.md": README_MD.format(name=name, apk=apk_path),
        "mutants.yaml": MUTANTS_YAML,
        "escapes.yaml": ESCAPES_YAML,
    }


class ScaffoldError(RuntimeError):
    pass


def scaffold(dest: str, package: str | None = None, apk: str | None = None) -> list[str]:
    """Write the starter files into dest; returns their paths. Refuses to overwrite: it checks all of them first."""
    files = files_for(dest, package, apk)
    taken = [n for n in files if os.path.exists(os.path.join(dest, n))]
    if taken:
        raise ScaffoldError(f"{dest}: refusing to overwrite {', '.join(taken)}")
    os.makedirs(dest, exist_ok=True)
    written = []
    for n, text in files.items():
        path = os.path.join(dest, n)
        with open(path, "x", encoding="utf-8") as f:
            f.write(text)
        written.append(path)
    return written


def cmd_init(args) -> int:
    try:
        written = scaffold(args.dir, args.package, args.apk)
    except ScaffoldError as e:
        print(f"nines init: {e}", file=sys.stderr)
        return 1
    for p in written:
        print(f"wrote {p}")
    print(f"next: fill `start:` in {os.path.join(args.dir, 'nines.yaml')} (or draft it with `nines crawl` and "
          f"`nines import-crawl`); {os.path.join(args.dir, 'README.md')} has the order to adopt the rest")
    return 0


def register(subparsers) -> argparse.ArgumentParser:
    """Add `nines init` to the CLI's subparsers."""
    p = subparsers.add_parser("init", help="write a starter adapter (model, inventory config, README) into a folder",
                              description=__doc__.split("\n\n")[0])
    p.add_argument("dir", metavar="DIR", help="the folder to write into (created if missing)")
    p.add_argument("--package", help="the app's package name, e.g. com.example.app")
    p.add_argument("--apk", help="the APK, as the model's app.apk")
    p.set_defaults(fn=cmd_init)
    return p
