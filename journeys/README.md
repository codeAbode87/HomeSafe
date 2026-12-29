# Journey model

`nines.yaml` and the files it includes describe the app as a graph: its screens (nodes), what can differ on entering
each (parameters), and the actions between them (edges). [Nines](../tools/nines/UPSTREAM.md) counts from that
graph everything that should be exercised, plans the cheapest walks that cover it, runs them on apksim against the
fake Frigate, and reports coverage per level (J1 screens, J2 states, J3 transitions, up to J7).

```bash
python3 -m venv build/journey-venv
source build/journey-venv/bin/activate
python3 -m pip install PyYAML==6.0.3
export PATH="$PWD/scripts/ci/nines-bin:$PATH"
scripts/journeys.sh build
nines check journeys/nines.yaml                      # the model loads; how many obligations it has
nines test journeys/nines.yaml --out build/nines     # plan, run, report: build/nines/coverage.html
nines look journeys/nines.yaml --at settings         # walk to a node and print what is on screen there
```

The scene starts the fake Frigate on `127.0.0.1:8971` and signs in as `admin` or `viewer` with the household or the
quiet data set, with or without the fake relay (`relay` context, `--relay`: Packages, Charging and Atlas show content with it and their "can't reach the server" screens without); the app runs with `--no-network`, as everywhere else on apksim. Nothing here signs in to the real
server.

To add a screen: `nines look` at the node it is reached from, write its node and the edge in (and Back out), run
`nines test`. The briefs in nines' `agents/` folder say how, one screen at a time.

## What counts, and how it is kept honest

The scenario count is every screen, every entry state, every transition and every screen under each disturbance
(rotation, recreation, process death, dark mode, large text…), plus the pairs a screen declares as interacting
(`interactions:`). A screen or edge that no walk can reach or recognise yet is `pending: <why>`: it stays in the count
and against the coverage figure until someone makes it real.

`inventory.json` is the code's own list of what the model must hold: every drawer app, tab, page, route, dialog,
sheet, menu, back-owning overlay, `*Screen`, state type and deep link the `commonMain` sources declare, extracted by
text analysis from `inventory.yaml` (no Gradle, no language model):

```bash
nines inventory --config journeys/inventory.yaml --out journeys/inventory.json   # regenerate after changing UI code
nines audit journeys/nines.yaml --inventory journeys/inventory.json              # what no screen of the model covers
```

## Pull requests and nights

```bash
scripts/journeys.sh build     # the APK and the fake Frigate
scripts/journeys.sh audit     # strict inventory and model validation on PRs and main
scripts/journeys.sh session   # soft keyboard, process death, return as viewer
scripts/journeys.sh smoke     # home, moments, settings, quick switcher
scripts/journeys.sh pr        # optional local change-based gate
scripts/journeys.sh nightly   # everything, plus a depth sample that changes each night
```

`pr` fails when the inventory is stale, when a walk the change can reach fails, or when `nines gate` finds a new page,
dialog or state the model does not claim, a new surface that is only `pending`, a changed UI file no screen's
`sources` names, or a changed screen whose scenarios are not covered. Its report says what to add. `nightly` runs the
whole core plan with re-planning rounds, samples the deeper levels with the day as its seed, audits the model against
the inventory, and compares coverage with the night before. Neither uses a language model: a run replays planned
walks.

The [nightly workflow](../.github/workflows/journey-model.yml) uses the committed Tandoor lock to build
the debug APK and fake Frigate. It verifies the APK signature, debug package and first frame in offline
apksim. Both `session` and `nightly` take the absolute path to `.tandoor/debug/androidApp/androidApp-debug.apk`
through `NINES_APK`. The local `scripts/journeys.sh build` makes the same two from the same lock, with the pinned
Tandoor ([scripts/tandoor](../docs/tandoor-android.md)), where the models look for them.

Nines starts the fake on the runner through `fake-frigate/build/install/fake-frigate/bin/fake-frigate`.
Keep the private runtime under `RUNNER_TEMP` until both plans finish. The headless apksim container uses
host networking to reach the fake and mounts the APK read-only alongside a writable screenshot directory.
Scheduled and manual runs upload both reports as `model-journeys`. Same-repository PRs that change the
workflow or its preparation scripts run `session` without reading or updating the nightly coverage baseline.

On main, startup-perf runs `smoke` on the optimized benchmark APK before Play. Pull requests from this repository
also run it when the journey model or its test harness changes. Set `NINES_APK` to an
absolute APK path to reproduce it. Set `NINES_HOME` to use a local checkout with its own virtual environment.
An inventory match means a surface is accounted for. Only executed walks demonstrate coverage.
