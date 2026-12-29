# HomeSafe — notes for coding agents

## Looking at UI changes

A UI change isn't done until you've looked at it. Draw the previews you touched with the preview
server, which builds with Tandoor and keeps Layoutlib loaded, and open the PNGs it prints:

```bash
scripts/preview BudgetOverview,StatusBadge   # ~1 s plus compiling what you changed
scripts/preview --list                        # every preview
scripts/preview --all                         # everything, once, before you finish
```

Add or adjust a `@Preview` for the state you changed; every one is drawn, nothing to register. A
preview taller than 3000dp is refused by the renderer (`heightDp` exceeds maximum allowed): draw a
longer page in two pictures, as the Budget page's previews do. The
`ui-previews` skill has the rest: the fallback if the server breaks, and what to do in a sandbox
that can't build.

## Building the Android app

Android builds use [Tandoor](docs/tandoor-android.md), not Gradle. `scripts/tandoor` runs the revision CI
pins with any Tandoor arguments; the first call on a machine builds it (a few minutes, needs `cargo`).

```bash
scripts/tandoor build :androidApp --variant debug --locked    # .tandoor/debug/androidApp/androidApp-debug.apk
scripts/journeys.sh build                                     # that APK and the fake Frigate's launcher
```

It reads the committed `tandoor.xdl` files and `tandoor.lock`, not the Gradle files: after changing a
dependency or another setting, [update them](docs/tandoor-android.md#updating-the-model) first. Gradle
doesn't know `:androidApp`. It builds desktop and iOS, so the shared modules have both kinds of build file.

## Wide windows and the desktop

The app also runs on a Mac (`:desktopApp`, every module's `desktop` target; see
[docs/desktop.md](docs/desktop.md)), and lays itself out by the width it has, not by device. From
840dp the shell lists everything in a sidebar (`showsSidebar()`) and the drawer's apps hand their
tabs to it (`publishAppSections`); app pages centre at a readable width (`appPageGutter`). An icon
button gets a tooltip (`WithTooltip`, reusing its content description) and what acts on a click the
hand cursor (`handCursor()`). Whole-app pictures at a laptop's size come from the JVM journeys:
`./gradlew :app:desktopTest --tests '*Desktop*'`, then `app/build/journeys/`.

## Running the Android app without an emulator

On the Mac, run, drive and test the Android app on [apksim](https://github.com/aglose/apksim)
rather than an emulator: it runs the APK as one Mac process (no VM, a first frame in ~4 s) with a
standard adb device, and runs a device-test class in seconds. The `apksim` skill has the whole loop.

```bash
brew tap aglose/apksim && brew install apksim
scripts/journeys.sh build      # the debug APK and the fake Frigate
apksim --control auto --adb auto --no-network .tandoor/debug/androidApp/androidApp-debug.apk
adb connect localhost:PORT     # PORT from that instance's ~/.apksim/tmp/<pid>/adb.port; then adb shell input/screencap/logcat, adb shell apksim nodes
fake-frigate/build/install/fake-frigate/bin/fake-frigate --port 8971 --host 127.0.0.1 --advertise localhost   # sign in at http://localhost:8971
apksim --instrument X-androidTest.apk -e class a.B#test X-androidTest.apk   # one device test, ~4 s
```

Sign in only to the fake Frigate (`admin` / `correct-horse`), never the real server; keep
`--no-network` on so the debug build's compiled-in LAN address can't reach it. Use apksim 0.4.0 or
later (`brew upgrade --cask apksim`; 0.67.0 for the skill's record, replay and crawl steps): older
ones refuse `127.0.0.1` under it. The fake binds
`127.0.0.1` and not `::1`, because the video player connects there for `localhost` and a clip
won't play otherwise. The tests run
Robolectric-style on API 36 with a simulated clock; use `scripts/preview` for preview-level checks. Use
apksim 0.92.1 or newer for clip playback and download request tests.
The two tests that read saved files back from Android’s Downloads collection need the API 34 emulator
([docs/testing.md](docs/testing.md), "Clips, end to end"). CI gates pull requests on the same test APKs in
apksim's Linux image, and on a launch comparison there; every night all of them run again, each suite also in
one process. A test must clean up after itself (scopes, callbacks, statics): that run is where a leak fails.
What only a phone can show (ART, the GPU, WebRTC video) is in [docs/testing.md](docs/testing.md).

## Cloud sessions

`.claude/hooks/session-start.sh` sets up a Claude Code cloud session: the Android SDK, a warm
Gradle, `ssh`, and Tailscale so `ssh frigate` reaches the home server. Its summary at session start
says which parts it managed; a part whose host the environment's network policy blocks, or whose
secret the environment lacks, is skipped and named there (the script's header lists both). Where
`scripts/preview` can't build, draw previews on CI with `scripts/fetch-ui-previews.sh`. iOS can't run in the cloud (no
macOS); CI runs it. The Android device suites run on apksim's Linux image wherever there is Docker.

## Pull requests merge themselves

Once CI is green and the code review is done, the PR autopilot squash-merges a pull request
([docs/pr-autopilot.md](docs/pr-autopilot.md)). Copilot reviews it, or Claude does when Copilot
can't, and the review's fixes are pushed to your branch as commits ending in `PR-Autopilot: fix`.
So pull before you push. Open a pull request as a draft, or label it `autopilot: hold`, if it
must not merge yet.

## Strings and localization

**No user-visible text is written as a Kotlin string literal.** Every word a person can read or
hear (labels, buttons, titles, empty states, errors, snackbars, dialogs, content descriptions,
notification titles/bodies/actions, channel names, generated sentences) lives in a strings XML
file, so the app can be translated by adding a `values-<lang>` folder. (iOS Swift follows Apple's
mechanism instead; see "Where strings go".) This applies to screens and components and also to
everything that produces text for them: view models, use cases, domain-model presenters, the
finance narrator and explainers, network/data code whose error messages reach the UI, and
platform notification code. A new screen or a change to an existing one that adds a literal is
not done.

### Where strings go

- **Shared code (`shared/`, and the feature modules under `features/` and `:app`, which use
  `:resources`'s generated `homesafe.shared.generated.resources.Res`)**: Compose Multiplatform resources in
  `resources/src/commonMain/composeResources/values/`. `strings.xml` holds the app-wide words
  (`common_cancel`, `common_retry`, …); each area has its own file beside it
  (`strings_moments.xml`, `strings_settings.xml`, `strings_finance_explainers.xml`, …). Every
  `values*/*.xml` file is merged, so **keys must be unique across all files**: prefix them with
  the area (`moments_empty_title`, `settings_notifications_test_button`). Look for an existing
  key before adding one, but don't reuse a key for a different meaning just because the English
  matches; translators need the context.
- **Android-only app code (`androidApp/`)**: `androidApp/src/main/res/values/strings.xml`, read
  with `context.getString(R.string.…)`.
- **iOS Swift (`iosApp/`)**: SwiftUI's `Text("…")` / `Tab("…", …)` take a `LocalizedStringKey`,
  so those literals are already keys; translations go in a `Localizable.xcstrings` String
  Catalog. Anything that is a plain `String` shown to the user uses `String(localized:)`.
- A translation is a sibling folder with the same keys: `composeResources/values-es/strings_moments.xml`.

### How to use them

- In a composable: `stringResource(Res.string.key)`, `stringResource(Res.string.key, arg1, arg2)`,
  `pluralStringResource(Res.plurals.key, count, count)`. Imports come from
  `homesafe.shared.generated.resources.*` and `org.jetbrains.compose.resources.*`.
- Outside a composable (view model, use case, domain presenter, enum label): don't build a
  `String`. Return a `StringResource` (for a fixed label, e.g. `enum class Topic(val title: StringResource)`)
  or a `UiText` (`com.meticulouscreations.homesafe.text.UiText`) for anything with arguments,
  plurals or choices: `UiText.of(Res.string.key, args…)`, `UiText.plural(Res.plurals.key, n)`,
  `UiText.Joined(parts, separator)`. A composable shows it with `text.resolve()`; non-UI code that
  must produce a `String` (a notification, a share sheet) uses `text.load()`, or plain
  `getString(Res.string.key)` (both suspend).
- Data is not copy: camera names, people's and cars' names, Frigate labels and sub-labels, sheet
  contents, numbers and amounts already formatted are passed as arguments or wrapped with
  `UiText.Verbatim` / `"…".asUiText()`. Never wrap English prose in `Verbatim`.
- Errors the UI shows: throw `LocalizedException(UiText.of(Res.string.…), technical = "HTTP 401")`
  where the failure is understood, and show `throwable.userMessage(Res.string.some_fallback)` in
  the view model. Keep anything callers match on (status codes) in `technical`, never in the
  translated text.

### Writing the XML

These rules are for the Compose resources under `composeResources/`. The Android-only
`res/values/strings.xml` files are read by Android itself and follow Android's rules instead
(there an apostrophe is escaped as `\'`).

- One string per line, no leading/trailing whitespace inside the tag (it is kept verbatim).
- Placeholders are positional only: `%1$s`, `%2$d`. Plain `%s` is not substituted. A literal
  percent sign is written as `%`, **not** `%%` (Compose resources does no `%%` unescaping).
- Do **not** backslash-escape apostrophes or quotes: `Couldn't` is written `Couldn't`, because
  Compose resources only unescapes `\n`, `\t`, `\uXXXX` and `\\`; a `\'` would show its
  backslash. XML still needs `&amp;` for `&` and `&lt;` for `<`.
- Counts use `<plurals>` (`one`/`other`), never `if (n == 1) "clip" else "clips"`.
- Whole sentences, not fragments: `"%1$s came and went %2$d×"` as one string, not
  `name + " came and went " + n + "×"`. Word order differs between languages. Pick between whole
  sentences rather than gluing optional clauses on.

### What may stay a literal

Identifiers and plumbing that no person reads: resource keys, routes, deep links, URLs, JSON
field names, Frigate labels/zone/camera ids, SQL, preference keys, notification channel *ids*,
test tags, log lines, `require`/`check` messages for programmer errors, SwiftUI `Text("…")` /
`Tab("…", …)` literals (they are `LocalizedStringKey`s, looked up in the String Catalog), and the sample *data* in
`@Preview`s and tests (a preview's camera called "Front Door" is data; the screen's "No cameras
yet" is copy and comes from resources). Tests in `commonTest` assert on `UiText`/`StringResource`
values structurally; Compose UI tests may match the English text.

Before finishing any UI change, grep what you touched for `"` and check every hit against the
list above.

## The keyboard

The app draws edge to edge, so Android's `adjustResize` moves nothing by itself: the layout has to
make room for the keyboard. The shell's pages (`ShellScaffold`'s content) and each drawer app's
pages (the `AnimatedContent` in `FinanceApp`, `WeatherApp`, `FitnessApp`, `AtlasApp`, `PackagesApp`) carry
`imePadding()`, so they end at the keyboard and the scrolling page brings the focused field up
above it. The floating navs sit outside that and stay under the keyboard.

- A text field on one of those pages needs nothing more, as long as it is in something that
  scrolls (or is near the top). The page scrolls only as far as the field itself, though: where
  things that go with it sit underneath (a search's matches, the button that submits it), put
  `rememberKeyboardClearance(typing, …, above = <the page's top padding>)`'s `modifier`
  (`ui/KeyboardClearance.kt`) on the whole of it, as the fitness workout's find card does.
- A new surface outside them (an overlay over the whole window, a screen drawn before the shell,
  a `ModalBottomSheet`'s content) applies `imePadding()` itself, as the sign-in form and the
  add-symbol sheet do. `AlertDialog`s are their own window and the system moves them.
- Insets consumed above aren't padded twice, so a nested `imePadding()` is harmless.

## Back navigation

Back is predictive: on Android the screen answers the back swipe while the finger is still
moving, not only once it lets go. Everything goes through the NavigationEvent library's
dispatcher. The manifest opts in with `android:enableOnBackInvokedCallback="true"`, which
Android 13-15 need.

- **Screens on a Navigation 3 back stack**: `NavDisplay` handles Back. Give it a
  `predictivePopTransitionSpec` that uses the swipe edge it is passed (`predictiveSharedAxis(it)`
  in `NavTransitions.kt`), so the page moves the way the finger pulls.
- **Anything else that Back closes or pops** (an overlay, a drawer, an `AnimatedContent` page
  stack): use `rememberPredictiveBack(enabled) { releasedAt -> … }` from `ui/PredictiveBack.kt`,
  not `BackHandler`. Draw the surface from `back.progress` during the swipe, and start the exit
  from `releasedAt` so nothing jumps back to rest first. An `AnimatedContent` page stack gets its
  pop scrubbed by `rememberPredictiveBackTransition(target, previous, back, label).AnimatedContent { … }`.
- A handler that only asks first (unsaved changes, then a dialog) stays still under the finger:
  don't draw a peek at a page Back won't reach.
- Handlers are last-registered-first. A subtree drawn under something that owns Back (the shell
  under an app from the drawer) sits in a `BackScope(enabled = false)`, so its newer handlers
  stay quiet. A nested stack enables its handler only while it has something to pop, so Back
  falls through to the surface around it.
