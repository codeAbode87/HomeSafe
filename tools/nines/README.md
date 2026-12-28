# nines

Model-based UI journey testing for Android apps: write down an app's screens and the actions between them once, and
nines works out the cheapest walks that exercise them, runs the walks on a device, and tells you how much of the app
they covered, as a number with a real denominator.

The name is the goal: each level of coverage removes another share of the bugs that could get through, and the
calibration step measures how many.

```
model (YAML) ──► obligations ──► plan ──► run on a device ──► trace ──► coverage report
     ▲                                                          ▲
 a crawl of the app (draft, then reconcile)       any other runner that writes the same events
```

- **A model, not test scripts.** Nodes (screens and modal surfaces), what can differ on entering each (parameters),
  edges (actions with guards and effects), and scenes (how a role, a data set or a flag is made real). See
  [docs/model.md](docs/model.md).
- **A denominator counted from the model.** Seven levels, like function, statement, branch and path coverage:

  | Level | Every… |
  |---|---|
  | J1 Screens | node reached, recognised, its checks passing |
  | J2 States | class of every entry parameter |
  | J3 Transitions | edge |
  | J4 Parameter pairs | pair of values of two dimensions on a node |
  | J5 Transition pairs | edge followed by one that can follow it |
  | J6 Resilience | node put through rotation, recreation, process death, dark mode, large text… |
  | J7 Transition triples | three edges in a row |

- **Walks that are planned, not written.** The planner picks the fewest scenes that cover the obligations, then
  routes through each: a breadth-first search over (screen, variables), always toward the most valuable obligation
  per step, restarting when a fresh start is cheaper than walking back. It prints the postman optimum beside its
  own step count.
