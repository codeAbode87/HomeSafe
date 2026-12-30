# Dependency updates

Once a week the dependencies are brought up to date with nobody doing it. Dependabot opens the
pull requests, CI tests them, and the **Dependency updates** workflow merges the ones that are
nothing but version numbers. An update that needs code changed is never merged for you: it stays
open, labelled `dependencies: needs a human`, with a comment saying what it needs.

The pieces:

- [`.github/dependabot.yml`](../.github/dependabot.yml): what is updated, and when.
- [`.github/workflows/dependency-updates.yml`](../.github/workflows/dependency-updates.yml): what
  happens to each pull request once CI has finished on it.
- [`scripts/ci/dependency_gate.py`](../scripts/ci/dependency_gate.py): the script that decides
  whether a pull request is "only version numbers".
- [`scripts/ci/dependency_lock.py`](../scripts/ci/dependency_lock.py): makes `tandoor.lock` again
  for the new versions, and commits it to the pull request.

## What gets updated

Early every Monday (03:00 Pacific), Dependabot looks at:

| What | Where | Pull requests |
| --- | --- | --- |
| The app's libraries, Gradle plugins and Gradle itself | `gradle/libs.versions.toml`, `settings.gradle.kts`, the Gradle wrapper | minor and patch updates together in one; each major version by itself |
| The actions the workflows use | `.github/workflows/*.yml` | all together in one |
| The relay's Python packages | `relay/requirements.txt` | minor and patch together in one; each major by itself |
| The relay's base image | `relay/Dockerfile` | one |

A version is only proposed once it has been out for a week (`cooldown`), which is long enough for
most broken or malicious releases to have been noticed and pulled.

Not updated, because Dependabot can't read them: the go2rtc build CI downloads
(`scripts/ci/go2rtc-testsrc.sh`, pinned with a checksum), the iOS app's WebRTC Swift package (it
is in the Xcode project, with no `Package.swift`), and anything installed at `latest`.

