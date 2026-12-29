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

On same-repository pull requests selected for native CI, the
[device routing check](../scripts/ci/tandoor_device_route.py) compares
the merge commit with its first parent. A production Kotlin or Java addition
or edit in a supported Android source set can reuse the full native run.
The same applies to regular files added or edited under
`resources/src/commonMain/composeResources/` in these formats.

- `values/` and `values-es/` XML containing supported strings and plurals
- `drawable/` XML and JPG files, and `font/` TTF files
- `files/` assets with bin, car, env, json, txt or webp extensions

For resource edits the selector checks the entire tracked tree’s paths
and modes and reads the values XML from Git. After staging, the
[resource check](../scripts/ci/tandoor_device_resources.py) verifies
the APK against the merge commit, including independently encoded values.
This check also runs when qualifying its CI wiring. A mismatch stops the
job before the device suites can report success.

Regular XML additions and edits to Android launcher icons and shared
notification and shortcut drawables can also use the native route. The
debug launcher background overrides the main one, so edits to the hidden
main background keep the Gradle reference run. The [icon check](../scripts/ci/tandoor_device_icons.py)
checks the effective sources against the merge commit and independently
links them with AAPT2 using the staged debug APK’s resource IDs. Resource
table entries and binary XML, including inline drawables, must match.

The same route accepts edits to `strings.xml` in the app’s main and shared
Android resources (default and Spanish) and the app’s default debug
resources. The [text check](../scripts/ci/tandoor_device_strings.py)
independently links strings and plurals with AAPT2 and checks the staged
APK. Unsupported XML and edits to hidden values retain the Gradle reference
run. Debug overrides the main `app_name` (`HomeSafe`), and the app overrides
six shared shortcut labels in both languages.
Each Android check runs for its eligible edits and alongside Gradle
for changes to its verification code or workflow. A mixed PR
must also pass the Compose check if it changes Compose assets. All
applicable checks finish before device tests start.

A PR can also add or edit Kotlin device tests without changing production
code. The selector accepts up to 64 supported `*Test.kt` files of at most
256 KiB each in the existing Android device suites. It checks the
[declarations](../scripts/ci/tandoor_device_sources.py) against the merge
commit’s file contents. Before the native run counts, the validator repeats
that check and requires each changed test class and its methods to match
the compiled JUnit methods and the expected suite’s XML results.

For edits to `AppHandoffJourneyTest`, each test method must run once for
each `InnerApp` entry. For `AppReplacementJourneyTest`, it must run for
each ordered pair of distinct entries. Both routing and final validation
check the enum against the same merge commit. Only a simple declaration
with 2–16 unique uppercase entries is supported. A missing or unsupported
enum keeps these test edits on Gradle and Axiom. Changes to the checked-out
enum after routing prevent the native job from supplying proof.

Accompanying common or Android host tests and Markdown files under `docs/`
are allowed. Device helper edits, unsupported test declarations, build
changes, deletions, renames, unsupported resource layouts and unknown
inputs keep the Gradle and Axiom path.

When the full native run replaces Gradle, **Device tests** still audits
the journey model. The native job launches all suites without selection,
isolates the installed-app E2Es and validates fresh reports against the
compiled test inventory. `ci-green` requires both jobs to pass and both to
report the exact merge SHA. The native run retains the JUnit XML,
summary and results JSON as `apksim-results` for seven days. It excludes raw
logs, selection files and Axiom records.

**Device test parity (shadow)** runs on pull requests that still have both
a Gradle reference and a native run, including changes to the apksim
workflow. Both producers use the same merge commit. The Gradle job exports
results while the compiled classes and Axiom record are still available. When Axiom selects tests,
the exporter reconstructs the class or method filters the runner actually
used. The comparison checks that scope against the full native run and
reports how many native cases were outside it. If selection fell back to
running everything, the comparison checks every suite.

Both paths run every installed-app E2E. The native runner isolates those
tests in fresh JVMs, so the comparison reports them separately. It checks
case identities, repeated cases and retry differences. Missing or skipped
results cannot establish parity. The existing apksim reports stay in place.
The shadow job downloads only the two three-day device digests containing
suite names, run metadata, hashed identifiers and retry counts. It warns
on failure without gating the merge. Main still records Axiom witnesses
with Gradle.

## Nightly device tests

For pull requests changing either nightly device workflow, adapter or tests,
the existing Gradle device job runs every suite even with a cached Axiom
record. It checks the merge commit against its first parent. This gives
the shadow comparison a full Gradle reference without a second Gradle
build. The native side of that comparison still isolates installed-app
E2Es.

Scheduled and manual runs of `device-tests-nightly.yml` call
`tandoor-nightly.yml`. The latter also runs directly on same-repository
pull requests touching those files and by manual dispatch. It assembles the
locked Tandoor APKs once and checks their hashes before and after each of
two runs on the pinned apksim image. The full run
shards journeys. The `--one-process` run includes journeys in the app
suite and runs each suite in one JVM so earlier tests can expose leaks.
Both modes run installed-app E2Es together. A test that fails in one
process and passes alone still fails the one-process run.

The [qualification run](https://github.com/codeAbode87/HomeSafe/actions/runs/52477007617)
for #463 matched all 4,711 cases across both native modes. This comparison
does not measure one-process parity with Gradle or behavior on a physical
device.

Use **Nightly device tests** to run both modes and retain their reports.
The `apksim-results` and `apksim-results-one-process` artifacts contain
XML, `results.json` and `summary.md` for seven days. Raw logs stay on the
runner. Failures, flakes, missing results or differences between modes
fail the run. Only scheduled failures open or update an issue.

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
