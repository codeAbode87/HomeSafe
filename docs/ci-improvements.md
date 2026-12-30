# CI improvements to make

Ideas found while Android moved from Gradle to Tandoor, with the times that suggest them. Times come from single runs
of #519 (before) and #520 (after) on 2026-12-29 and vary by a few minutes. Measure again before and after each change,
and change one thing at a time. Move an entry to *Done* with its measured result.

See the [Android timing comparison](android-build-times.md) for Gradle baselines and sample sizes. The download experiment there supersedes item 1 below. Both native Android and standalone lint already restore downloads. Extending that cache needs a measured gain including transfer time.

## To do, largest expected gain first

| # | Improvement | Evidence | Watch out for |
|---|---|---|---|
| 1 | Restore Tandoor's downloaded libraries in every Tandoor job | Only `tandoor-native.yml` does (`homesafe-tandoor-files`). The other jobs start with an empty store and download and convert the same libraries | Not in the Play publish job, for the same reason it compiles its own engine |
| 2 | Save fewer caches on pull requests | Two copies of the API 34 emulator image took 4.4 GB of the 10 GB limit. Caches of closed pull requests are now deleted after each merge, but an open one can still fill it | Item 1 needs the room |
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
