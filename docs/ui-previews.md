# UI previews and screenshots

You can't judge a UI change from a diff. HomeSafe turns a change into pictures through Layoutlib, the renderer
behind Android Studio's preview pane, on your own machine or on CI (for an agent's sandbox with no Android
toolchain). Whole-app pictures come from the journeys on the JVM (the desktop target): each step of each
journey leaves a PNG under `app/build/journeys/` (`./gradlew :app:desktopTest`; see [desktop.md](desktop.md)).

| What | Command | Draws | Output |
|---|---|---|---|
| **Every preview**, as CI draws them | `scripts/render-ui-previews.sh OUT_DIR` | every `@Preview` in `:shared`, the features and `:app`, as Android draws them | `OUT_DIR/android/*.png` |

While iterating, use the preview server instead:

```bash
scripts/preview BankSync,StatusBadge     # draws the matching previews, prints the PNG paths
scripts/preview --list                   # every preview
scripts/preview --all                    # the whole catalogue, warm
```

It keeps Layoutlib and the compilers loaded between calls, so after an edit a preview costs compiling what
changed plus about a second (see [The preview server](#the-preview-server)).

Both build the debug app with [Tandoor](tandoor-android.md), without Gradle, and draw it with the same server.
`scripts/render-ui-previews.sh OUT_DIR` starts afresh every time. It needs `tandoor` on `PATH`, `JAVA_HOME` (21) and
`ANDROID_HOME`, which `scripts/tandoor --with scripts/render-ui-previews.sh OUT_DIR` sees to. Add
`--only finance,HomeFeed` to draw only the previews whose module, function or name contains one of those words,
which is much quicker than drawing them all. `scripts/render-ui-previews.sh --list` prints every preview.

A full gallery splits the catalogue between two headless JVMs. They share the same build and renderer
inputs, each with half the 3 GB heap budget. Each process also needs its own native Layoutlib memory.
`--only` and the live preview server still use one JVM.

## Previews are the catalogue

A preview is a no-argument `@Preview` composable in `shared/src/commonMain` or a feature module's
(`features/<name>/src/commonMain`), written next to the code it shows. It draws a stateless composable from
fixtures, as the screen UI tests do. See `ui/screens/HomePreviews.kt`.

- Android Studio draws it in the editor.
- Layoutlib draws it too, with nothing to register. `scripts/ci/tandoor_previews.py` reads every `@Preview` in
  the `commonMain` and `androidMain` sources of `:shared`, `features/*` and `:app`, with its arguments.
  Previews are called by reflection, so keep them private, as compose-rules wants.
- It reads source, so a preview must be a top-level function, and its `@Preview` arguments literals or
  a `const val` of the same file. Anything else fails the build and names the file.

Give screen previews a phone's size, `@Preview(widthDp = 412, heightDp = 915)`. Without a size, a preview is drawn
as big as its content. Wrap component previews in
`FrigateTheme` rather than `FrigatePreview`, because the latter's `Surface` fills the whole canvas.

## The renderer

**Compose Preview Screenshot Testing**
([docs](https://developer.android.com/studio/preview/compose-screenshot-testing)) is Google's host-side tool. It
draws through Layoutlib, the renderer behind Android Studio's preview pane, so it's Android-exact.

CI runs that tool's renderer directly: `scripts/ci/tandoor_previews.py` gives it the classes, resources and locked
libraries of Tandoor's debug build. The renderer's own jars are pinned by checksum in
`config/ui-previews-renderer.txt`, in class path order. The renderer draws one frame: animations show their first, and
nothing is clicked or scrolled. On 29 December 2026 all 367 previews matched the Gradle suite's pixel for pixel, on one Mac;
that suite is gone since, so look the pictures over when you move the renderer to a new version.

## The preview server

`tools/preview-server/PreviewServer.java` runs the same renderer as Google's screenshot suite
(`compose-preview-renderer`, on Layoutlib). `scripts/ci/tandoor_previews.py` builds the app, writes the renderer's
inputs and starts the server, for CI and for `scripts/preview`, which leaves it running. What the server changes is
class loading:

- One class loader holds Layoutlib and the renderer for the server's life. Layoutlib's native library loads only
  once per JVM, which is why the suite, building a new loader per run, needs a new JVM and ~7 s every time.
- The app's classes (each module's classes and R classes) are loaded per "generation". When any of them changes,
  the next request starts a new generation in ~0.1 s and so draws the new code.
- Previews are drawn as themselves, by their JVM name, private ones included, with the `@Preview` arguments
  read from the sources.

Each `scripts/preview` call has the checkout's warm Tandoor build the debug app, then asks the server on 127.0.0.1.
Measured on a busy dev Mac on 29 December 2026, one preview each time: no edit 0.3 s; the first edit to a module
14–19 s and later ones 6–12 s, in `:home` and `:shared` alike, of which drawing is about 1 s; all 367 previews 200 s.

- **Lifecycle:** one server per checkout, ~1–3 GB of memory, and 260 MB on disk in `androidApp/build/preview-server`
  (its port, log and inputs). It exits after 30 idle minutes, or with `scripts/preview --stop`, which also ends the
  checkout's Tandoor and removes what the server read. It restarts by itself when `tandoor.lock`, the renderer's pins,
  `PreviewServer.java` or `tandoor_previews.py` changes. Calls in one checkout wait for each other.
- **The first call:** on a machine, `scripts/tandoor` builds Tandoor, and the renderer's jars are downloaded (~250 MB,
  in `~/.cache/homesafe-previews`). In a checkout, Tandoor compiles the app or takes it from its cache.
- **Errors:** a compile error is printed with its file and line. A preview that throws prints its exception and the
  line in your code. Either way the script exits non-zero.
- **Gradle files:** Tandoor builds from `tandoor.lock` and the `tandoor.xdl` files, so a change to a Gradle file
  shows only once [the model is updated](tandoor-android.md#updating-the-model).
- **It leans on internals:** the engine's `RendererInput` and the renderer's `RenderEnvironmentBootstrapper`. A new
  version in `config/ui-previews-renderer.txt` may change them.

## In pull requests

The **UI previews** workflow (`.github/workflows/ui-previews.yml`) runs on a push to a branch other than `main` when
something a preview is drawn from may have changed (`paths` in the workflow).
It isn't part of `ci-green`.

1. It builds the pinned Tandoor and draws the branch with `scripts/render-ui-previews.sh`, then the merge base with the same script. The merge
   base's pictures are kept in the Actions cache under its commit, so a later push to the branch draws only the branch.
   The build starts from [what `main` compiled](ci-compiled-outputs.md) if that is saved.
2. `scripts/ui_previews.py` compares the two runs file by file and lays out a gallery.
3. The gallery goes to `refs/previews/<branch>-<digest of its name>` as one parentless commit, force-pushed each time. It's outside
   `refs/heads`, so a normal clone never downloads it. Its `README.md` is the gallery on GitHub, and the run's
   summary links it.
4. If the branch has an open pull request, a before/after table goes into the description between
   `<!-- ui-previews:start -->` and `<!-- ui-previews:end -->`. The table shows only what changed, what's new and what was removed.

The job fails only if a preview can't be drawn at all. A preview that merely looks different is what the gallery is
for.

## For agents

**Where Tandoor can build** (your machine, or a sandbox with the Android SDK, `cargo`, and a way to GitHub, crates.io,
Google Maven and Maven Central):

1. Change the composable. Add or adjust a preview for the state you changed.
2. Run `scripts/preview <words>`, naming the previews you're working on (`--list` shows them all). It prints the
   PNGs, in `build/ui-previews/live/`.
3. Open the PNGs and look at them, then iterate. Draw everything once at the end (`scripts/preview --all`), to
   catch a shared component you changed elsewhere.

**In a sandbox that can't build** (for example a Claude Code cloud environment whose network policy blocks
`dl.google.com`): push the branch, then run `scripts/fetch-ui-previews.sh --wait`. It waits until the workflow has
drawn the pushed commit, then unpacks the gallery into `build/ui-previews/<branch>/`. Start from its `README.md`,
which lists what changed first. It takes one CI run, a few minutes per round.

### Letting a Claude Code cloud environment build

The androidx libraries, the renderer and the Android SDK live only on Google's servers. In the environment's settings,
allow `dl.google.com` and `maven.google.com`, plus `github.com`, `crates.io` and `static.crates.io` to build Tandoor, or
choose a broader network access level. `scripts/tandoor` needs JDK 21 and `cargo` too.

The build and the renders also need the Android SDK. A setup script can install it. Take the current command-line tools
link from [the Android Studio downloads page](https://developer.android.com/studio#command-tools):

```bash
export ANDROID_HOME=$HOME/android-sdk
mkdir -p "$ANDROID_HOME/cmdline-tools"
curl -sSLo /tmp/tools.zip https://dl.google.com/android/repository/commandlinetools-linux-13114758_latest.zip
unzip -q /tmp/tools.zip -d "$ANDROID_HOME/cmdline-tools" && mv "$ANDROID_HOME/cmdline-tools/cmdline-tools" "$ANDROID_HOME/cmdline-tools/latest"
yes | "$ANDROID_HOME/cmdline-tools/latest/bin/sdkmanager" --licenses >/dev/null
"$ANDROID_HOME/cmdline-tools/latest/bin/sdkmanager" "platforms;android-37.0" "platforms;android-36" "build-tools;36.0.0"
echo "sdk.dir=$ANDROID_HOME" > local.properties
```

