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
| `debug` | the app, its device tests and host tests | UI previews, clip journeys, lint, `tandoor-native` and the CLI journeys |
| `benchmarkRelease` | the APK for cold launches | cold launch |

R8 reads the whole app and runs again after any change to it, so `benchmarkRelease` mostly saves
compilation.

The debug delivery (`gradle` in `ci.yml`) restores nothing. Its stability analyzer is a custom compiler
plugin, which turns the cache off for Kotlin in the modules it covers. `ci-green` also compares the classes
it compiles with those of `tandoor-native`, so it checks restored ones on every pull request.

An entry's name holds the family, OS, architecture, engine binary, JDK and commit. A job takes the newest
one for its own engine and JDK. After an engine or JDK change there is none until `main` has saved again.

## Who saves

No existing job could be relied on. Previews and clips don't run on `main`. `tandoor-native` is skipped
there when the pull request already passed on the same tree. The cold launch gates publishing. So
`tandoor-outputs.yml` runs on pushes to `main` that can change the app, every night, and by hand. Each run
builds with an empty store and saves only its own results, so nothing passes from entry to entry.

A build may save at most 2 GB before compression. On every push to `main` and once a day,
[`cache-cleanup.yml`](../.github/workflows/cache-cleanup.yml) keeps the two newest entries per family.
GitHub allows 10 GB for all caches together, and 7.7 GB was in use on 2026-12-30. Of that, 4.9 GB were two
pull requests' copies of the API 34 emulator. If the limit is reached, GitHub drops the caches unused for
longest, and a job without an entry only takes longer.

## Why this can be trusted

- GitHub lets a pull request read `main`'s caches, but not write them. The action also refuses to save
  unless the ref is `main` and the event is a push, a schedule or a manual run. `pull_request_target` and
  `workflow_run` use `main`'s ref with a pull request's code, so they aren't on that list.
- The seeding job has no secrets and builds only commits that are on `main`.
- The engine checks each entry's checksums, key and paths. That finds damage, not a dishonest author.
- Every run on `main` compares each result it shares with the previous entry. The nightly run also builds
  the app from the saved outputs, once unchanged and once with an edit in `:shared`. Both APKs must be
  identical to clean ones.
- Any failure of that workflow on `main` deletes all entries and opens an issue. It can be a real
  difference, or just a failed build or download.

What remains: `pr-autopilot.yml` and `dependency-updates.yml` have `workflow_run` jobs that handle pull
request code on `main`'s ref. Code that takes over such a job could write `main`'s caches directly. This
was already so for the greenlight, download and startup APK caches. The comparison would find a changed
entry on the next run on `main`. Until then it could affect pull request checks. A release would still be
compiled from its sources, but `main` skips `tandoor-native` when the same tree passed on the pull request,
so a wrong test result could count for a release.

Host test classes aren't part of an APK, so only the comparison of entries covers them.

## When the check fails

Read which kind of result differs in the log. The entries are already gone, so pull requests compile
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
