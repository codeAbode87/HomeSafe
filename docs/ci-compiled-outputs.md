# Compiled outputs from `main`

A pull request's checks can start from what Tandoor compiled on `main`, and compile only what the
change affects. Three rules hold:

- **Only `main` saves**, in one workflow, [`tandoor-outputs.yml`](../.github/workflows/tandoor-outputs.yml).
- **Pull requests and branches only restore**, in reviewed jobs.
- **Releases compile everything.** No job that builds, rehearses, signs or publishes one uses this or
  any other Actions cache. `restore` also does nothing on `main`, so the checks there compile everything too.

[`test_tandoor_outputs_workflow.py`](../scripts/ci/test_tandoor_outputs_workflow.py) fails if a workflow
breaks one of these, or if a job that isn't on its list starts to restore.

## What is saved

The engine's action cache (`$TANDOOR_STORE/actions`): aapt2, KSP, Hilt, Kotlin, Java, dex and R8 results.
Its keys cover the engine, OS, JDK, tools, options and every input file. Nothing else from the store is
saved, because the engine checks nothing else when it reads it. Library dexing and packaging still run.

| Family | Made from | Used by |
|---|---|---|
| `debug` | the app, its device tests and host tests | UI previews, clip journeys, lint, `tandoor-native`, the CLI journeys and the stability gate |
| `benchmarkRelease` | the APK for cold launches | cold launch |

R8 reads the whole app and runs again after any change to it, so `benchmarkRelease` mostly saves
compilation.

