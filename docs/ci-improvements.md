# CI improvements to make

Ideas found while Android moved from Gradle to Tandoor, with the times that suggest them. Times come from single runs
of #519 (before) and #520 (after) on 2026-12-29 and vary by a few minutes. Measure again before and after each change,
and change one thing at a time. Move an entry to *Done* with its measured result.

See the [Android timing comparison](android-build-times.md) for Gradle baselines and sample sizes. The download experiment there supersedes item 1 below. Both native Android and standalone lint already restore downloads. Extending that cache needs a measured gain including transfer time.

## To do, largest expected gain first

| # | Improvement | Evidence | Watch out for |
|---|---|---|---|
| 1 | Restore Tandoor's downloaded libraries in every Tandoor job | Only `tandoor-native.yml` does (`homesafe-tandoor-files`). The other jobs start with an empty store and download and convert the same libraries | Not in the Play build, which always starts with a fresh store and compiled output caching off |
| 2 | Save fewer caches on pull requests | The emulator image, up to 2.4 GB for each, is no longer kept. Eight sets of UI preview pictures (1.4 GB) are the next largest | Item 1 needs the room |
| 4 | Run the Baseline Profile job less often on pull requests | The longest job: 35 min, 23.6 of them on an emulator | It proves the profile still works. Keep it for changes to startup code, and nightly |
| 5 | Skip repeat checks on `main` when the pull request passed on the same tree | iOS already does this (`already-tested`). The #519 merge repeated a 26.6 min launch check and a 10.3 min stability gate on an identical tree, before a release | Play publishing relies on these, so the skipped run must be proven to be the same tree |
| 7 | Share one full host test run | `tandoor-native`, the Axiom inventory (8.4 min) and the host golden job (5.0 min) each run the whole suite | The Axiom job needs independent runs by design |
| 8 | Speed up the desktop tests | 15.8 min, still Gradle | See whether Tandoor can run `desktopTest` |
| 9 | Group Dependabot updates and open them at a quiet hour | A change to `dependabot.yml` opened five pull requests at once. #520's jobs then waited up to 18 min for a runner | |
| 10 | Let a newer commit replace a run that hasn't started publishing | Merges in quick succession each queue the full set | Never cancel an upload in progress |
| 11 | Run only the affected device suites on pull requests | All of them run every time: 325 to 383 s | Unit tests aren't worth selecting: all 3,728 take 47 to 61 s in CI, and each merge would need a recording of about 4 min. A working version is on the branch `ci/pr-test-selection` |

## What pull requests leave to `main`

Measured on 155 runs of 55 pull requests that changed the app, November and December 2026.

| Check | Result on pull requests | Where it runs now |
|---|---|---|
| Cold launch vs base | 13 failures on 4 pull requests, none for a slower start: the test setup, the harness or a new build system broke | `main`, before every Play release. Pull requests that change startup, the build or the harness |
| Mac app (.dmg) | 146 runs, 0 failures | `main`. Pull requests that change the packaging |
| Native Compose stability comparison | Repeats the required stability gate | Pull requests that change the build or its scripts |
| UI previews | Not required. 14 failures, nearly all the same few previews timing out | Pushes that can change a preview |
| Desktop journeys | Found real failures on 2 pull requests | Every pull request that can break the desktop |

## Done

