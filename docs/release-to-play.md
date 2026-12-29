# Releasing to Play internal testing

Every push to `main` that gets a green CI publishes a signed Android App Bundle to the
**internal testing** track. The job is `publish-internal` in
[`.github/workflows/ci.yml`](../.github/workflows/ci.yml); it runs only after every Android,
Gradle, unit-test, greenlight and relay job has passed, so a failing test never reaches a tester's phone. It doesn't wait
for the iOS jobs: nothing in the bundle comes from them, so a slow Mac or a red iOS run leaves
`ci-green` red without holding the Play build back. A dependency update the automation merges sets off
no push run (see [dependency-updates.md](dependency-updates.md)), so CI is started on `main` for
it, and that run publishes in the same way.

When `main` didn't move between a pull request's CI run and its merge, the code on `main` is
exactly what that run tested. `ci-green` records the tree (git's hash of every file) it passed on
as a `ci-green tree` status on the pull request's head. `main`'s run compares it with its own (the
`already-tested` job, [`scripts/ci/already-tested.sh`](../scripts/ci/already-tested.sh)), and on a
match it skips iOS. The Gradle, relay and device jobs still run. Every CI run on `main`
also requires the [cold-launch gate](webrtc-live.md#cold-launch-regression-gate-ci) to
build the benchmark pair, exercise optimized sign-in and compare launches before Play
publication. If the trees differ or the check cannot read them, iOS runs too.

Nothing here is automatic on a fresh repo — the six secrets below have to exist first, and Play
itself needs some one-time setup that its API cannot do for you.

## What the job does

1. Refuses to start if any release secret is missing.
2. Builds the release with [Tandoor](tandoor-android.md) from the tracked `tandoor.xdl` files and
   `tandoor.lock`, in a clean checkout, signed with the upload key.
3. [Checks the finished bundle](#what-the-bundle-has-to-pass). If any check fails, the job fails
   and nothing is uploaded.
4. Uploads the `.aab` to the internal track with `status: completed`, along with `mapping.txt`
   so Play can deobfuscate R8-minified crash reports.
5. Keeps the bundle and its mapping file as a workflow artifact for 90 days. The mapping is the
   only way to read a stack trace from that build once R8 has renamed everything, so keep it.

The release notes shown to testers are the commit subject, then the version (see
[versionName](#versionname)) and the short SHA.

### What the bundle has to pass

[`scripts/ci/tandoor_release.py`](../scripts/ci/tandoor_release.py) looks at the bundle itself:

- signed by the upload certificate alone, with the package, `versionCode` and `versionName` of this
  run, and not debuggable or test-only
- shrunk, optimized and obfuscated by R8, with a `mapping.txt` whose ID is in every DEX file
- a Baseline Profile that isn't empty and names these DEX files by checksum
- fewer resources than were linked, so the ones the app doesn't use are gone
- native libraries for all four ABIs
- the release client's values from `google-services.json`, not another client's
- the permissions, HomeSafe's own components and the exported components listed in
  [`androidApp/release-manifest.txt`](../androidApp/release-manifest.txt), and no others
- device APKs from Google's bundletool for an arm64 and an x86_64 phone

A new permission or component, from the app or a library, fails the check until that list has it
too. The log names the lines to add and remove.

Pull requests that touch the release build run the same build and checks with a throwaway key
([`tandoor-release.yml`](../.github/workflows/tandoor-release.yml)). It has no secrets and uploads
nothing, and it isn't part of `ci-green`.

## One-time Play Console setup

The Play Developer API can only publish to an app that already exists, and it cannot perform the
very first upload. So, by hand, once:

1. Create the app in [Play Console](https://play.google.com/console) with package name
   `com.meticulouscreations.homesafe`.
2. Upload one bundle manually to the internal testing track and complete the app content
   questionnaires Play blocks releases on (privacy policy, data safety, content rating, target
   audience). Build one locally with the four `ANDROID_KEY…` variables of the
   [secrets](#the-secrets) set, but `ANDROID_KEYSTORE_FILE` (a path) for the keystore:

   ```
   tandoor build :androidApp --variant release --bundle --locked
   ```

   It lands in `.tandoor/release/androidApp/androidApp-release.aab`.
3. Add your testers to the internal testing track and accept the opt-in link yourself.
4. Leave **Play App Signing** enrolled (the default). The key in `androidApp/keystore/` is then
   the *upload* key: Play re-signs with the app signing key it holds. That is what makes the
   upload key replaceable if it is ever lost — but back it up anyway, because replacing it takes
   a support round-trip.

### The service account

The upload authenticates as a Google Cloud service account that Play trusts. It is created in
Google Cloud and granted its rights in Play Console — two different consoles, which is what makes
this fiddly.

1. **Link a Cloud project.** Play Console → **Setup → API access**. If nothing is linked, it
   offers to link an existing Google Cloud project or make one; the `homesafe-percysafe` Firebase
   project is fine.
2. **Enable the API** in that Cloud project:
   [Google Play Android Developer API](https://console.cloud.google.com/apis/library/androidpublisher.googleapis.com).
   This is the easiest step to miss, and skipping it fails the upload with a 403 that reads like a
   permissions problem.
3. **Create the service account** in Google Cloud → **IAM & Admin → Service Accounts** (the API
   access page links straight there). It needs **no GCP roles at all** — every right it has comes
   from Play. Note its email, which ends `@<project>.iam.gserviceaccount.com`.
4. **Create the key**: on that service account's row, **⋮ → Manage keys → Add key →
   Create new key → JSON → Create**. The downloaded file is the credential that becomes
   `PLAY_SERVICE_ACCOUNT_JSON`. Anyone holding it can publish as you, so it goes straight into the
   secret and nowhere else.
5. **Grant it access to the app**: Play Console → **Users and permissions → Invite new users**,
   paste the service account email, and in the **App permissions** tab select HomeSafe and grant
   *View app information* and *Release apps to testing tracks*. Nothing more — it does not need
   production release rights. (Play renames these checkboxes from time to time; those two are the
   minimum, whatever they are currently called.) Then **Invite user**.
6. **Wait a few minutes.** Permission changes propagate slowly, and an upload attempted right
   after granting them can still fail with a 401.

A Firebase Admin SDK service-account key is *not* a substitute: it authenticates to Firebase, has
no Play grant, and will be rejected.

## The secrets

Put all six in the repository's **`play-internal` environment**
(Settings → Environments → New environment → `play-internal` → *Environment secrets*). Keeping
them there rather than at repository level means no other job in this workflow can read them, and
lets you add a required reviewer later if you ever want a human to approve a publish.

| Secret | What it is |
| --- | --- |
| `ANDROID_KEYSTORE_BASE64` | `androidApp/keystore/homesafe-release.jks`, base64-encoded |
| `ANDROID_KEYSTORE_PASSWORD` | `storePassword` from `keystore.properties` |
| `ANDROID_KEY_ALIAS` | `keyAlias` from `keystore.properties` |
| `ANDROID_KEY_PASSWORD` | `keyPassword` from `keystore.properties` |
| `PLAY_SERVICE_ACCOUNT_JSON` | the whole service-account JSON key file, verbatim |
| `GOOGLE_SERVICES_JSON` | `androidApp/google-services.json`, base64-encoded |

`GOOGLE_SERVICES_JSON` already exists — the `gradle` matrix jobs use it. Copy it into the
environment as well, or the publish job will not see it.

To produce the two base64 values on this Mac (the `-w0`-less form is the macOS one; both files are
gitignored, so this is the only place they exist):

```bash
base64 -i androidApp/keystore/homesafe-release.jks | pbcopy
```

```bash
base64 -i androidApp/google-services.json | pbcopy
```

## versionCode

`androidApp/tandoor.xdl` reads the `versionCode` property, defaulting to `1`. CI passes
`github.run_number`, which is unique and only ever increases for this workflow — no state to keep,
no bump commits.

Play rejects any upload whose `versionCode` is not strictly greater than every code already
uploaded. If the manual first upload used a code at or above the current run number, set the
repository variable `VERSION_CODE_OFFSET` (Settings → Secrets and variables → Actions →
*Variables*) to a number that lifts the run number past it. Only ever raise it.

## versionName

A release's `versionName` is `appVersionBase` (in `gradle.properties`, `1.0` today) plus the
number of the pull request its commit merged: PR #62 ships as `1.0.62`. The publish job looks the
PR up from the commit and passes the whole name to Tandoor; a push to `main` that came from no PR ships as the plain base, with a warning on the run. Local builds are the plain base too (debug adds `-debug`).

Because the PR number is known before the merge, the **App version** workflow
([`.github/workflows/pr-app-version.yml`](../.github/workflows/pr-app-version.yml)) writes it into
the top of every PR's description, so each PR says which version it will put on the phone. The
line carries an `<!-- app-version -->` marker; the workflow replaces it on every push or edit, and
puts it back if an edit removed it. A change to `appVersionBase` on `main` reruns it for every open
PR, whose heads haven't moved but which will now merge as the new base.

The app shows the installed version when the route badge ("Tailscale" / "Local network") at the
top right is tapped, as `1.0.62 (431)`: the `versionName`, then the `versionCode`. The release
notes Play shows testers end with the same pair.

Version names are labels, not an order: PRs can merge out of number order, and two PRs merged
back to back ship only the second (see below), which then contains both. The `versionCode` is the
one that only goes up.

## Things worth knowing

- **Back-to-back merges cancel each other.** A new run on `main` cancels the one before it,
  including a publish that is mid-upload. The newer commit publishes instead, which is usually
  what you want, but it means a versionCode can be skipped.
- **A run started again cancels nothing, and ships only main's newest commit.** A second attempt
  of a run (by hand, or by `ci-retry.yml`) waits behind a run already in progress instead of
  cancelling it. And the publish job first asks whether its commit is still the newest on `main`:
  if not, it builds and uploads nothing and ends green, because the newer commit's run publishes
  a build that contains this one.
- **A red run on `main` is tried again, once.** Nothing is published from a red run, and on `main`
  red has usually been the runner rather than the code. `ci-retry.yml` reruns the failed jobs of
  such a run if its commit is still the newest (see
  [testing.md](testing.md#when-ci-goes-red-on-main)); when they pass, the publish follows with the
  versionCode the run always had.
- **The upload itself is tried twice.** Play's API sometimes answers "The service is currently
  unavailable"; the job waits a minute and uploads again. If the first try did reach Play before
  failing, the second is refused because that versionCode is taken, and the job goes red although
  the build is on the track: check Play before rerunning.
- **A debug-signed bundle can never be uploaded.** Tandoor's `release` has no debug key to fall
  back to, and the job checks the finished bundle's certificate.
- **Testing a change to the publish job.** It only runs on `push` to `main`. A PR exercises the build
  and its checks (above), but not the upload. For that, either accept the first merge as the test, or temporarily add
  `workflow_dispatch:` to the `on:` block and a matching condition to run it by hand.
