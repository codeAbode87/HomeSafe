# Android debug with Tandoor

Use JDK 21 and the Android SDK. The exact Tandoor revision is in
[`tandoor.version`](../tandoor.version) and the SDK packages are in
[the native workflow](../.github/workflows/tandoor-native.yml). From a clean clone, run

```sh
scripts/tandoor build :androidApp --variant debug --locked --once
scripts/tandoor test --variant debug --locked --again --once
```

`scripts/tandoor` runs the pinned revision. The first call for a revision fetches its source from GitHub
and builds it with `cargo` (73 s with four jobs on a dev Mac), then keeps the 16 MB program in
`~/.cache/homesafe-tandoor/<revision>/` for every checkout. The pin comes from
`tandoor.version`, which a test keeps equal to every workflow's. It finds JDK 21 and the Android SDK by itself; its header says where
it looks. Where these docs or a script expect `tandoor` on `PATH`, put `scripts/tandoor --with` in front:

```sh
scripts/tandoor --with scripts/render-ui-previews.sh build/ui-previews/ci --only StatusBadge
```

Without `--once`, Tandoor leaves a process running that keeps the compilers warm, for three idle hours or
until `scripts/tandoor stop`.

These commands consume the tracked Android model without running Gradle.
The lock also covers `release`, `preview`, `benchmarkRelease` and
`nonMinifiedRelease`. HomeSafe owns this model: edit the XDL by hand as
described in [updating the model](#updating-the-model).

`release` requires `androidApp/google-services.json` and the upload key in
`ANDROID_KEYSTORE_FILE`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS` and
`ANDROID_KEY_PASSWORD`. It never falls back to the debug key. The other build
types use the public debug key and can go without Google Services. The
published release and preview APK build from this model, and the weekly
Baseline Profile is generated from its `nonMinifiedRelease`.
A debug build picks up a local `androidApp/google-services.json` if it has a
client for the debug application ID, which push notifications need.

With Greenlight v0.6.0 and Docker installed, run the remaining checks from
a checkout without Gradle APK outputs. The adapter stages APKs under build/
for the same headless runner CI uses. It refuses to overwrite existing APKs.

```sh
TANDOOR_CMDLINE_TOOLS=24.0 scripts/tandoor --with python3 -B scripts/ci/tandoor_greenlight.py
scripts/tandoor --with python3 -B scripts/ci/tandoor_device_apks.py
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
preview APK comparison. Changes to `tandoor.lock`, the root or Android app
XDL, the version catalog, Android app build script, preview comparison script
or CI selector require both. A selected
required job that fails, is cancelled or gets skipped blocks the merge.
Runs started by hand on a branch other than
`main` follow the same rules against its merge base with `main`, because the
PR autopilot and dependency updates merge on them. See [the path rules](../scripts/ci/tandoor_checks.py).

Changes to Gradle scripts, properties, build logic, the wrapper, the
`gradle/` directory, committed XDL or lock files, or the check's own wiring
also run the [drift check](../scripts/ci/tandoor_model.sh) as the last native
step. It compares all five build types with Gradle in a disposable clone of
the tested commit with a fresh Gradle home and no inherited tokens. Gradle
downloads its wrapper distribution, daemon JDK and dependencies as needed.
A mismatch fails the native job. Other native runs stay Gradle-free. That includes the standalone run on `main`, which starts every
night and after a merge that changes `tandoor.lock`.

The native workflow runs full suites without publishing or using release
secrets. Gradle still supports the local Compose stability tasks (`stabilityCheck` and `stabilityDump`). CI uses the
locked Tandoor debug build for its required Compose stability gate.

## Cold-launch benchmark model

The [cold-launch gate](webrtc-live.md#cold-launch-regression-gate-ci) uses
pinned Tandoor on same-repository PR comparisons and on every push or
manual CI run on `main`. Each revision builds `benchmarkRelease` from its own
tracked model with the lock enforced, Gradle wrappers removed and an empty
Gradle home.
Tandoor also builds the fake Frigate server. Both timed APKs use the
engine in [`tandoor.version`](../tandoor.version).

A base from before the tracked model held `benchmarkRelease` has those files
in its `ci/benchmarkRelease` folder, and the job uses them. A base with neither
fails the gate, as does a lock that needs changing. Release signing and Play
publishing stay in the [release job](release-to-play.md).

On same-repository PRs, [model input changes](../scripts/ci/startup-inputs.py)
including the engine pin and startup scripts trigger the sign-in smoke test.
The drift check above compares the model with Gradle.

## Local Compose stability

From a clean HomeSafe checkout, use JDK 21, the Android SDK and
[`scripts/tandoor`](#android-debug-with-tandoor) as in the [stability workflow](../.github/workflows/tandoor-stability.yml).
The check builds the committed revision in disposable clones and downloads
checksum-pinned analysis tools into the JAR directory.

```sh
scratch="$(mktemp -d)"
scratch="$(cd "$scratch" && pwd -P)"
mkdir "$scratch/jars"
scripts/tandoor --with python3 -B -m scripts.ci.tandoor_stability_native \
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
locked Tandoor lint on `main` every night and gates its reports on
HomeSafe's Greenlight baselines, without Gradle. Start it by hand with
`parity` after a Tandoor or lint upgrade. That mode first runs Gradle's full
debug lint and gates its XML report with Greenlight. Tandoor then checks a
private copy of the same revision against that report.
The comparison checks each module, duplicate findings and the number of
suppressed findings at each severity. It uses the tracked model and
copies the services file only if it has a matching debug client.
After the findings match, Greenlight v0.6.0 checks the same native reports
against HomeSafe’s baselines. The `parity` mode reuses the executable from
its Gradle gate. The PR comparison installs that version without running
an extra check on the checkout. Raw native reports and Greenlight
diagnostics stay private. Greenlight reports new warnings without failing
the gate. New errors fail the gate, and the native adapter also rejects
errors before import. A warning mismatch still fails the parity check.

Both lint workflows can reuse the native CI dependency downloads for the
same runner OS, architecture and committed lock. They restore only
the files directory and copy verified dependencies into an isolated store
after checking them against that lock. A cache miss allows a cold
run. Neither lint workflow saves this cache or reuses compiled outputs.

In these lint workflows, only HomeSafe's main branch receives the optional
services configuration.

The [PR comparison](../.github/workflows/tandoor-lint-parity.yml) exercises
the same adapter without credentials. Its unit tests use synthetic clients.
Run either workflow by hand to investigate a failure. Only scheduled runs
open or update issues. The `parity` artifact retains the original Gradle
reports for 14 days. Neither workflow changes Play release behavior.

## Host tests

CI runs the unit tests with Tandoor alone. A pull request or branch runs
every locked Android host test and the fake server tests when the
[path selector](../scripts/ci/tandoor_checks.py) says its changes can reach
them. `main` runs them unless its pull request already passed on that exact
tree, and Play waits for the result.

The native job checks each locked module's JUnit XML against the host test
report, then matches each directly declared JUnit 4 test method to exactly
one executed case. Missing, extra or duplicate cases and mismatched totals
fail the job. Inherited, ignored and parameterized tests are unsupported.
This check covers tests that reached the compiler. A source omitted from
the build could be missing from both inventories. The strict model comparison
with Gradle, which runs on every build change, is what would show that.

Before Gradle's test jobs were removed, pull requests compared the cases
both ran on the same commit. In the last 99 finished CI runs, all 29
completed unit test comparisons and all 68 completed device test
comparisons matched. A further device comparison stopped before comparing,
because Gradle's side had exported nothing.

The separate [Tandoor Axiom host inventory workflow](../.github/workflows/tandoor-axiom.yml)
checks whether a native golden file still selects the same test IDs after
the project moves. After the original clean replay, a fresh checkout at
the same commit repeats selection with the original `golden.axb`, first
unchanged and then with the same controlled edit. Both selections must
match their original runs. The workflow removes its private checkouts,
golden file and raw IDs on exit. This checks relocation within one job.
It does not establish reuse across commits or replace the required tests.

For a separate cross-run check, select [Tandoor host golden qualification](../.github/workflows/tandoor-host-record.yml)
in GitHub Actions and run **record** on `main`. Then start a new **replay**
run on `main` while it still points to that commit. Record runs the full
native host suite and saves only `golden.axb` and an aggregate receipt in
the Actions cache. It reads both back and compares their bytes. Replay
requires an exact hit for the same commit, Tandoor revision and Axiom
version. It checks selections before, during and after a controlled edit.
A missing entry fails replay. An existing entry blocks another record.
Same-repository PRs touching the adapters run an uncached check. This
workflow never changes the required tests.

## Device tests

The same job builds every device test APK, runs all suites on apksim with
the installed-app E2Es isolated, and validates fresh reports against the
compiled test inventory. `ci-green` requires it to report the exact commit
it ran on. It keeps the JUnit XML, summary and results JSON as
`apksim-results` for seven days, without raw logs. **Journey model audit**
checks the journey model separately.

On same-repository pull requests it also checks supported edits against the
APKs before the suites start:

- [Compose assets](../scripts/ci/tandoor_device_resources.py) under
  `resources/src/commonMain/composeResources/`, including independently
  encoded strings and plurals
- [launcher, notification and shortcut icons](../scripts/ci/tandoor_device_icons.py)
  and [Android strings](../scripts/ci/tandoor_device_strings.py), linked
  again with AAPT2

The [routing check](../scripts/ci/tandoor_device_route.py) decides which of
these apply. Edits it doesn't support still run every suite.

When a PR's changes are all of a supported kind, the edited device tests
are matched method by method too. This covers up to 64 `*Test.kt` files of
at most 256 KiB each in the existing suites. The validator reads their
[declarations](../scripts/ci/tandoor_device_sources.py) from the merge
commit and requires each class and method in the compiled JUnit methods and
in the expected suite's results.

For edits to `AppHandoffJourneyTest`, each test method must run once for
each `InnerApp` entry. For `AppReplacementJourneyTest`, it must run for
each ordered pair of distinct entries. Both routing and final validation
check the enum against the same merge commit. Only a simple declaration
with 2–16 unique uppercase entries is supported. Changes to the checked-out
enum after routing fail the job.

## Nightly device tests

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

The model is `tandoor.xdl` at the root and in each module plus one
`tandoor.lock`. Library versions come from `gradle/libs.versions.toml`, so a
version bump needs only a new lock. After changing Gradle's build, make the
same change in the XDL. Then update the lock:

```sh
for variant in debug release preview benchmarkRelease nonMinifiedRelease; do
  tandoor lock :androidApp --variant $variant
done
```

Commit the change and check it against Gradle. This takes a few minutes.

```sh
scripts/ci/tandoor_model.sh "$(command -v tandoor)" "$(git rev-parse HEAD)" "$(mktemp -d)/model"
```

A difference names the field and both values. Gradle knows the `preview`
build type only with `-PpreviewType=true`, which the script passes. The
[preview comparison](#preview-apk-delivery) checks the finished APK against
Gradle's `release` with `-PpreviewBuild=true`.

The Android comparison workflow runs the same drift check.
A successful debug build does not qualify a release.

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

In a separate copy of the commit, the [adapter](../scripts/ci/tandoor_baseline.py)
builds the profile producer and target APKs from the tracked model's
`nonMinifiedRelease` with synthetic sign-in details. The lock is enforced, the
Gradle wrapper is removed and the job fails if anything creates a Gradle home.
It checks both APKs against a clean offline rebuild and requires the XDL files
and lock to stay unchanged through capture.

Before starting the emulator, an [independent Gradle build](../scripts/ci/tandoor_baseline_reference.py)
uses the same commit, weather mode and Firebase input in its own copy. It first
compares the tracked model with Gradle's. The APK comparison then checks manifest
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
workflows, scripts, Google Services helpers, Android app build script,
version catalog, XDL files or `tandoor.lock`. It also runs manually from
protected `main`. It compares
Gradle and Tandoor release AABs and R8 outputs using the public debug key.
The job has no release credentials and uploads no bundles or reports.

The disposable checkouts use a synthetic `androidApp/google-services.json`
with the debug client first. Both Gradle and Tandoor must generate the
release client's resource values. This tests client selection without
contacting Firebase or establishing that push notifications work.

The candidate is a clone of the commit with its tracked model, built with
`--locked`. Before building, CI requires that model to sign `release` only
with the `ANDROID_KEYSTORE_*` and `ANDROID_KEY_*` variables, to need Google
Services and to take its version from the job. Gradle builds the independent
reference in a separate clone without the model.

CI removes `gradlew` and `gradlew.bat` from the candidate, guards those
commands and `gradle` on `PATH`, and requires an empty, isolated
`GRADLE_USER_HOME`, no project `.gradle` directory and an unchanged model
afterward. The publish job builds with the same code. These checks do not
establish offline operation.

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
[comparison](../.github/workflows/tandoor-preview.yml) builds the tracked
model's `preview` type with Tandoor, compares it with a Gradle reference APK,
and checks first frames and offline notifications of both in headless apksim.
Both are signed with the shared public debug key. Ordinary comparison jobs verify the exported Tandoor APK
and discard it privately.

Each side builds in its own clone of the same commit with its own home
folder. Tandoor goes first, with `--locked`, an empty `GRADLE_USER_HOME`, no
Gradle wrapper and the tracked `androidApp/debug-signing.ks`. The job fails if
the build calls Gradle or changes the model or lock. CI passes the version as
the `versionCode` and `appVersionBase` properties, so PR 519 becomes
`1.0.519-preview`. To build one yourself:

```sh
ORG_GRADLE_PROJECT_appVersionBase=1.0.519 tandoor build :androidApp --variant preview --locked --once
```

The Gradle reference is `:androidApp:assembleRelease -PpreviewBuild=true`. It
only checks the Tandoor APK and is never published.

For labeled PRs the run retains `HomeSafe-Preview-pr<N>.apk` for 14 days.
A separate publisher without a checkout checks its SHA-256 and confirms
the PR is still open, labeled and at the same head before replacing the
`preview-pr<N>` prerelease. The tag points to that PR head. This workflow
uses no Play signing credentials and does not publish to Play.