- **No app in the core.** Screens are recognised by selectors over the accessibility tree, edges are actions any
  executor can perform, backends are shell commands in the scene. Two executors: [apksim](https://github.com/aglose/apksim)
  (an APK as one process on a Mac or in a Linux container: seconds per walk, many at once) and adb (an emulator or a
  phone).
- **No model at run time.** A run replays a plan: it costs no tokens and gives the same answer twice. Language
  models help where judgment is needed, one screen at a time, and a run checks their work: see
  [agents/](agents/README.md).

## Install

```bash
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
```

Python 3.10 or later, PyYAML. The apksim executor needs `apksim` 0.37 or later on the `PATH`.

## From nothing to a coverage number

```bash
# 1. Let apksim's crawler find the screens, and draft a model from what it found.
nines crawl app.apk --out crawl -- --no-captures --max-seconds 300
nines import-crawl crawl/crawl.json -o nines.yaml

# 2. The draft runs as it is: plan the walks, run them, read the report.
nines test nines.yaml --apk app.apk --out out
open out/coverage.html

# 3. Make the model say what the app means: names, selectors, parameters, checks (agents/ has the briefs),
#    and keep it honest against the app as it changes.
nines check nines.yaml
nines reconcile nines.yaml crawl/crawl.json --live --apk app.apk --strict
```

Pieces of that:

```bash
nines look nines.yaml --at settings --apk app.apk         # walk to a node, print what is on screen there
nines plan nines.yaml --levels J5 -o plan.json            # J5 and everything below it (the default is `core`: what the scenario count counts)
nines plan nines.yaml --changed $(git diff --name-only main)   # only what the diff can reach
nines run nines.yaml plan.json --apk app.apk -j 4 --out out
nines report nines.yaml out/trace.jsonl other-runner/ --baseline main-coverage.json --fail-under J3=100
nines calibrate nines.yaml plan.json --mutants mutants.yaml --escapes escapes.yaml
nines audit nines.yaml --inventory inventory.json --strict   # what the app has that no node covers
nines gate nines.yaml --inventory inv.json --base-inventory base-inv.json --coverage cov.json --changed $(git diff --name-only main)
nines nightly nines.yaml --apk app.apk --out nightly --inventory inv.json --crawl-seconds 300 --baseline main-coverage.json
```

Declare the whole app first and grow the numerator later: a node or edge marked `pending: "reason"` counts in the
denominator before any walk can reach it, and the report leads with the scenario coverage against a target. What counts as a scenario is the model's call
(`scenarios:` in [docs/model.md](docs/model.md)): by default J1, J2, J3 and J6 whole, plus the J4 pairs a screen declares
as interacting; the rest of J4 and J5, J7 are depth, still reported and still run by the nightly sample.

`nines test` plans again for what a failed walk left behind (`--rounds`), so one failure costs its own obligation
and not everything planned after it. `nines run` exits 1 when a walk failed, when coverage fell against `--baseline`, or when a level is under its
`--fail-under` floor. It writes `trace.jsonl`, `coverage.html`, `coverage.md` (fit for a CI job summary),
`coverage.json`, `junit.xml`, and a bundle (the screen, its tree, the log, what was expected) for every failure.

## Enforcing coverage on pull requests

`nines gate` is the cheap check for a pull request: it needs no device, only files earlier steps already made (the model,
the app's inventory now and on the base branch, this change's `coverage.json` and the base's). It exits 1 on any violation
and prints Markdown grouped by rule, each violation with its fix in one line:

| Rule | Fails when |
|---|---|
| `unclaimed` | an inventory item no node `covers` and no `inventory.ignore` explains |
| `stale` | a `covers` or ignore id the inventory no longer has |
| `new-pending` | an item this change added is claimed only by pending nodes: new surfaces are verified, not parked |
| `unowned-source` | a changed file matching `gate.ui_globs` (or `--ui-glob`) that no node's `sources` matches |
| `changed-uncovered` | a core scenario of a node whose sources changed is uncovered in `--coverage` |
| `regression` | `--coverage` is lower than `--base-coverage` (the ratchet) |
| `model-invalid` | the model does not load |

Add the output to the job summary and make the job required; the fix to each line is the change the author makes.

## The nightly run

`nines nightly MODEL --apk APK --out DIR` is the unattended run: the core plan (with re-planning rounds), then a depth run
of `--depth-sample` (default 150) uncovered J4/J5/J7 obligations the scenario count leaves out, drawn with `--seed`
(default: the day number, so each night differs and any night can be reproduced), then optionally a crawl reconciled
with the model (`--crawl-seconds`) and the inventory audit (`--inventory`). DIR gets the usual report over everything,
`nightly.md` (scenario coverage and its change against `--baseline`, failed walks with their bundles, findings, unmapped
screens, the audit, the seed) and `nightly.json`. It exits 1 when a walk failed or crashed, scenario coverage fell, the
audit is not ok, or the crawl found screens no node claims. A crawl that cannot run is reported, not fatal.

## What a run checks

At every step: the screen is the node the model says, its checks hold, the app has not crashed, the log has no line
the model calls a failure, and nothing unrecognised is on screen. At every perturbation: the same node with the same
parameter classes afterwards, and again once it is undone. After every walk: the scene's own `verify` commands (a
fake backend's "no request I did not expect").

## How sure is it

Coverage says what was exercised, not what a bug's chance of escaping is. Two things turn it into a measured
number:

- **Seeded faults.** `mutants.yaml` lists builds with one deliberate fault each (a wrong destination, state lost on
  rotation, an error branch that renders nothing). `nines calibrate` runs the plan against each and reports the
  share caught, its 95 % lower bound, and that share as nines.
- **The escape ledger.** `escapes.yaml` files every bug that reached a user under the level that would have caught
  it, or under `none` when the model had no node, parameter or edge for it. `none` is the model's own gap, and the
  reason to keep reconciling it with a crawl.

## Layout

| Path | |
|---|---|
| `src/nines/` | the framework ([docs/DESIGN.md](docs/DESIGN.md) has the modules and the algorithms) |
| `docs/model.md` | the model format |
| `examples/composeapp/` | a model of apksim's test app |
| `agents/` | briefs for the per-screen work a small language model can do |
| `tests/` | `pytest`; the tests that drive a real app run when `NINES_COMPOSEAPP_APK` points at apksim's test app |
