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
runs stay Gradle-free. That includes the standalone run on `main`, which starts every
night and after a merge that changes `tandoor.lock`.

The native workflow runs full suites without publishing or using release
secrets. Gradle still supports Axiom selection and recording and the local
Compose stability tasks (`stabilityCheck` and `stabilityDump`). CI uses the
locked Tandoor debug build for its required Compose stability gate.

## Cold-launch benchmark model

The [cold-launch gate](webrtc-live.md#cold-launch-regression-gate-ci) uses
pinned Tandoor on same-repository PR comparisons and on every push or
manual CI run on `main`. Each revision supplies its own debug XDL plus
the [tracked benchmark overlay](../ci/benchmarkRelease). The overlay replaces
the root, `androidApp` and `baselineprofile` XDL and the lock. Its manifest
binds the complete model to that revision's debug inputs, reviewed Gradle
configuration, public test fixture and Tandoor pin. Both `benchmarkRelease`
APKs build with the lock enforced, Gradle wrappers removed and an empty
Gradle home. Tandoor also builds the fake Frigate server.

The head must have an overlay for the current engine pin. Both timed APKs
use that engine. Two base cases require an independent strict Gradle import
in a separate checkout.

- If full Git history proves the base predates the overlay, the import
  supplies its model.
- When upgrading Tandoor, the base overlay must match its own revision’s
  `startup-perf` workflow pin and inputs exactly. The current engine must
  reproduce every base XDL file, lock and fixture digest from the import.
  Any difference blocks the upgrade.

A missing or invalid base or a deleted or stale model fails the gate. Fork PRs
and manual CI runs outside `main` retain Gradle builds. Release signing
and Play publishing stay in the [release job](release-to-play.md).

On same-repository PRs, [model input changes](../scripts/ci/startup-inputs.py)
including the overlay, engine pin, loader or regeneration scripts trigger
the sign-in smoke test and [qualification](../scripts/ci/qualify_startup_model.py).
Qualification compares every XDL file and the lock against a fresh strict
import, edits Kotlin in a disposable clone and repeats the import. Restoring
the tracked model must reproduce that second model and both imports' local
fixture properties. The normal launch comparison uses the actual revisions.

### Refresh the benchmark overlay

Commit the intended inputs first. For Gradle configuration changes, review
configuration-time reads before updating `CONFIG_SHA256` in
[`tandoor_startup_model.py`](../scripts/ci/tandoor_startup_model.py).
Use clean HomeSafe and Tandoor checkouts, including untracked files.
Check out the [pinned Tandoor revision](../scripts/ci/tandoor_startup_overlay.py)
with its binary built at `engine/target/release/tandoor`. Set `JAVA_HOME`
and `ANDROID_HOME`. From HomeSafe, use absolute paths without symlinks
and a new output directory outside both repositories.

```sh
python3 -I -B scripts/ci/regenerate_startup_model.py \
  --engine /absolute/tandoor --head "$(git rev-parse HEAD)" \
  --output /absolute/new-output
diff -ru ci/benchmarkRelease /absolute/new-output
```

Import online. An offline import with the pinned engine can record `?`
instead of each library's repository, and generation rejects that lock.
Review the differences, copy only the generated files into
`ci/benchmarkRelease/` and commit them for CI qualification.
Keep local properties and Gradle extraction files out of the overlay.

## Local Compose stability

From a clean HomeSafe checkout, use JDK 21, the Android SDK and the
`tandoor` executable on `PATH` as in the [stability workflow](../.github/workflows/tandoor-stability.yml).
The check builds the committed revision in disposable clones and downloads
checksum-pinned analysis tools into the JAR directory.

```sh
scratch="$(mktemp -d)"
scratch="$(cd "$scratch" && pwd -P)"
mkdir "$scratch/jars"
python3 -B -m scripts.ci.tandoor_stability_native \
  --sha "$(git rev-parse HEAD)" --jars "$scratch/jars"
```

To generate candidate baselines, append `--dump-dir "$scratch/candidates"`
to the command. Use a new absolute path outside the checkout without
symlinks. Dumping is incompatible with `--services-root`. The
comparison against existing baselines still runs and can fail. Review each
`<module>/stability/<leaf>.stability` under the candidate directory against
its tracked counterpart. Copy only intentional changes into the checkout
and rerun the check after committing them. The command never updates the
tracked baselines for you.

## Nightly Android lint

[Nightly Android lint](../.github/workflows/android-lint-nightly.yml) runs
Gradle's full debug lint once and gates its XML report with Greenlight
on the schedule and in the default manual `parity` mode.
Tandoor then checks a private copy of the same revision against that report.
The comparison checks each module, duplicate findings and the number of
suppressed findings at each severity. It uses the tracked debug model and
applies the verified overlay only for a matching debug services client.
After the findings match, Greenlight v0.6.0 checks the same native reports
against HomeSafe’s baselines. The nightly job reuses the executable from
its Gradle gate. The PR comparison installs that version without running
an extra check on the checkout. Raw native reports and Greenlight
diagnostics stay private. Greenlight reports new warnings without failing
the gate. New errors fail the gate, and the native adapter also rejects
errors before import. A warning mismatch still fails the parity check.

Both lint workflows can reuse the native CI dependency downloads for the
same runner OS, architecture and committed debug lock. They restore only
the files directory and copy verified dependencies into an isolated store
after checking them against the effective lock. A cache miss allows a cold
run. Neither lint workflow saves this cache or reuses compiled outputs.

In these lint workflows, only HomeSafe's main branch receives the optional
services configuration.
For a standalone run, choose `native-only` when dispatching Nightly Android
lint. This runs locked Tandoor lint and the same Greenlight baseline gate
without Gradle setup, a Gradle comparison or report uploads. A successful
standalone run leaves Gradle parity unverified.

The [PR comparison](../.github/workflows/tandoor-lint-parity.yml) exercises
the same adapter without credentials. Its unit tests use synthetic clients.
Run either workflow by hand to investigate a failure. Only scheduled runs
open or update issues. The nightly artifact retains the original Gradle
reports for 14 days. Neither workflow changes Play release behavior.

## Host test parity

On a pull request eligible for Axiom selection, the unit job also runs
the [path selector](../scripts/ci/tandoor_checks.py). When native CI is
required and the build model is unchanged, the job chooses `native` and
skips Gradle setup and compilation. The parallel Tandoor job runs every
locked Android host test and the fake server tests. `ci-green` requires
the independent selector to agree and that full job to succeed.

The native job checks each locked module's JUnit XML against the host test
report, then matches each directly declared JUnit 4 test method to exactly
one executed case. Missing, extra or duplicate cases and mismatched totals
fail the job. Inherited, ignored and parameterized tests are unsupported.
This check covers tests that reached the compiler. A source omitted from
the build could be missing from both inventories. The independent Gradle
comparison below still matters. Axiom capture keeps its own report checks.

Other eligible pull requests keep Axiom selection. A changed build model,
a missing golden store or a failed selector triggers a full Gradle run.
Pushes and manual runs on `main` still capture a new Gradle baseline.

On pull requests that select native CI and run the full Gradle unit suite,
**Host test parity (shadow)** compares the passing cases for the same merge
commit. Changes to the comparison scripts, `ci.yml` or `tandoor-native.yml`
request a full run. The comparison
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

The separate [Tandoor Axiom host inventory workflow](../.github/workflows/tandoor-axiom.yml)
checks whether a native golden file still selects the same test IDs after
the project moves. After the original clean replay, a fresh checkout at
the same commit repeats selection with the original `golden.axb`, first
unchanged and then with the same controlled edit. Both selections must
match their original runs. The workflow removes its private checkouts,
golden file and raw IDs on exit. This checks relocation within one job.
It does not establish reuse across commits or replace required Gradle CI.

For a separate cross-run check, select [Tandoor host golden qualification](../.github/workflows/tandoor-host-record.yml)
in GitHub Actions and run **record** on `main`. Then start a new **replay**
run on `main` while it still points to that commit. Record runs the full
native host suite and saves only `golden.axb` and an aggregate receipt in
the Actions cache. It reads both back and compares their bytes. Replay
requires an exact hit for the same commit, Tandoor revision and Axiom
version. It checks selections before, during and after a controlled edit.
A missing entry fails replay. An existing entry blocks another record.
Same-repository PRs touching the adapters run an uncached check. This
workflow never changes the required Gradle test plan.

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

## Baseline Profile qualification

In GitHub Actions, select **Tandoor Baseline Profile qualification** and
choose **Run workflow** for the branch to check. The [job](../.github/workflows/tandoor-baseline.yml)
builds the fake Frigate JVM server from the committed Tandoor lock and
launches it with the verified `--runtime-classpath`. go2rtc supplies test
camera streams.

Pull requests pass `--fixture-weather` to `assemble` to redirect the weather client
in the disposable source archive. Capture checks that the same client is
still present and requires both place search and forecast requests to reach
the local fixture during the real UI journey. Both PR builds use a synthetic
Firebase client for the production package. Never publish these profiles.

Manual runs use live weather. On protected main they also use the weekly
workflow’s optional Firebase client when configured. A supplied client must
decode and validate for both builds. Other manual runs omit Firebase.
The job removes private inputs and outputs even when qualification fails.

In a separate copy, the [adapter](../scripts/ci/tandoor_baseline.py)
uses Gradle to import and check a fresh `nonMinifiedRelease` model with
synthetic sign-in details. Tandoor builds the profile producer and target
APKs and checks both against a clean offline rebuild.

Before starting the emulator, an [independent Gradle build](../scripts/ci/tandoor_baseline_reference.py)
uses the same commit, weather mode and Firebase input. The comparison checks manifest
flags, the inventory of non-synthetic HomeSafe classes defined in the APKs
and the app’s native libraries. These checks do not establish runtime
equivalence.

The job runs the Tandoor-built generator and target on a fresh headless
API 34 emulator. It verifies that the lock and APKs
stay unchanged and that both `baseline-prof.txt` and `startup-prof.txt`
are byte-identical, as the generator includes the full journey in startup.
Both must include the activity startup and weather UI entry points.

The capture uses `--keep-profile-inputs` to retain the original dated
AndroidX files in a private directory. The [comparison](../scripts/ci/tandoor_baseline_merge.py)
replays those files offline through the pinned AndroidX Gradle plugin’s
merge task and requires both outputs to match Tandoor byte for byte.
The adapter removes the validated inputs before staging the two merged
profiles. A failed comparison leaves no staged profiles. Using one capture
checks the merge algorithm. It cannot establish that separate Gradle and
Tandoor APKs exercise identical code paths on the emulator.

Pull requests and direct qualification runs leave the profiles on the runner.
Only the [weekly workflow](../.github/workflows/baseline-profile.yml) on
protected `main` requests delivery. Its scheduled and manual runs use live
weather and the optional production Firebase client. The capture job can
upload only the two validated profile files. A separate job checks the
artifact digest and current `main` revision before opening or updating the
profile pull request. The capture job never receives the pull request token.
See [Baseline Profile regeneration](testing.md#baseline-profile-regeneration)
for the commit gate, manual override and token setup.

## Release bundle fixture

The [Android comparison](../.github/workflows/tandoor.yml) runs
`release-fixture` on same-repository PRs that touch the comparison
workflows, scripts, Google Services helpers, Android app build script or
version catalog. It also runs manually from protected `main`. It compares
Gradle and Tandoor release AABs and R8 outputs using the public debug key.
The job has no release credentials and uploads no bundles or reports.

The disposable checkouts use a synthetic `androidApp/google-services.json`
with the debug client first. Both Gradle and Tandoor must generate the
release client's resource values. This tests client selection without
contacting Firebase or establishing that push notifications work.

Gradle runs for the strict release import and the independent reference
build. A fresh checkout of the same commit receives only the imported
XDL files and `tandoor.lock`. Older engine pins record the public
`fixture.ks` path literally, so the store stays there. When the importer
writes `storeFile { env "RELEASE_STORE_FILE" }`, CI moves the fixture
after staging and points that variable at its new location for the locked
build. Both paths can reuse the Tandoor dependency store.

CI removes `gradlew` and `gradlew.bat`,
guards those commands and `gradle` on `PATH`, and requires an empty,
isolated `GRADLE_USER_HOME` and no project `.gradle` directory afterward.
These checks cover the candidate build with that model and signing path.
They do not establish offline operation or a Gradle-free import.

After the AAB checks, the fixture uses SHA-256-verified bundletool 1.18.3
to generate split APKs from both bundles with one disposable signing key.
The pinned Tandoor compares split inventories, signatures, launchers and
native libraries for arm64-v8a on API 36 and x86_64 on API 34, both at
480 dpi in English. This local comparison neither installs the APKs nor
tests Play delivery or Play App Signing.

A passing fixture still requires a separate [protected comparison](../.github/workflows/tandoor-release.yml)
to verify the real upload certificate and production configuration.
Neither comparison publishes to Play. The [publish job](release-to-play.md#what-the-job-does)
runs the same signed comparison on every release and uploads Tandoor's bundle once it passes.

## Preview APK delivery

Add the `preview-apk` label to an open PR in this repository. The
[preview workflow](../.github/workflows/preview-apk.yml) builds its merge
commit on labeling, reopening and subsequent pushes. The read-only
[comparison](../.github/workflows/tandoor-preview.yml) imports the preview
model, compares the Gradle and Tandoor release APKs signed with the shared
public debug key, and checks first frames and offline notifications in
headless apksim. Ordinary comparison jobs verify the exported Tandoor APK
and discard it privately.

The comparison uses three disposable copies of the same commit. The first
imports and checks the Android-only preview release model against Gradle.
The second builds the Gradle reference APK. The third receives only the
generated XDL files and lock from the first copy. Tandoor builds the APK
there with `--locked`, a fresh `GRADLE_USER_HOME` and the tracked
`androidApp/debug-signing.ks`. Both wrapper launchers and the wrapper JAR
are removed from this copy. It retains `gradle/wrapper/gradle-wrapper.properties`
because the strict import check hashes that file along with the Gradle
build scripts and version catalog.

For labeled PRs the run retains `HomeSafe-Preview-pr<N>.apk` for 14 days.
A separate publisher without a checkout checks its SHA-256 and confirms
the PR is still open, labeled and at the same head before replacing the
`preview-pr<N>` prerelease. The tag points to that PR head. This workflow
uses no Play signing credentials and does not publish to Play.
