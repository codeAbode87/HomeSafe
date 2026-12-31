# Native Compose stability comparison

The `Native Compose stability comparison` workflow runs manually and on same-repository pull requests that change its implementation. The required Android build and stability gate runs the same comparison with Tandoor.

The job verifies both Git revisions and the SHA-256 hashes of the Skydoves 0.15.0 compiler and comparison JARs and Kotlin 2.5.0 standard library. In a disposable clone it adds the local compiler plugin to the 11 KMP modules with baselines, and declares the folder the plugin writes its report to, so that Tandoor may keep the result. It regenerates the clone’s debug lock and accepts only the expected compiler pins and affected module declaration hashes. The application dependencies, checksums, repositories, class paths and import record must remain unchanged.

The overlay orders the Skydoves analyzer before Compose rewrites composable function types. With Kotlin 2.5.0 and Skydoves 0.15.0, reversing this order changes the inferred stability of a class holding composable lambdas, such as Finance’s `TopicSection`, from `UNKNOWN` to `STABLE`. The comparison still rejects this change.

The required gate compiles once for both the reports and the debug APK:

1. In a clean clone it adds the plugin and builds the locked debug app. There are no Firebase inputs yet, and this APK is deleted. It builds the app rather than its libraries so that external libraries become dex while Kotlin compiles. It exports the reports.
2. It adds the trusted debug services and builds the signed `:androidApp` APK in the same clone, which reuses the compiled modules. If any report was written again, the plugin ran next to the services, and the job fails. It exports the APK after package and signer verification. This build has no action cache.
3. It compares the reports with the baselines. A failure here leaves both exports for review.

The log then lists the seconds of each phase and the slowest steps of the first build. The second build only gives its time, because it has the services.

## Reports from `main`

On a pull request the first build starts from [`main`’s compiled outputs](ci-compiled-outputs.md). `main` also compiles the 11 modules with the plugin and saves the results. Tandoor then compiles and analyzes only the modules a change affects, and restores the others: their classes and their reports together. The log says which modules were analyzed. All 11 reports are always compared with the baselines.

A restored report belongs to these sources because of three things:

- **Its key.** The report is part of the module’s Kotlin result. The key covers the module’s sources, compiler arguments, the plugin’s JAR and options, the stability configuration, the libraries, the JDK, the engine, and Kotlin’s snapshot of the classes of every module below.
- **What the plugin reads.** The key can only be right if the plugin reads nothing else. Its options name no file, and in version 0.15.0 its own classes open files in two places: one reads a stability configuration, an option not used here, and one writes the report. [A test](../scripts/ci/test_tandoor_stability_native.py) checks the pinned JAR for this, so that a new version gets a new look.
- **The folder.** Tandoor chooses `.tandoor/debug/<module>/plugins/com.skydoves.compose.stability.compiler/stabilityOutputDir`, and empties it before it compiles. The job accepts exactly one report for each of the 11 modules, written during this build, from a module that this build compiled or restored exactly once. Any other file of a plugin, in any module, fails the job.

Kotlin’s snapshot leaves out method bodies. Until December 2026 the job also required the same class files, byte for byte, in every module below, so a changed body in `:shared` meant 11 analyzed modules. The plugin sees only the declarations of other modules. In a local experiment with this plugin and Kotlin 2.5.0, 16 kinds of change in a lower module were compared: four changed the report above it, and each of those also changed the snapshot. A changed body or initial value changed neither.

`main` makes these results in `tandoor-outputs.yml`, which has no secrets. It saves them only if the build with the plugin has the class files of the clean build without it, and compares them with the previous ones on every run. The nightly run also adds a composable to `:finance`, changes a method body in `:shared`, and analyzes that commit in full and from the saved results. Reports and classes must be the same. The gate itself restores nothing on `main`, and fails there if a module wasn’t analyzed.

## The plugin must not change the app

The plugin is part of each module’s compile key, so this build and one without the plugin never reuse each other’s compiled modules, also not from `main`’s outputs. It must not change what they hold, and two checks enforce that:

- `ci-green` compares a [fingerprint](../scripts/ci/tandoor_stability_classes.py) of every file the Kotlin compiler wrote for the 11 modules with the ones from `tandoor-native`, whose two device jobs each build the same commit without the plugin. Every later build step sees the plugin’s effect only through those files. This runs whenever the native tests do. It would fail, for example, if a composable were annotated with `@TraceRecomposition`, because the plugin adds code there.
- `Native Compose stability comparison` builds the whole signed APK both ways with made-up services and requires the same bytes. It reports separately when only the packaging differs.

## Local runs

The local comparison without `--services-root` still builds both APKs so it can report how many entries changed after excluding signing records and ZIP metadata. This diagnostic does not determine stability. Both modes check the updated lock and preserve the caller’s strict import policy.

The adapter requires Android compiler reports made by this build, or restored by it as above, and compares them to the committed baselines with Skydoves’ own comparison function. Missing reports, invalid inputs, comparison failures and stability differences fail the job. Run the focused tests with `python3 -B -m unittest scripts.ci.test_tandoor_stability scripts.ci.test_tandoor_stability_native`. The local comparator test skips when the two runtime JARs are absent from the Gradle cache. CI provides both explicitly through `STABILITY_JARS`.
