# Testing

HomeSafe's tests come in layers. Each layer runs where it's cheapest and is only as broad as it needs to be. They follow
[Test your Compose layout](https://developer.android.com/develop/ui/compose/testing): semantics finders, assertions and
actions, with `testTag` only where text or content descriptions can't pick a node out.

| Layer | Where | What it drives | Runs on |
|---|---|---|---|
| Unit | each module's `src/commonTest` (`core-model`, `core-data`, `shared`, `features/*`) | View models, repositories, parsers, pure UI logic | Android host, iOS simulator, apksim, JVM (desktop) |
| Screen UI | `shared/src/uiTest`, `features/home/src/uiTest` and `app/src/uiTest` for the drawer's apps | One stateless composable from fixtures (`HomeFeed`, `MomentsFeed`, `AlertsSection`, …) | iOS simulator, apksim; `app/src/uiTest` on the JVM too |
| Integration journeys | `app/src/integrationTest` | The whole app — `App()` on a real `AppGraph` — signed in over HTTP to a fake Frigate | apksim, JVM (desktop) |
| End to end | `androidApp/src/androidTest` | The installed app's real `MainActivity`: intents, system back, relaunch | apksim |
| Android CLI journeys | `androidApp/src/journeysTest` | Natural-language journeys an agent runs on a device through the Android CLI | apksim (opt-in, and nightly) |

[apksim](https://github.com/aglose/apksim) runs the Android APKs, Android's own framework and all, as one process on
the JVM. CI runs none of these layers on an Android emulator except two [clip journeys](#clips-end-to-end); see [what apksim can't tell you](#what-apksim-cant-tell-you).

On the JVM (`./gradlew desktopTest`, CI's **Desktop app** workflow) the journeys walk a phone's layout
(`JourneyWindow.PHONE`) unless they ask for a laptop's (`JourneyWindow.DESKTOP`), and leave a picture of every step
under `app/build/journeys/`; see [desktop.md](desktop.md).

Alongside these, previews and screenshots show what a change looks like rather than asserting on it:
the Layoutlib screenshot tests in `:androidApp` and the before/after gallery in each pull request. See [ui-previews.md](ui-previews.md).

## The fake Frigate (`:fake-frigate`)

The integration journeys, the end-to-end tests and the Android CLI journeys all sign in to
`FakeFrigateServer`. It's a Ktor server that implements the part of Frigate's API the app uses:

- Session cookies, config and `config/set`. Writes go back into its state, so a toggle survives a reload.
- Events, recordings, stats and profile.
- The face library and the custom classifiers.

- Recorded video, for real (`FakeVideo`): a camera's recordings and a detection's clip as HLS (`/vod/…/index.m3u8`)
  and as a downloadable MP4 (`…/clip.mp4`), of the length asked for, wherever the state holds recordings. It is one
  two-second H.264 test card repeated, so a player decodes it and a saved clip is as long as the one cut.

It deliberately has no live video (go2rtc), so the app runs its "unavailable" path for that. The push relay is absent too
unless asked for: `--relay` (with `--relay-port`, default 8787, on the same host) or `FakeFrigateServer.start(relayPort = …)`
starts a `FakeRelayServer` beside it, answering the Frigate session cookie, with `FakeRelayState.household()`'s invented
data: `/packages`, `/charging` (summary, pages, a charge's detail) and `/timeline` (an admin or a named account; 403 otherwise),
read and a few writes echoed. Other relay routes answer 404 and land in `relay.unhandled`; the sheet, budget, bank, fitness and
doors routes aren't modelled, so Finance says the relay is outdated.
Every snapshot and thumbnail it serves is the same 1×1 image.

Each test sets up its scene through `FakeFrigateState`:

- `FakeFrigateState.household()` is three cameras and a few hours of activity. `quiet()` has cameras but no history.
- Mutate the state to change what the server holds, e.g. `state.edit { failures["/api/stats"] = 500 }` or add
  events while the app runs.
- `server.requests` and `server.awaitRequest { … }` assert on what the app sent.
- `server.unhandled` lists anything the app asked for that the fake doesn't model.

Accounts are `admin` / `correct-horse` and the read-only `viewer` / `just-looking`.

Run it on its own, e.g. to try the app by hand on apksim:

    ./gradlew :fake-frigate:run --args="--port 8971 --host 127.0.0.1 --advertise localhost"

Then sign in to `http://localhost:8971`. Add `--quiet` for the empty scenario. A connected device reaches it there too
after `adb reverse tcp:8971 tcp:8971`.

## Writing a journey

```kotlin
@Test
fun turningDetectionOffIsSavedOnTheServer() = runAppJourney {
    signIn.signInAs()
    shell.openTab(TopLevelRoute.Settings)
    tap(hasText("Back Yard") and hasClickAction())
    server.awaitRequest { it.method == "PUT" && it.path == "/api/config/set" }
}
```

- The Compose clock is frozen for the whole journey (`autoAdvance = false`). The app has frame loops that never go
  idle, such as loading shimmers and pulsing dots, so an auto-advancing clock would hang every idle wait.
- Wait for anything that follows an action with `awaitText`, `awaitNode`, `awaitGone` or `awaitUntil`, and tap with
  `tap(...)`. These helpers advance the clock a frame at a time while real network responses land. Don't assert
  straight after an action.
- Bring an off-screen node into view with `scrollIntoView(...)`, or `revealInList(...)` for an item of a lazy list.
  Don't use `performScrollTo()` or `performScrollToNode()`. Semantic scrolls are animated, a frozen clock never
  plays the animation, and `performScrollTo()` keeps trying until the node is in view, so it never returns.
- A wait that times out fails with the semantics tree and the fake server's request log. On CI that failure message
  is usually all you need.
- `runAppJourney` takes the app off screen and plays out a few frames before it returns. On Android the test
  environment runs any frame still pending at teardown on the test thread, where its layout pass races the main
  thread's drawing and crashes the process.
- Per-area steps live in robots (`SignInRobot`, `ShellRobot`, and the Home, Moments and Settings ones).
- `turnPhone(onItsSide = true)` lays the running app out for a phone on its side (the nav down the side, a
  camera full screen) and `turnPhone(onItsSide = false)` upright again, without changing the test window's size:
  it provides `LocalCompactLandscape`, which the layouts read in place of the window's own shape. A screen-level
  test does the same with `CompositionLocalProvider(LocalCompactLandscape provides true)`. A real device rotating
  under the real Activity — which must not recreate it — is `AppE2eTest`'s.

## Clips, end to end

`ClipJourneyTest` exercises real H.264 video from the fake Frigate. On pull requests apksim plays the
editor preview, checks a ten-second selection looping and plays a detection to the end in Moments.
It also checks that the app requests the selected interval and the detection’s MP4 from the server.

apksim 0.104.0 also publishes both clips to Downloads and decodes the saved files.
The [clip workflow](../.github/workflows/clip-tests.yml) repeats these checks on an API 34
emulator for relevant pull requests and fails if either test is missing or skipped.

Fakes that the tests of more than one module use (a fake web, a fake server connection, a clock moved by
hand) live in `:testing`, which only test source sets depend on.

## Running the suites

| Suite | Command |
|---|---|
| Fake Frigate's own tests | `./gradlew :fake-frigate:test` |
| Unit tests, every module, on the Android host | `./gradlew testAndroidHostTest` |
| Every module on a device (unit, screen UI, integration) | `./gradlew connectedAndroidDeviceTest` |
| Only the integration journeys, on a device | `./gradlew :app:connectedAndroidDeviceTest -Pandroid.testInstrumentationRunnerArguments.package=com.meticulouscreations.homesafe.integration` |
| End-to-end on the real `MainActivity` | `./gradlew :androidApp:connectedDebugAndroidTest` |
| iOS simulator (unit and screen UI), every module | `./gradlew :app:iosSimulatorArm64AllTest` |
| Android CLI journeys | `scripts/run-android-cli-journeys.sh` (see below) |
| detekt, ktlint, compose-rules and lint's checks | `greenlight model` once, then `greenlight check` (`greenlight fix` formats) |
| Real Android lint (nightly on CI) | `./gradlew :androidApp:lintDebug` |

The full iOS run compiles each module’s tests with the same access to internal declarations as a
standalone run. The native linker includes those test libraries in one executable alongside the
app’s own tests. Gradle runs that executable in three groups that can run in parallel. Fitness UI
tests run separately from the other tests in the `uitest` package, and a third group runs everything
outside that package. Use `./gradlew :home:iosSimulatorArm64Test` for one module or
`./gradlew iosSimulatorArm64Test` to diagnose a failure in separate processes. When adding a tested
library, apply [the test library script](../gradle/ios-test-klib.gradle.kts) and include the module in
`testedLibraries` in [the app build](../app/build.gradle.kts). Also include its host test tasks in
`AXIOM_COMPILE` and `AXIOM_EXPORT`, and any device APK in [the apksim runner](../scripts/ci/apksim-device-tests.py).

On a pull request CI runs the unit tests through [axiom](https://github.com/aglose/axiom), which
runs only the tests whose code the change reaches. It works that out from a record of what every
test ran, which each push to `main` writes while it runs the whole suite. A failed compile, no
record yet, or a change to the build's own files (Gradle scripts, `gradle/`) runs every test.
[greenlight](https://github.com/aglose/greenlight) replaced the Gradle detekt and ktlint tasks,
and Gradle's lint on pull requests: `greenlight.toml` is its configuration,
`config/greenlight/baseline.txt` holds the old findings (lint's are still in
`androidApp/lint-baseline.xml`), and `.editorconfig` is still ktlint's style. Without a model
(`greenlight model`, `.greenlight/model`), `greenlight check` doesn't know the libraries' types and
misses most of what lint's typed checks (opt-in APIs, permissions) find; CI always has one. Real lint runs every night on `main`
([`android-lint-nightly.yml`](../.github/workflows/android-lint-nightly.yml)) and files an issue
when it finds something greenlight let through. Install it with
`curl -fsSL https://github.com/aglose/greenlight/releases/latest/download/install.sh | sh`.

The end-to-end tests use the AndroidX Test Orchestrator with `clearPackageData`. Each test gets its own
instrumentation and a wiped app, because sign-in history lives in Room and there's one app graph per process.

The two device suites can't share a connected device at the same time, because each covers the other's Activities. The build
orders the end-to-end suite after the shared module's when you run both.

On pull requests and main, CI runs them on [apksim](https://github.com/aglose/apksim)
([`.github/workflows/apksim.yml`](../.github/workflows/apksim.yml), CI's `android-ui` job): Android's framework on the
JVM, API 36, in apksim's published Linux image (`ghcr.io/aglose/apksim`, pinned to a release in the workflow). The same APKs, built with `assembleAndroidDeviceTest :androidApp:assembleDebug
:androidApp:assembleDebugAndroidTest`, go to [`scripts/ci/apksim-device-tests.py`](../scripts/ci/apksim-device-tests.py),
which runs each module's suite, the journeys package split over two processes (`--shards 2`), the rest of `:app`
(`notPackage`), and the end-to-end tests in one process, three suites at a time, longest first (a container each; a
4-CPU runner is full with three). A test that fails is run once more on its own; if it passes then, the job passes and
names it as flaky in a warning and the job summary. A new test needs listing nowhere.

#### Which device tests run

Every pull request running this job exercises the entire installed-app E2E suite, even with an empty selection.
The other device tests and journeys are chosen by
[axiom](https://github.com/aglose/axiom) as the unit tests are. On every push to main it runs all of them with axiom's
agent loaded into apksim (`apksim-device-tests.py --record`), which writes down each method, class, string, drawable and
resource file every test used; nothing goes to Play before it passes. A pull request builds its APKs, compares the compiled code and resources with that record
(about a second), and hands the script the tests whose code or resources differ (`--selected`). New and renamed tests,
tests that failed on main, and tests that left no witness always run.

Everything runs when there is no record yet, when the selection fails, and when a file changed that the record can't speak
for: Gradle scripts and `gradle/` (library and plugin versions), `apksim.yml` (apksim's version) and the script. The job
summary says how many tests were left out; `selected.txt` is in the `apksim-results` artifact.

The tests of a suite share a process, so a test can use a value an earlier one left in memory, in a cache for example,
without running the code that made it. axiom follows that through static fields, lazies, class initializers and resource
files, not through every collection. Three things stand behind it: main runs everything and fails if the record before it
would have left out a test that fails there, the nightly run is always complete, and "Device tests on apksim" can be run by
hand on a branch.

That job on main also saves the Gradle cache the pull requests restore, which setup-gradle keys by job and workflow.

Every night all of them run on main as it is, twice
([`.github/workflows/device-tests-nightly.yml`](../.github/workflows/device-tests-nightly.yml)): once as main runs them,
and once with each suite in a single process, in order (`apksim-device-tests.py --one-process`; `:app`'s UI tests and
journeys follow each other in one, as they do on a device). Shards, selections and a rerun in a fresh process all hide a
test that leaves something behind: a scope nobody cancels, a callback nobody unregisters, a value in a static. In the
one-process run such a test fails the ones after it, and a test that fails there and then passes in a process of its
own fails the run ("look for what an earlier test left behind") where the other modes call it flaky. Anything that fails, or
is flaky, turns the run red and goes in an issue titled "Nightly device tests failed on apksim" (a comment while it
stays open). Run it by hand from the Actions tab, or "Device tests on apksim" with `one-process` for that half alone; on
the Mac, `APKSIM_INSTRUMENT="python3 $APKSIM_SCRIPTS/instrument.py" scripts/ci/apksim-device-tests.py - build/apksim-results --one-process`.

### What apksim can't tell you

apksim is Android's framework on a desktop JVM. These only an Android device can show, and nothing in CI looks at them:

- **ART.** The app's bytecode is translated and runs on HotSpot. Ahead-of-time compilation, dex2oat, a Baseline
  Profile's effect on a launch, ART's garbage collector and its verifier don't exist there. A bug that only ART has (a
  class R8 rewrote that its verifier rejects, say) passes every test here.
- **How fast a phone is.** The startup gate compares two builds on one machine, which finds a change that gives the
  launch more to do; it doesn't say how long a Pixel takes. Frame times, jank and shader compiles aren't measured, and
  neither are memory or battery: there's no GPU and no big and little cores. Use the Macrobenchmarks in
  `:baselineprofile` on a phone.
- **Hardware video.** Clips are decoded by a software decoder, not a phone's codec. In the Linux image CI uses,
  libwebrtc has no H.264 decoder, so live video there is the app's HLS fallback and **no CI job shows a picture over
  WebRTC**, the path a phone normally takes. The Mac and a phone are where to check that.
- **Other Android versions.** It is API 36 alone. Behaviour that differs from API 33 (the oldest the app installs on)
  to 35, or on 37, isn't exercised: predictive Back's opt-in, permission dialogs, notification and foreground-service
  rules.
- **The system around the app.** Other processes, the launcher, the real permission, notification and biometric UI,
  Play services, Doze and background limits, Bluetooth, GPS and Health Connect are simulated or absent.

The Activity `runComposeUiTest` hosts every UI test and journey in is declared in
`shared/src/androidDeviceTest/AndroidManifest.xml` with the same `configChanges` as `MainActivity`, so a change to the
window or the keyboard lays the content out again rather than recreating the Activity. A recreation throws the test's content away ("No compose hierarchies found"), and a
device makes one happen by itself: a second or two after the test APK is installed the system reloads its keyboard
layouts, and the keyboard configuration changes under whichever test is running, which is the first of the run.

## Build performance settings

The cold-launch job skips the benchmark build and the launches for pull requests limited to documentation,
relay code, test sources and recognized iOS or desktop sources. The [input filter](../scripts/ci/startup-inputs.py)
keeps the full measurement for build scripts, shared production code, mixed or unknown changes, and
unreadable diffs. Device tests still run on apksim. Same-repository PR comparisons and every
push or manual CI run on `main` build both benchmark APKs with pinned Tandoor using
[each revision’s tracked model](tandoor-android.md#cold-launch-benchmark-model).
A separate strict Gradle import supplies a base model that predates the overlay or
checks an older pinned overlay for exact parity under the current engine. The head
must match the current pin. These runs bypass the Actions APK cache and fail if the
base is unavailable.
Fork PRs and manual CI runs outside `main` use Gradle and can reuse matching cached APKs. The
[startup gate](webrtc-live.md#cold-launch-regression-gate-ci) launches both builds on apksim outside
the test runner, so it times real work and not the tests' simulated clock.

The following repository settings are optional. With none set, the Android jobs use
`ubuntu-24.04` and the existing Gradle and GitHub Actions caches.

- Set `ANDROID_BUILD_RUNNER` to a provisioned Linux runner label for build, lint, unit tests,
  apksim and startup. Use an ephemeral x86-64 runner with Docker, the Android SDK and the
  Ubuntu runner tools. It must be safe to run public pull requests on it. Verify the label with a
  workflow run before relying on it. An unavailable label queues jobs until the setting is removed.
- Set `HOMESAFE_CACHE_URL` to an HTTPS Gradle HTTP build cache URL. Configure the cache server
  to allow GET for the `reader` account and GET and PUT for `writer`. Store their passwords in
  Actions secrets `HOMESAFE_CACHE_READER` and `HOMESAFE_CACHE_WRITER`. Only trusted builds of
  `main` receive the writer password. The device job and the base APK build only read. Missing
  credentials disable the remote cache. Keep the endpoint private to authorized readers because
  cache entries can include generated resources and compiled configuration.
- For local reads, export `HOMESAFE_CACHE_URL` and supply the reader password through
  `HOMESAFE_CACHE_PASSWORD` in your shell. Leave `HOMESAFE_CACHE_PUSH` unset. Check for remote
  hits with `./gradlew :core-data:compileAndroidMain --info` in a fresh checkout with an empty
  local build cache. Clear the URL to disable remote caching.

## Journey checks in CI

The [journey model](../journeys/README.md) has a strict inventory audit, nightly walks and a sign-in
and navigation check on the optimized benchmark APK before Play publication on main.
Desktop journeys capture sign-in and Settings at 360, 740, 839, 840, 900 and 1440 pixels.
Missing or incorrectly sized captures fail CI. With a cached main baseline, pixel changes produce
review notices and before/after/difference strips in the desktop-journeys artifact.

## When CI goes red on main

A commit on `main` passed `ci-green` on its pull request, so a red run there is usually the runner and not the code, and
it means nothing was published. [`.github/workflows/ci-retry.yml`](../.github/workflows/ci-retry.yml) reruns the failed
jobs of such a run once, if its commit is still the newest on `main`. A second failure stays red. Pull request runs are
never rerun for you. The first attempt's logs stay on the run (the attempt menu at the top of its page), so a flake that
was rerun can still be read and fixed.

The iOS job runs on the Mac, and its disk is shared with everything else done there. The job checks the free space
first: under 15 GB it clears the runner's Xcode derived data and simulator caches, and under 8 GB it stops with an error
that says the disk is full, which is what `ld: write() failed, errno=28` from a link step meant.

When the Mac is asleep or its runner has stopped, the iOS job goes to a GitHub-hosted macOS runner instead of waiting
there for good (the `ios-runner` job in `ci.yml` asks first). That check reads the repository's runner list, which takes
a repository secret `RUNNER_STATUS_TOKEN`: a fine-grained token for this repository with **Administration: Read-only**
and nothing else. Without it the job goes to the Mac as before, with a warning on the run. The repository variable
`IOS_RUNNER` (`hosted` or `self-hosted`) overrides the check either way.

A Mac that is online can still fail to finish: asleep before it gets to the job, or halfway through it (the job then
ends with a step still "in progress" and no log). `ios-watch` follows the job from a hosted runner
([`scripts/ci/watch-ios-job.sh`](../scripts/ci/watch-ios-job.sh)): when it hasn't started within 15 minutes and the Mac
is offline (or `RUNNER_STATUS_TOKEN` isn't set), when it hasn't started within four hours even with the Mac online, or
when its runner went away or the Mac has no iOS simulator installed, `ios-hosted` runs the same steps (the `ios-tests-and-build` action in `.github/actions/`) on a
GitHub-hosted Mac, and ci-green takes that run's result. A job that fails by itself (a test, the build) fails ci-green
as before, and "Re-run failed jobs" runs it and its watcher again. A job queued on an online Mac is waited for, because
the Mac takes one iOS job at a time and several pull requests pushed together line up behind each other there.

## Android CLI journeys

`androidApp/src/journeysTest/*.journey.xml` are journeys in the format documented for
[Android CLI Journeys](https://developer.android.com/tools/agents/android-cli/journeys):

- A `<journey>` holds a `<description>` and a list of `<action>`s.
- An action that starts with "Verify" is checked against the screen rather than performed.
- The files also open in Android Studio's Journeys (Studio Labs).

The Android CLI has no journey runner of its own. An agent reads each journey and drives the device with
`android layout`, `android screen` and `adb shell input`, as the android-cli skill describes.
`scripts/run-android-cli-journeys.sh` does that with Claude Code in headless mode. Each journey starts from a
freshly installed app, and the script fails unless every action of every journey gets a ✅.

They run on [apksim](https://github.com/aglose/apksim) (see the `apksim` skill), an instance of its own per journey,
started with no app data (`--fresh`, since apksim has no `pm clear`) and a drawn keyboard (`--soft-keyboard`: without
one, the Back that hides the keyboard quits the app). To run them on the Mac:

1. Install the [Android CLI](https://developer.android.com/tools/agents/android-cli). The script installs the skill it needs.
2. Install Claude Code and sign in (`claude`).
3. Build the debug APK (`./gradlew :androidApp:assembleDebug`).
4. Start the fake Frigate: `./gradlew :fake-frigate:run --args="--port 8971 --host 127.0.0.1 --advertise localhost"`.
5. Run `APKSIM=apksim scripts/run-android-cli-journeys.sh` to run them all, or pass journey files to run a subset.

The journeys type `http://localhost:8971` for the fake Frigate. Without `APKSIM` the script runs them on the one device
adb has, with the debug APK installed: it forwards that port to the device (`adb reverse`) and clears the app before
each journey. Results go to `build/journeys/`, with `summary.tsv` (one line per journey: name,
result, actions passed and in all, seconds the agent took).

On CI, the **Android CLI journeys** workflow runs them in apksim's Linux image (the release `apksim.yml` pins), a
container per journey on the runner's network, on demand and on a pull request that changes them or how they run. The
**Nightly Android CLI journeys** workflow runs them on main as it is; a failure turns it red and goes in an issue, as the
nightly device tests do. Both need the
`CLAUDE_CODE_OAUTH_TOKEN` secret (Claude Code on a Claude subscription, from `claude setup-token`) and neither is part of
`ci-green`: an agent judging screenshots costs tokens and isn't deterministic. The deterministic layers above are what
gate a merge.

The sign-in fields, the Connect button and the bottom nav carry test tags, and `MainActivity` exposes test tags as
resource ids (`testTagsAsResourceId`). So `android layout`, UiAutomator and the Macrobenchmark journeys all see
handles like `sign_in_server_url` and `bottom_nav_moments`.

## Baseline Profile regeneration

The [Baseline Profile workflow](../.github/workflows/baseline-profile.yml) refreshes
`androidApp/src/release/generated/baselineProfiles/` every Monday at 07:00 UTC.
To run it on demand, select **Baseline Profile** in Actions and choose protected
`main`. Running **Tandoor Baseline Profile qualification** directly only checks
the build and journey. It cannot update the committed profiles.

1. **Check for changes.** The weekly workflow counts commits since the profile
   directory last changed. Select `force` on a manual run to regenerate when
   that count is zero. This option leaves every verification step in place.
2. **Generate and compare.** The weekly workflow calls the same
   [qualification job](tandoor-android.md#baseline-profile-qualification) used
   on pull requests. Weekly runs use live weather and the optional
   `GOOGLE_SERVICES_JSON` secret. If supplied, the configuration must include
   the production Firebase client. The sign-in account belongs to the fake
   Frigate server on the runner, reachable at `http://10.0.2.2:8971`.
   - On a fresh API 34 emulator, Tandoor runs `BaselineProfileGenerator`
     against the `nonMinifiedRelease` app after comparing both APKs with
     independent Gradle builds. Gradle also checks the AndroidX merge
     using the same capture.
   - go2rtc serves ffmpeg test streams for `front_door`, `driveway`,
     `driveway_sub` and `back_yard` so the app can make a WebRTC connection.
     If the fake cameras change, update the `streams` array in
     `tandoor-baseline.yml`. Each stream must produce video before capture.
3. **Review the update.** Only the weekly caller can transfer
   `baseline-prof.txt` and `startup-prof.txt` to a separate publishing job.
   That job verifies the pair against the expected SHA-256 digest and
   checks that `main` still points to the captured commit. If the branch
   advanced, rerun the workflow on current `main`. Changes go to a pull
   request from `automation/baseline-profile`. Review and merge it as usual.
   The artifact excludes logs, raw AndroidX inputs and app configuration.

The publishing job uses `BASELINE_PROFILE_TOKEN` so the pull request triggers
`ci-green`. The repository owner sets this up once.

1. Create a repository secret `BASELINE_PROFILE_TOKEN` (Settings → Secrets and variables → Actions). It can be a
   fine-grained personal access token or a GitHub App token, scoped to this repository, with **Contents: read and
   write** and **Pull requests: read and write**.
2. In Settings → Actions → General → Workflow permissions, enable **Allow GitHub Actions to create and approve pull
   requests**.

If the token is missing, generation and upload can still succeed. The publishing
job stops before opening a pull request.

To regenerate by hand instead, run `./gradlew :androidApp:generateBaselineProfile` with a device connected, and with
`local.credentials.properties` pointing at a Frigate server the device can reach, such as the fake one above.

The journey also opens the weather app and scrolls both of its tabs, so the device needs the internet too: a fresh
install has nowhere to forecast for, and the journey searches Open-Meteo for a place and waits for its forecast.

On a phone that has the real app installed, add `-PbenchmarkAppIdSuffix=.benchmark` to this and to the Macrobenchmark
runs (`:baselineprofile:connectedBenchmarkReleaseAndroidTest`). The benchmark builds are signed with the debug key and
can't replace an app from Play; with the suffix they install beside it as `com.meticulouscreations.homesafe.benchmark`.
`WeatherScrollBenchmarks` takes `-Pandroid.testInstrumentationRunnerArguments.weatherPlace=<city>`: what the sky draws
is that place's weather at that minute, and a wet or a night sky costs more than a clear one, so numbers are only
comparable for the same place within the hour. See `docs/perf-audit-2026-10-08-weather.md`.