The `debug` entry also holds the [Compose stability reports](tandoor-stability.md#reports-from-main) of the same
commit, less than 1 MB. The analyzer that makes them is a third-party compiler plugin, and Tandoor doesn't cache a
compilation with one. With them the stability gate (`gradle` in `ci.yml`) runs the analyzer only in the modules a
change can affect, and restores the others.

That gate has a secret, the debug services. It takes the outputs before the secret arrives and saves nothing. The
cache is off in the only build that has the services.

`ci-green` compares the gate's classes with those of `tandoor-native`. Until the gate restored too, that also compared
restored classes with compiled ones on every pull request. Now it does so only for the modules the gate analyzes. The
others are compared here, on `main`: every run compares its clean results with the saved ones.

An entry's name holds the family, OS, architecture, engine binary, JDK and commit. A job takes the newest
one for its own engine and JDK. After an engine or JDK change there is none until `main` has saved again.

## Who saves

No existing job could be relied on. Previews and clips don't run on `main`. `tandoor-native` is skipped
there when the pull request already passed on the same tree. The cold launch gates publishing. So
`tandoor-outputs.yml` runs on pushes to `main` that can change the app, every night, and by hand. Each run
builds with an empty store and saves only its own results, so nothing passes from entry to entry.

### The base of cold launches

The `benchmarkRelease` run also saves its APK, for the [cold launch check](webrtc-live.md) to compare with. Every
build there comes from `tandoor_startup_build.py`, so this is the APK that check would have built itself, inspected in
the same way. The key holds everything it is made from, and only an exact match is used.

Before, that check alone saved it, at the end of its job on `main`. All 24 lookups on 2026-12-30 missed:

| Lookups | Why | Now |
|---:|---|---|
| 10 | The change brought its own Tandoor engine, 4 of them with other build scripts too | Can't be saved before. One build if the app is the same, else the second reuses steps of the first |
| 7 | The change edited the build scripts | Only the scripts that decide how an APK is built count |
| 4 | A newer merge had cancelled `main`'s run, or was about to | This workflow isn't cancelled. Of the merges that wait, the newest runs |
| 2 | `main`'s run for that commit was still going | Still possible for the 7 minutes or so (estimated) that this workflow takes |
| 1 | The base was a commit of another branch | Found if `main` has built the same app |

The JDK, the SDK packages and the runner image never differed. In 20 of the 24 the two sides are the same app by
today's rules, so one build or none is enough. In 3 they aren't, and one commit is no longer at hand. All four runs of
#540 built two only because a journey that records profiles had changed.

A build may save at most 2 GB before compression. On every push to `main` and once a day,
[`cache-cleanup.yml`](../.github/workflows/cache-cleanup.yml) keeps the two newest entries per family
and the six newest startup APKs (68 MB each).
GitHub allows 10 GB for all caches together. On 2026-12-30 they reached 10.6 GB, 7.2 GB of it three pull
requests' copies of the API 34 emulator. Those are no longer kept: restoring one took 18 to 40 s, and making
one takes 44 to 59 s. If the limit is reached, GitHub drops the caches unused for longest, and a job without
an entry only takes longer.

## Why this can be trusted

- GitHub lets a pull request read `main`'s caches, but not write them. The action also refuses to save
  unless the ref is `main` and the event is a push, a schedule or a manual run. `pull_request_target` and
  `workflow_run` use `main`'s ref with a pull request's code, so they aren't on that list.
- The stability reports are saved only for the class files of the clean build, and compared with the previous ones.
- The seeding job has no secrets and builds only commits that are on `main`.
- The engine checks each entry's checksums, key and paths. That finds damage, not a dishonest author.
- Every run on `main` compares each result it shares with the previous entry. The nightly run also builds
  the app from the saved outputs, once unchanged and once with an edit in `:shared`. Both APKs must be
  identical to clean ones. The unchanged one is built from the whole checkout, so it also proves that what the startup
  key leaves out doesn't matter to the APK. One file may differ: `r8/resources.txt`, R8's log of why it kept each
  resource. When several references keep one, the log names whichever a thread found first. Nothing reads it.
- Any failure of that workflow on `main` deletes all entries and saved startup APKs, and opens an issue. It can be a real
  difference, or just a failed build or download.

What remains: `pr-autopilot.yml` and `dependency-updates.yml` have `workflow_run` jobs that handle pull
request code on `main`'s ref. Code that takes over such a job could write `main`'s caches directly. This
was already so for the greenlight, download and startup APK caches. The comparison would find a changed
entry on the next run on `main`. Until then it could affect pull request checks. A release would still be
compiled from its sources, but `main` skips `tandoor-native` when the same tree passed on the pull request,
so a wrong test result could count for a release.

Host test classes aren't part of an APK, so only the comparison of entries covers them.

## When the check fails

Read which files differ in the log. The entries are already gone, so pull requests compile
everything until the workflow passes on `main` again. To delete them by hand, run
`GITHUB_REPOSITORY=<owner>/<repo> python3 scripts/ci/output_caches.py --all`. To make every branch ignore old entries, change `v1` in
[`tandoor_outputs.py`](../scripts/ci/tandoor_outputs.py).

## Measuring

A pull request that changes this machinery runs the nightly check by itself. For each family it builds the
app four times: clean, from outputs, with an edit clean, and with the edit from outputs. The run's summary
lists the seconds, how many steps were restored, the slowest steps that still ran, and the entry's size. It
saves nothing. The transfer from GitHub's cache can only be seen once `main` has saved an entry: look at the
"Starting from main's outputs" line of a pull request's job, and at the time of its build.

Measured on one hosted runner per family, run 52774931945 on 2026-12-30, seconds to build the app. Every
restored APK was identical to its clean one.

| Family | Clean | Nothing changed, restored | Edit in `:shared`, clean | The same edit, restored | Cache entry |
|---|---:|---:|---:|---:|---:|
| `debug` | 128 | 29 | 126 | 80 | 69 MB |
| `benchmarkRelease` | 319 | 3 | 318 | 264 | 54 MB |

`:shared` is near the bottom of the module graph, so most other edits should reuse more. R8 always reruns
after an edit. What the jobs themselves save can only be seen once `main` has saved an entry.
