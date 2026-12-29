# Android debug with Tandoor

Use JDK 21 and the Android SDK. The exact Tandoor revision and SDK packages are in
[the native workflow](../.github/workflows/tandoor-native.yml). From a clean clone,
put that revision's release binary on PATH and run

```sh
tandoor build :androidApp --variant debug --locked --once
tandoor test --variant debug --locked --again --once
```

These commands consume the tracked Android model without running Gradle.
The lock covers debug only. Do not use the debug signing fallback in the
generated model for a Play release.

With Greenlight v0.6.0 and Docker installed, run the remaining checks from
a checkout without Gradle APK outputs. The adapter stages APKs under build/
for the same headless runner CI uses. It refuses to overwrite existing APKs.

```sh
TANDOOR_CMDLINE_TOOLS=24.0 python3 -B scripts/ci/tandoor_greenlight.py
python3 -B scripts/ci/tandoor_device_apks.py
scripts/ci/apksim-device-tests.py ghcr.io/aglose/apksim:0.104.0 apksim-results --isolate-e2e
```

On pull requests, `ci-green` requires the native job for changes to the build
model, lint baselines, Greenlight configuration, Tandoor CI scripts, device
test runner or native runner configuration. It also runs for Android and JVM
sources, manifests, resources and tests, including inherited common source
sets, Compose resources, shared UI and integration tests, Room schemas,
the Compose stability file and the debug keystore. Both sides of a rename
count. New source sets select native checks by default. Desktop, iOS, Skia,
release-only app files, CLI journeys and screenshots stay separate.
Source changes alone do not run the Gradle model comparison.

Changes to the preview overlay, R8 rules or preview workflow require the
preview APK comparison. Changes to the version catalog, Android app build
script, preview comparison script or CI selector require both. A selected
required job that fails, is cancelled or gets skipped blocks the merge.
Runs started by hand on a branch other than
`main` follow the same rules against its merge base with `main`, because the
PR autopilot and dependency updates merge on them. See [the path rules](../scripts/ci/tandoor_checks.py).

Changes to Gradle scripts, properties, build logic, the wrapper, the
`gradle/` directory, committed XDL or lock files, or the check's own wiring
also run the strict debug comparison below as the last native step. It uses
a disposable clone of the tested commit with a fresh Gradle home and no
inherited tokens. Gradle downloads its wrapper distribution, daemon JDK
and dependencies as needed. A mismatch fails the native job. Other native
runs, including the standalone push to `main`, stay Gradle-free.

The native job runs full suites. Keep the existing required Gradle CI jobs
for Axiom selection and recording, Compose stability, startup comparison
and publishing. The native workflow does not publish or use release secrets.

## Host test parity

On pull requests that select native CI and run the full Gradle unit suite,
**Host test parity (shadow)** compares the passing cases for the same merge
commit. Changes to the comparison scripts, `ci.yml` or `tandoor-native.yml`
request a full run. Ordinary changes keep Axiom selection. The comparison
skips selected runs because Axiomatic v0.14.0 reports requested IDs, which
can differ from the cases executed.

Each native PR run exports a digest, and a full reference run on that PR
exports a second one. These additional artifacts contain the commit, plan,
format version, counts and hashed module, class and test identities. They
expire after three days. The comparison checks repeated cases as well as
missing and extra cases. Missing evidence or a mismatch fails the separate
shadow job and adds a warning to the run summary. The workflow allows
that job to fail so the PR autopilot, `ci-green` and publishing gates stay
independent of that job. Pushes and manual runs do not export these digests.

## Device test parity

**Device test parity (shadow)** runs separately on pull requests selected
for native CI, including changes to the apksim workflow. Both producers use
the same merge commit. The Gradle job exports results while the compiled
classes and Axiom record are still available. When Axiom selects tests,
the exporter reconstructs the class or method filters the runner actually
used. The comparison checks that scope against the full native run and
reports how many native cases were outside it. If selection fell back to
running everything, the comparison checks every suite.

Native CI also checks Axiom selection in a separate shadow replay. The
full native apksim run remains authoritative. The existing Gradle PR gate
and its Axiom recording and selection stay unchanged.

After a successful native recording on `main`, CI caches per-suite Axiom
snapshots, a test-to-suite index and a manifest keyed by the commit SHA.
A same-repository PR targeting `main` can replay only its exact base commit
after checking the merge commit's first parent, checksums, Axiom version,
lock and suite inventory. A missing or incompatible baseline leaves the
full run in place. Adapter changes and manual recording runs can also
exercise a same-build replay. That result cannot establish cross-build
coverage.

Adding, removing or moving a test class invalidates the baseline. Changed
test bytecode selects every recorded test in the affected suite. The
replay always includes unwitnessed tests and isolated installed-app E2Es.
It checks the expanded class and suite filters against the full run's XML,
including new cases, repeated invocations and retries. A mismatch fails
the shadow comparison. The verifier reports aggregate counts and flags a
full replay so it cannot be mistaken for a reduction in test work.

Both paths run every installed-app E2E. The native runner isolates those
tests in fresh JVMs, so the comparison reports them separately. It checks
case identities, repeated cases and retry differences. Missing or skipped
results cannot establish parity. The existing apksim reports stay in place.
The shadow job downloads only the two three-day device digests containing
suite names, run metadata, hashed identifiers and retry counts. It warns
on failure without gating the merge. Nightly, main and manual runs keep
their existing behavior.

## Updating the model

After changing the Gradle build, check for drift with
`TANDOOR_STRICT_IMPORT=1 tandoor check --gradle --android-only --variant debug`.
To regenerate, work in a disposable clone of the committed change with no
local credentials. Remove only tracked tandoor.xdl files and tandoor.lock there.
Run `TANDOOR_STRICT_IMPORT=1 tandoor import --android-only --variant debug` and
`tandoor check --android-only --variant debug --offline --model .tandoor/gradle.json`.
Resolve all gaps and classpath order differences. Review generated files for
machine paths and sensitive values before committing. Never commit .tandoor/.

The manual Android comparison checks the tracked debug model separately.
Its Gradle reference builds and the signed comparison import fresh models
inside disposable clones. A successful debug build does not qualify a release.