Two things are left out on purpose (`ignore` in `dependabot.yml`). The Android Gradle Plugin waits
for Tandoor; see [below](#taking-a-new-android-gradle-plugin). And `material3` is never proposed a
new minor version. It is numbered after the Compose it is built for and is still an alpha, so the
next one is on offer while `composeMultiplatform` stays on the stable release, and taking it
brings that whole alpha Compose in over the pinned version (1.13.0-alpha01 did, and broke the iOS
weather notification's painting). Move it by hand when `composeMultiplatform` moves.

A relay update that merges changes nothing on the box until the relay is next deployed. CI's
**Relay and CI scripts** job is what tries it first: it builds the image and imports `relay.py`
against the packages that were installed.

## What happens to a pull request

Each time CI finishes on a Dependabot branch, the workflow looks at the pull request. If the version
catalog changed, it first sees to [`tandoor.lock`](#the-tandoor-lock), and CI goes round again. Then:

1. **CI is green and the diff is only version numbers.** If there is an agent key (below), an
   agent reads the release notes Dependabot put in the description and checks them against what
   the app uses. Unless it finds something a person has to act on, the pull request is
   squash-merged, and CI is started on `main`, so the merge is built and sent to Play internal
   testing like any other.
2. **CI is green but the diff has more in it than version numbers.** Somebody pushed a code change
   to the branch (you, or the repair job below). It is labelled and left for you to review and
   merge.
3. **CI is red.** With an agent key, the repair job reads the failed logs and works out which
   update broke the build. It **holds that update back**, putting its version line back to what
   `main` has, so the others in the pull request still merge; CI runs again on the result. What
   was held back, and why, is written on the pull request and collected in an issue titled
   "Dependency updates that were held back". For a pull request with a single update there is
   nothing to hold back, so the agent may fix the code instead, and that lands in case 2: yours to
   review. If it decides the failure had nothing to do with the update, it reruns the failed jobs.
   Without a key, the failed jobs are rerun once in case it was a flake, and a second failure is
   labelled for you.

The repair job tries at most twice per pull request.

## The Tandoor lock

Android is built by Tandoor from `tandoor.lock`, which lists every library file with its checksum. A
new version in `gradle/libs.versions.toml` needs a new lock, and Dependabot doesn't know that. So a
catalog update's first CI run is usually red, and then:

1. The **lock** job checks out `main`, puts the pull request's catalog in it and runs `tandoor lock`
   with the pinned engine. No Gradle is involved. The catalog has to differ from `main`'s in nothing
   but versions, each of them one exact version.
2. If the pull request's lock is not the same, the **refresh** job commits the new one to the branch
   and starts CI on it.
3. When CI has finished, all of this happens again. The lock is made a second time, and the gate
   goes on only if the pull request's is the same, byte for byte.

The two jobs are apart because of what each could do if something went wrong in it. The lock job
reads what Maven repositories answer, so it has no secret and a token that can only read. The
refresh job can push, so it runs only `main`'s script and gets nothing but the lock. It checks that
the file looks like a lock, uses only repositories `main`'s does and gives no file `main` already
has another checksum. It never checks the branch out, and its push goes through only if the branch
hasn't moved.

A lock is refreshed once for each Dependabot or repair commit. If one that was just committed is
wrong again, it is left for you rather than tried for ever. The commit's message has
`[dependabot skip]` in it, which lets Dependabot go on rebasing the pull request over it. When two
catalog updates are open and one merges, the other's lock conflicts; Dependabot rebases it, and the
new head gets a lock of its own.

The workflow won't refresh the lock, and labels the pull request for you, when:

- **`main` changed the lock, the catalog, `gradle.properties` or a `tandoor.xdl` since the branch
  started.** Comment `@dependabot recreate`.
- **The pull request changes one of those itself**, other than the catalog's versions. Finish it by
  hand: `tandoor lock` at the root, with the engine at the commit in the workflow's `ENGINE_SHA`.
- **The lock job failed.** Its log says why.

What it relies on, all of it about `main`:

- **`tandoor.lock` has no `[import]` record.** That record ties the lock to one Gradle import, and a
  strict build refuses any other catalog until someone imports again. `[import scope]` stays. The
  lock job stops if the record is back, for instance after a `tandoor import`.
- **`tandoor lock` with no update changes nothing.** The lock job tries that first and stops
  otherwise, since the difference would ride along with the update. A new engine can cause it: commit
  the lock it writes together with the new pin.
- **The `tandoor.xdl` files take their versions from the catalog.** `tandoor lock` can't see that a
  version written out in one should have moved too. For the shared modules the Gradle
  comparison in CI catches that. For the app's own, check by hand.

### Taking a new Android Gradle Plugin

Tandoor accepts only the plugin versions it has been taught, so Dependabot doesn't propose any. Once
an engine release supports the one you want:

1. Move every Tandoor pin in the workflows and scripts to that engine
   (`scripts/ci/test_tandoor_version.py` finds one you missed).
2. Set `agp` in `gradle/libs.versions.toml`, and `androidPlugin` in `tandoor.xdl` if it is written
   out there.
3. Run `tandoor lock` and commit all of it as one pull request of your own.

To have Dependabot propose them again, delete the `com.android.*` entry under `ignore` in
`dependabot.yml`, and the test for them in `scripts/ci/test_dependency_lock.py`. An update to a
version the engine doesn't know then fails in the lock job and waits for you.

## What counts as only version numbers

[`dependency_gate.py`](../scripts/ci/dependency_gate.py) reads the difference between `main` and
the pull request's head, and says yes only if all of these hold:

- Every changed file is a manifest it knows, and every changed line is a version in it: a
  `[versions]` entry in the catalog, the tag after `uses: some/action@`, a `name==version` line in
  `requirements.txt`, the tag on a Dockerfile's `FROM`, a plugin or library version in a Gradle
  script, the Gradle version and checksum in `gradle-wrapper.properties` (along with the wrapper
  jar and scripts Gradle regenerates with it). No file added or removed, no line added or removed,
  nothing renamed, no dependency swapped for another.
- If the branch has commits that aren't Dependabot's, each line is either what `main` has or what
  Dependabot proposed. So the repair job can take an update out, but it cannot pick a different
  version or slip in an update of its own and still have the pull request merge.
- If the catalog or `tandoor.lock` changed, the lock is byte for byte the one the lock job made.

Every commit the script takes for Dependabot's has to be one GitHub itself attributes to
Dependabot and marks as signed. The Gradle wrapper's jar and scripts count only when the Gradle
version itself changed, not beside a new checksum alone. The script runs from `main` and only reads the pull request out of git, so a branch cannot change the
rules it is judged by. Its tests are `scripts/ci/test_dependency_gate.py`, which CI runs.

## The agent key

Merging updates that pass needs no setup at all. Reading the release notes and repairing a red
pull request need Claude Code, run on a Claude subscription with the `CLAUDE_CODE_OAUTH_TOKEN`
repository secret (Settings → Secrets and variables → Actions), made with `claude setup-token`. No
API key is used.

Without it, a green update still merges, a red one is retried once and then left for you.

The agent is kept away from anything it could do harm with:

- Both agent jobs run with a read-only token and no shell: they read and, for the repair, edit
  files. Nothing from the pull request is built or run in a job that holds the key, and Claude
  Code itself is installed in a step with no secret in its environment. The repair job hands its
  change over as a patch, and a separate job with no agent in it commits that to the branch.
- The agent can only ever stop a merge, never cause one. Whatever it changes goes back through CI
  and the gate above, which is a script, not a judgement.
- The repair job cannot change workflows, `.claude/` or the Gradle wrapper; a patch that touches
  one, renames included, is refused whole.
- CI started on a Dependabot branch after a repair gets no secrets, the same as the run GitHub
  starts for a Dependabot pull request.
- A Dependabot branch's iOS job runs on a GitHub-hosted macOS runner, not the self-hosted Mac that
  other branches use: the new versions' build code runs on a machine that is thrown away. It is
  slower there, since nothing is cached between runs.

Because it cannot build anything, the repair job works from the failed log alone, and CI is what
tells whether it was right. Holding an update back always builds, since `main` does.

## When something needs you

Look for the `dependencies: needs a human` label. Each labelled pull request has a comment saying
why: what is wrong with the lock, what in the diff isn't a version number, what the review found in the release notes, or what
failed and what the repair job made of it. Review it, push to it or merge it like any other pull
request. Once you have pushed to a Dependabot branch, Dependabot stops rebasing it. (The workflow's
own lock commits don't count.)

To look at a pull request again after rerunning CI by hand, run the **Dependency updates** workflow
(Actions → Dependency updates → Run workflow) with its number.

To stop a dependency being proposed, add an `ignore` entry for it to `dependabot.yml`, or comment
on its pull request: `@dependabot ignore this major version` (or `this minor version`,
`this dependency`) where it is the only update, `@dependabot ignore <dependency name>` in a
grouped one. To pause everything, set `open-pull-requests-limit: 0` on an ecosystem there.

## Why it is built this way

- **`workflow_run`, not a job in CI.** A workflow run that a Dependabot pull request starts gets a
  read-only token and no secrets. A `workflow_run` workflow is always the copy on `main`, with its
  own token, and it runs when CI is done, which is the moment to decide.
- **Merged by the workflow, not by GitHub's auto-merge.** Auto-merge is switched on when a pull
  request opens and stays on for whatever is pushed later. Here the decision is made about the
  exact commit CI just passed, and the merge names that commit.
- **CI is started by hand in three places.** GitHub starts no `push` or `pull_request` run for
  something done with a workflow's own token. So the workflow
  starts CI on the branch after it pushes a lock or a repair, and on `main` after a merge; that is
  why `ci.yml` has a `workflow_dispatch` trigger and publishes for one on `main`.
- **A job that waits for CI.** Nor does GitHub start a `workflow_run` when a CI run started that way
  ends: four pull requests the repair job had pushed to in November and December 2026 were never
  looked at again, green ones included. So after a push, or a rerun of such a run, the **follow** job waits for CI, then starts
  this workflow by hand. That needs no other token, since `workflow_dispatch` is the exception.
- **`DEPENDENCY_UPDATES_TOKEN`** is an optional secret the merge uses instead of the workflow's
  token when it is set. It is only there in case GitHub refuses a merge with the workflow's token
  (which is not allowed to push changes to workflow files); the comment on the pull request shows
  GitHub's error if that happens. A fine-grained token for this repository with Contents, Pull
  requests and Workflows: read and write.
