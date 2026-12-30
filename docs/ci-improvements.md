# CI improvements to make

Ideas found while Android moved from Gradle to Tandoor, with the times that suggest them. Times come from single runs
of #519 (before) and #520 (after) on 2026-12-29 and vary by a few minutes. Measure again before and after each change,
and change one thing at a time. Move an entry to *Done* with its measured result.

## To do, largest expected gain first

| # | Improvement | Evidence | Watch out for |
|---|---|---|---|
| 1 | Restore Tandoor's downloaded libraries in every Tandoor job | Only `tandoor-native.yml` does (`homesafe-tandoor-files`). The other jobs start with an empty store and download and convert the same libraries | Not in the Play publish job, for the same reason it compiles its own engine |
| 2 | Free Actions cache space first | The repository is at its 10 GB limit, so GitHub deletes caches that are still useful. Two copies of the API 34 emulator image take 4.4 GB | Item 1 needs the room |
| 3 | Don't rebuild the base APK for the cold launch check | It builds both APKs, 10.5 min of a 12.6 min job. `main` already built the base | Base and head must come from the same engine and flags, or the comparison is unfair |
| 4 | Run the Baseline Profile job less often on pull requests | The longest job: 35 min, 23.6 of them on an emulator | It proves the profile still works. Keep it for changes to startup code, and nightly |
| 5 | Skip repeat checks on `main` when the pull request passed on the same tree | iOS already does this (`already-tested`). The #519 merge repeated a 26.6 min launch check and a 10.3 min stability gate on an identical tree, before a release | Play publishing relies on these, so the skipped run must be proven to be the same tree |
| 6 | Run one stability check, not two | "Android build and stability gate" (7.2 min) and "Native Compose stability comparison" (5.0 min) overlap | Compare what each one checks first |
| 7 | Share one full host test run | `tandoor-native`, the Axiom inventory (8.4 min) and the host golden job (5.0 min) each run the whole suite | The Axiom job needs independent runs by design |
| 8 | Speed up the desktop tests | 15.8 min, still Gradle | See whether Tandoor can run `desktopTest` |
| 9 | Group Dependabot updates and open them at a quiet hour | A change to `dependabot.yml` opened five pull requests at once. #520's jobs then waited up to 18 min for a runner | |
| 10 | Let a newer commit replace a run that hasn't started publishing | Merges in quick succession each queue the full set | Never cancel an upload in progress |
| 11 | Run only the affected tests on pull requests again | Gradle's jobs used Axiomatic to pick tests. `tandoor-native` runs all host tests (194 to 231 s, with the APK build) and all device suites (325 to 345 s) every time | The nightly Axiom jobs already prove Tandoor's selection is right. They pin Axiomatic 0.14.0; 0.17.0 is out |
| 12 | Make Android lint faster | 472 to 569 s in `tandoor-native`, against 289 to 479 s for most Gradle runs with a saved cache. "Nightly Android lint" repeats it on pull requests that touch it | Keep the same findings |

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