| Change | Before | After |
|---|---|---|
| Stop building Gradle copies, and reuse the compiled Tandoor (#520), for the 23 jobs both runs finished | 232 runner min | 162 runner min |
| Compile the engine once per commit instead of in 14 jobs (#520) | about 3 min in each job | a few seconds after the first |
| Five comparison jobs removed (#520): lint, debug services, benchmark, release fixture, tracked model | 104 runner min | 0 |
| Delete the caches of closed pull requests (#529) | 10 GB, full | 3.8 GB deleted by the first run |
| Use the APK `main` built as the cold launch check's base (#529) | both APKs built, 890 s on #526 | missed on #534 and #535: a newer merge had cancelled `main`'s run for their base, so nothing was saved |
| Find that APK by what it is built from instead of by commit, and build once when base and head are the same app | two builds, 1,024 s on #534 | one build, 693 s on #538. #534, #535 and 23 of `main`'s last 30 commits change no app input |
| Four threads and a 6 GB heap for that build instead of two and 3 GB (#539) | 693 s on #538. In builds on one runner, 322 and 369 s | 319 s on #539, on another runner. On one runner, 265 and 305 s with the same APK |
| Install Tandoor's published binary, checked by SHA-256 and build provenance, instead of compiling it (#539) | 126 to 183 s in each job that starts before one is cached | under 10 s |
| Leave checks that find nothing on pull requests to `main` (#530) | about 114 runner min for an app change, from median job times | about 75, estimated the same way |
| Lint modules side by side in Tandoor (#528), the lint step in `tandoor-native` | 472 s on #526, 593 s on `main` after #530 | 175 s on #528 |
| All jobs of a pull request that changes the workflows, so nearly every check runs: #526 before, #528 after #529, #530 and faster lint | 220 runner min | 182 runner min, without the UI previews (12 min on #526), which had run on the commit before |

# Second round

Compiled outputs from `main`: see [ci-compiled-outputs.md](ci-compiled-outputs.md).

## Cold launch base

Looking up `main`'s APK missed 24 of 24 times, for [these reasons](ci-compiled-outputs.md#the-base-of-cold-launches), so
runs built one or two optimized APKs of 306 to 495 s each. `tandoor-outputs.yml` now saves it after every change to the
app. A pull request then builds the head alone, or nothing if the app is the same.

**Estimated** for a run like #540's last (832 s): about 310 s less, because its base and head now count as the same app.
Its new engine still needs one build. Without a new engine it would need none, about 620 s less. When a new engine comes
with a changed app, the second build should take between a few seconds and 264 s instead of about 310 s, going by the
[measured restores](ci-compiled-outputs.md#measuring).

Building both sides in separate jobs was not worth it. It could save up to about 270 s in that last case, 3 of the 24,
but both APKs must be timed on one runner. That takes a third job, and about a minute of setup more on every run.

## Required Android checks

### Two native jobs instead of one

`tandoor-native.yml` ran everything in one job, which set the length of required CI. Seconds per part, from the steps and
logs of three pull request runs on 2026-12-30 that compared the model too:

| Part | [52701087713](https://github.com/codeAbode87/HomeSafe/actions/runs/52701087713) | [52705875164](https://github.com/codeAbode87/HomeSafe/actions/runs/52705875164) | [52686023265](https://github.com/codeAbode87/HomeSafe/actions/runs/52686023265) |
|---|---:|---:|---:|
| Setup and adapter tests | 57 | 51 | 43 |
| Debug build | 146 | 166 | 174 |
| Host tests | 34 | 38 | 43 |
| Lint, two threads | 140 | 170 | 185 |
| Device test APKs, two threads | 75 | 86 | 79 |
| Device suites | 178 | 208 | 193 |
| Model comparison | 106 | 156 | 115 |
| Whole job | 759 | 896 | 857 |

The split follows what each part has to compile. The device suites need the packaged app. The host tests and lint need
only compiled classes, and the model comparison needs no build. **Estimated** from the numbers above, with 105 s (the
difference between cold and warm lint in a hosted benchmark) up to a full debug build for the second job's compile:

| Seconds | 52701087713 | 52705875164 | 52686023265 |
|---|---:|---:|---:|
| Device job | 465 | 515 | 495 |
| Host tests, lint and model | 445 to 485 | 525 to 585 | 495 to 565 |
| Longest, with the model comparison | 465 to 485, was 759 | 525 to 585, was 896 | 495 to 565, was 857 |
| Longest, without it | 465, was 653 | 515, was 740 | 495, was 742 |
| Added runner time | 150 to 190 | 145 to 205 | 130 to 205 |

Not counted, because nothing has measured them: four threads and 6 GB instead of two and 3 GB for lint and the device
APKs, and pulling apksim's image during the build.

Building the app and its device tests in one command was slower: 350 and 360 s on two runners, because `device-test`
takes its modules one after another. The app is built first, which compiles them side by side.

Splits that cost more than they save:

- **Device suites over two jobs.** Each needed its own app build, over 200 s, to shorten a step of about 190 s. This
  changed once pull requests started from `main`'s outputs: see [the next section](#device-suites-on-two-runners).
- **Host tests with the device suites, lint and the model apart.** About the same runner time, but 35 to 45 s slower.
- **The model comparison in a third job.** About 40 s of setup, on build changes only, where the cold launch comparison
  takes 490 to 545 s anyway. Move it if the second job turns out to be the longest.

### Device suites on two runners

With `main`'s outputs the build takes 30 to 45 s, so the device suites set the length of required CI. **Measured** on two
pull requests that change one line in `:shared`, from the steps and from what apksim writes in its reports:

| | [Job 163523010172](https://github.com/codeAbode87/HomeSafe/actions/runs/52825813862/job/163523010172) | [Job 163720711604](https://github.com/codeAbode87/HomeSafe/actions/runs/52884279464/job/163720711604) |
|---|---:|---:|
| Whole job | 278 s | 332 s |
| Setup and app build | 70 s | 66 s |
| Device test APKs | 17 s | 7 s |
| All 13 suites | 172 s | 226 s |
| `journeys`, two processes | 172 s | 226 s |
| `e2e`, one process per test | 104 s | 153 s |
| The other 11 together, one after another | 197 s | 277 s |
| CPU time of all suites | 490 s | 741 s |
| Check of the staged classes | 12 s | 23 s |

The limit is the CPU. Three suites run at a time. While the journeys ran, 3.1 and 3.5 of the 4 cores were busy on
average, and apksim names the other suites as what slows most of them. The second runner was half as slow again at the same work.

What was compared, all **estimated** from those numbers:

| Option | Whole job | Why |
|---|---:|---|
| More shards or another order on one runner | 240 to 305 s | The CPU time alone fills 3.7 cores for 132 to 200 s |
| Start suites as their APKs are ready | 7 to 17 s less | That is all the test APKs take |
| Check the staged classes four suites at a time | 9 to 17 s less | They don't depend on each other |
| Build once, hand the APKs to a second runner | 15 to 30 s longer than building twice | The second runner waits for the build, an upload and a download |
| Build on both runners, from `main`'s outputs | 175 to 235 s | Each has half of the CPU time |

The last one is in place, with the faster check. One part is `app` and `journeys`, which share an APK, with the journeys in
four processes. The other is every other suite, starting with `e2e`. That is 241 and 249 s of CPU time in the first run,
373 and 368 s in the second. AndroidJUnitRunner spreads tests over shards by a hash of their names. For four shards that
gives the longest 83 and 106 s of tests, where two had 151 and 204 s.

It costs about 2 runner minutes more per pull request (estimated), because setup and build happen twice. On `main`, which
builds from nothing, it is about 4. The second runner is always GitHub-hosted.

If this becomes the slowest check again, `e2e` is what sets the length of its part. Two of its tests at a time would take
about 30 s off, each still in its own process.

### One debug build instead of two

The debug APK and the stability reports each compiled the app, in two jobs: 408 s together in run 52701087713, 421 s in
[52705374927](https://github.com/codeAbode87/HomeSafe/actions/runs/52705374927), 393 s in 52705875164. One job now compiles
once and packages the APK from it. **Estimated** 195 to 310 s, so 85 to 225 s less runner time, about what the native
split adds. This job itself takes up to 1.5 minutes longer than the slower of the two did, well within the native jobs.

The analyzer's options are part of the compile key. They changed none of the APK's 1,199 entries when #474 compared both
builds in one local run. [Two checks](tandoor-stability.md) now enforce that on every run and on every build change.

### Stability gate from `main`'s outputs

The gate took 246 s on a one-line change to the app (job 163522778260), 209 s of them in its build step. Gradle's median
was 169 s. Its log says nothing about the build, so only this much is **measured**:

| Seconds | In that job |
|---|---:|
| Checkouts, engine and JDK | 10 |
| Tests of the scripts, pinned tools | 9 |
| Android SDK | 7 |
| Build step: clone, lock, build with the analyzer, APK with services, comparison | 209 |
| Uploads | 7 |

In the same run `tandoor-native` built the same app from `main`'s outputs in 45 s, on another runner. What the gate now
does differently:

- A pull request [starts from `main`'s outputs and stability reports](tandoor-stability.md#reports-from-main), and
  analyzes only the modules it affects.
- The first build is the whole app, not its libraries. Making dex of the external libraries no longer waits for the last
  Kotlin module. In run 52819804994 the eight slowest of those steps took 77 s together, on four threads.
- The SDK installs while the scripts are tested.
- The log shows the seconds of each phase and the slowest steps.

**Estimated**, to be replaced with what the log shows:

| Change | Modules analyzed | Build step |
|---|---:|---:|
| Nothing in the app | 0 | 50 to 70 s |
| `:app` or one feature | 1 or 2 | 70 to 100 s |
| `:shared` or below | 11 | 160 to 190 s |
| `main`, always from nothing | 11 | 180 to 200 s |

Of the last 31 commits on `main` that changed the app or its lock, 7 would analyze nothing, 4 one or two modules and 20
all of them. Four of the 20 changed the lock or another shared file. The other 16 changed `:shared`, `:core-data`,
`:resources` or another module near the bottom. The next section is about those.

`main` pays with one more build with the analyzer in every `tandoor-outputs.yml` run, about 2 minutes (estimated), and
two more each night.

Restoring the downloads was left out: [an earlier trial](android-build-times.md#local-measurements) found no gain.

### Not done: `main` draws the previews' base

The previews job (163522798681) spent 312 s on the branch and 250 s on its merge base. With outputs restored, the builds
took 63 and 1 s. The other 246 s each are 367 pictures in two renderers, so outputs can't help. The base's could come from
`main`:

- A workflow on `main` with the paths of `ui-previews.yml` draws them and saves them, about 5 minutes per change to the app.
- The key has to name what is drawn, not the commit, since most merges change no picture: the tree of those paths, the
  engine, the renderer's pins and scripts, the JDK and the runner image. Only an exact match counts, only complete pictures
  are saved, and only `main` saves.
- An entry is about 176 MB, so `output_caches.py` should keep the newest three.

The job isn't required for a merge, and later pushes of a branch already reuse its base.

## Engine 514e75da

Measured in [this run](https://github.com/codeAbode87/HomeSafe/actions/runs/52874479170) on engine 297751f0, each family on one runner. 514e75da adds only a
faster start of clean optimized builds: 5 to 10% less for the APK and the bundle in Tandoor's CI.

| Build | From nothing | Nothing changed | After an edit |
|---|---:|---:|---|
| Debug app and device tests | 140 s | 2 s | 67 s, a function in `:shared` |
| Lint | 125 s | 1 s | 35 s, one feature |
| Debug app with the stability analyzer | 82 s | | 62 s, 3 of 11 modules analyzed |

What a pull request restores from `main` on another runner isn't measured yet. "analyzed N of 11 modules" in the stability
gate's log and "N reports reused from main" in "Host tests, lint and model" show it. The release bundle is now built
without a key, and Tandoor picks threads and heap itself on hosted runners: "4 threads, 6g heap" in the stability gate's log.

What `main` pays: one more job in every `tandoor-outputs.yml` run, about 5 runner minutes (estimated: a compile, lint from
nothing and the setup), and about 4 more each night. The analyzer build there already existed. The lint entry was 21 MB
compressed in Tandoor's CI. The `debug` entry grows by 73 MB before compression.

Values that are lower on purpose stay, and so do four threads and 6 GB where a job may get a self-hosted runner: the device
job of `tandoor-native` and the cold launch builds.

## Play internal release

The previous run took 628 s including 149 s of preparation, 401 s building and checking the bundle,
and 58 s uploading. The old rehearsal took 12m05s. **Estimated** savings are 100–140 s per publish.
Replacing the Rust compile should save about 120–140 s. The measured 7–9% improvement in build time
with four threads and a 6 GB heap, now Tandoor's own choice, may save another 25–35 s. Allow 30–50 s for the second runner,
artifact transfer and signing. Measure both jobs together, including queue time. The estimate still
exceeds the historical Gradle median of 365 s.

The Play builder and rehearsal verify a pinned Linux engine with SHA-256 and GitHub build provenance.
Both start clean with compiled output caching off. The bundle is built with `--unsigned`, so the builder
has no key at all. CI transfers the unsigned bundle and qualification inputs for one day. The builder needs the repository Firebase client only. A fresh runner verifies both digests,
uses jarsigner and runs the existing checks. Only that runner receives the upload key and Play account.
[Release details and reruns](release-to-play.md#what-the-job-does).

## Android CLI journeys

[Run 52701087609](https://github.com/codeAbode87/HomeSafe/actions/runs/52701087609) took 13m29s wall time, about 13.4 runner minutes. The journey step took 507s, including 488s of agent time and 19s of overhead. The median agent seconds across that run and successful nightlies 52584060353, 52142481599 and 51976783550 are 118 for settings, 96 for moments, 94 for camera-detail, 77 for sign-in and 54 for wrong-password (rounded). The planner assigns the longest first, adding 4s per fresh apksim. Today's three groups are settings, moments plus wrong-password, and camera-detail plus sign-in. New XML files get 95s until measured. Unsupported paths fail planning.

Replaying the reference timings gives a longest group of about 211s including simulator starts. **Estimated** wall time is 9–10 minutes and total runner time 15–17 minutes before queueing and billing rounding. Allow 288s for build and smoke, 10s for packaging, 30–50s per parallel runner for checkout, download, image, server, CLI and reporting, and 10s for aggregation. The nightly issue reporter is unchanged. Check actual setup times, concurrent agent throttling, all five results and identical APK digests on the first full run.

The build uses the public checkout with no service configuration or local credentials. Only the signed debug APK and ordered public fake server JARs travel in the one-day input artifact. The build records SHA-256 for both the APK and archive. Each runner checks both, starts a separate server and uploads its usual journey results for one day. The aggregate checks the inventory against each shard, preserves the original artifact name and summary format for 14 days, and fails on unexpected skips, cancellations or failures. Rerun failed jobs within one day or rerun the whole workflow after artifacts expire. The existing PR scope is all journeys or smoke only. No token still means smoke only, and the nightly reporter still requires all journeys.

## Baseline Profile sign-in

[Attempt 1 at 8a4fcc1e](https://github.com/codeAbode87/HomeSafe/actions/runs/52701087714/attempts/1) reported only the sanitized category “Home feed timeout”. [Attempt 2](https://github.com/codeAbode87/HomeSafe/actions/runs/52701087714/attempts/2) verified 55,659 rules in each profile. The failing run was the reusable qualification workflow also used by weekly generation. It already checks the fake server and streams. There is no evidence that a longer timeout would help.

Connect accepts taps before autofill settles. Also, the sign-in screen withholds navigation until an optional biometric offer is dismissed, but the old test checked only the first three seconds. The helper now waits for UI idle after autofill, taps the enabled tagged button, and handles a late offer within the existing 30s Home deadline. Scroll benchmarks sign in during setup. No retry was added. The first failure's exact screen is unknown, including whether biometrics were available. Future failures distinguish a remaining form and a dismissed offer from other feed timeouts without exposing screen contents. Confirm the tagged tap, feed scroll and AndroidX merge on API 34.
