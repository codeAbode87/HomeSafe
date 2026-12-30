# HomeSafe Android build times

Fast edits on the Mac are the clearest win. On GitHub, the Play upload and cold launch comparison still need work. A smaller number of jobs on a pull request does not tell us how fast any one of them runs.

## Before the new lint engine

These are successful job durations in seconds, excluding queue time. The Gradle column gives the median and number of completed checks on 16 app pull requests (#400, #401, #403, #404, #406–409, #411, #417, #419, #422–424, #428 and #432). It includes repeated runs. The Tandoor columns give the final runs on [#520](https://github.com/codeAbode87/HomeSafe/actions/runs/52640044302) and [#526](https://github.com/codeAbode87/HomeSafe/actions/runs/52646790642), both build changes. Runners, caches, changes and scope differed. Use this as a list of jobs to investigate, not a controlled speed test.

| Job | Gradle median (runs) | #520 | #526 | What to check next |
|---|---:|---:|---:|---|
| Android debug and Compose stability | 169 (38) | 431 | 377 | Measure the library-only analysis below. The original debug APK still has to be built and verified. |
| Cold launch against base on apksim | 481 (20) | 754 | 1,033 | Compare cache hits with hits. #529 introduced reuse of the base APK after these runs. Record both build time and launch time. |
| Standalone Android lint | 330 (36) | 596 | 682 | Measure Tandoor #97 on Linux and verify all 17 reports. The PR lint step inside the combined job is a separate measurement. |
| UI preview gallery | 800 (23) | 1,285 | 710 | Split base-cache hits from redraws and time compilation separately from rendering. |
| Android CLI journeys | 702 (3) | 625 | 781 | Time preparation separately from the agent walking the app. |
| Clip journeys on an emulator | 386 (15) | 349 | 391 | Small difference. Separate test APK assembly from AVD startup and playback. |
| Greenlight source checks | 14 (41) | 19 | 147 | Still uses Greenlight's model and Gradle on model misses. Compare hits separately. |
| Play publish, including upload | 365 (4) | 825 | 721 | Build the engine without credentials and keep release inputs isolated. Focus on bundle construction and the fresh engine build. See the breakdown below. |

Play timings use the first and last log timestamps for pushes after [#420](https://github.com/codeAbode87/HomeSafe/actions/runs/52060484232), [#422](https://github.com/codeAbode87/HomeSafe/actions/runs/52130255156), [#423](https://github.com/codeAbode87/HomeSafe/actions/runs/52144632177), [#424](https://github.com/codeAbode87/HomeSafe/actions/runs/52150856309), [#520](https://github.com/codeAbode87/HomeSafe/actions/runs/52649451462) and [#526](https://github.com/codeAbode87/HomeSafe/actions/runs/52654218202). The [#530 push](https://github.com/codeAbode87/HomeSafe/actions/runs/52665027590/job/162991811175) later took 994 seconds to publish build 1647. Its cold launch comparison missed the base APK cache and built both APKs.

| Publish job, seconds | #520 | #526 | #530 |
|---|---:|---:|---:|
| Compile Tandoor from the pinned source | 218 | 199 | 201 |
| Build locked bundle | 478 | 401 | 656 |
| Verify signer, contents and device splits | 43 | 40 | 38 |

The rest is checkout, tools, version and input checks, upload and cleanup. Compare the slow build phase on the throwaway-key release workflow before changing production. In earlier side-by-side builds without a Gradle build cache, building the bundle alone took 365 vs 273 seconds on release 1616 and 518 vs 387 on 1621 (Gradle vs Tandoor). That win did not carry over to the whole publishing job.

## Checks that changed shape

- Gradle ran unit tests (185 s median, 37 checks) and apksim tests (379 s, 31 checks) as separate jobs and could select tests. Tandoor's combined job took 1,441 and 1,193 s, including the debug build, full host and device suites, lint and a model comparison on build changes. Do not add parallel Gradle jobs to estimate merge time. On the [#530 push](https://github.com/codeAbode87/HomeSafe/actions/runs/52665027590), build and host tests took 239 s, lint 593 s and devices 351 s. About 2 minutes of the device step went to assembling 12 suites one at a time. Investigate sharing compiler startup across those assemblies before reducing coverage.
- The preview APK job took 420 and 423 s, including first-frame and notification checks. The old build-only job is not equivalent. The nightly device checks took 887 and 868 s for both modes together. Time each mode and the shared assembly separately.
- The Axiomatic inventory took 507 and 577 s, host recording qualification 301 and 441 s, and model journeys 242 and 374 s. These are independent checks, not the time to run a selected unit test. Baseline Profile qualification took 2,102 and 1,477 s including emulator work. Release rehearsal took 837 and 496 s using a throwaway key. No matching Gradle baseline was established for these jobs or dependency lock updates.
- Desktop and iOS still use Gradle. The shared model comparison deliberately invokes Gradle. None is a Tandoor speedup.

## Local measurements

With both build tools warm, earlier Mac measurements were 4.1 vs 1.8 s for a screen edit, 3.8 vs 1.4 s for a shared edit and 0.9 vs 0.07 s for a no-op (Gradle vs Tandoor). Clean debug was slower at 61 vs 67 s. Clean optimized was close at 128 vs 125 s. Repeat cold builds with the same JDK, worker limit and downloaded dependencies. Local preview redraws and the journey launcher still need matched Gradle measurements.

On HomeSafe `ad0fe7aa`, JDK 21, two Tandoor workers and a 3 GB heap, four clean checkouts with warm dependencies built the same stability overlay in APK, library, library, APK order. The locked debug build took 82.1, 77.6, 70.9 and 83.9 s respectively. All 11 JSON reports matched byte for byte in every run. Only this analysis phase changed. The ordinary signed debug APK and the baseline comparison still run.

A separate trial used the same revision and `tandoor build :androidApp --variant debug --locked --once --json` with fresh checkouts, empty Gradle homes and fresh Tandoor stores. One empty-store build took 104.6 s. Seeding 358 verified library files took 0.5 s and the second run took 112.9 s including that copy. The signed APKs were byte-identical. Setup before scheduled build steps fell from about 5.8 to 1.3 s including the copy, but the steps themselves ran longer. Restoring the GitHub cache and checking its files already took about 4.7 s on the #530 push. Keep the existing cache users and measure again on hosted runners before extending it.
