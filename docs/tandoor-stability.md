# Native Compose stability comparison

The `Native Compose stability comparison` workflow runs manually and on same-repository pull requests that change its implementation. The required Android build and stability gate runs the same comparison with Tandoor.

The job verifies both Git revisions and the SHA-256 hashes of the Skydoves 0.15.0 compiler and comparison JARs and Kotlin 2.5.0 standard library. In a disposable clone it adds the local compiler plugin to the 11 KMP modules with baselines. It regenerates the clone’s debug lock and accepts only the expected compiler pins and affected module declaration hashes. The application dependencies, checksums, repositories, class paths and import record must remain unchanged.

The overlay orders the Skydoves analyzer before Compose rewrites composable function types. With Kotlin 2.5.0 and Skydoves 0.15.0, reversing this order changes the inferred stability of a class holding composable lambdas, such as Finance’s `TopicSection`, from `UNKNOWN` to `STABLE`. The comparison still rejects this change.

The required gate compiles once for both the reports and the debug APK:

1. In a clean clone it adds the plugin and builds the locked debug app. There are no Firebase inputs yet, and this APK is deleted. It builds the app rather than its libraries so that external libraries become dex while Kotlin compiles. It exports the reports.
2. It adds the trusted debug services and builds the signed `:androidApp` APK in the same clone, which reuses the compiled modules. If any report was written again, the plugin ran next to the services, and the job fails. It exports the APK after package and signer verification. This build has no action cache.
3. It compares the reports with the baselines. A failure here leaves both exports for review.

The log then lists the seconds of each phase and the slowest steps of the first build. The second build only gives its time, because it has the services.

## Reports from `main`

On a pull request the first build starts from [`main`’s compiled outputs](ci-compiled-outputs.md). Tandoor doesn’t cache a compilation with a third-party plugin, so `main` saves the 11 reports with those outputs. A pull request then [adds the plugin only to the modules](../scripts/ci/tandoor_stability_reuse.py) it can affect, and uses `main`’s report for each of the others. All 11 are always compared with the baselines.

Which modules those are is planned from the sources: a module is analyzed if anything tracked in it, in a module it uses, in the lock, in the stability configuration or in the two scripts that set up the plugin differs. The build must then prove the plan for every module that wasn’t analyzed:

- Tandoor restored its Kotlin step from `main`’s outputs. The key covers its sources, options, libraries, the class signatures of the modules below, the compilers and the JDK.
- All project modules it uses hold the same class files as on `main`, byte for byte.

So the plugin would have read exactly what it read on `main`. If one module fails this, the job starts again with the plugin in all 11. A module that wasn’t analyzed was compiled without the plugin, so the plugin can’t have changed it.

`main` makes the reports in `tandoor-outputs.yml`, which has no secrets. It saves them only if the build with the plugin has the class files of the clean build without it. Every run compares them with the previous ones. The nightly run also edits a composable in `:finance`, analyzes that commit in full and with the saved reports, and requires the same reports and classes. The gate itself restores nothing on `main`.

## The plugin must not change the app

The plugin is part of each module’s compile key, so this build and one without the plugin never reuse each other’s compiled modules. It must not change what they hold, and two checks enforce that:

- `ci-green` compares a [fingerprint](../scripts/ci/tandoor_stability_classes.py) of every file the Kotlin compiler wrote for the 11 modules with the one from `tandoor-native`, which builds the same commit without the plugin. Every later build step sees the plugin’s effect only through those files. This runs whenever the native tests do. It would fail, for example, if a composable were annotated with `@TraceRecomposition`, because the plugin adds code there.
- `Native Compose stability comparison` builds the whole signed APK both ways with made-up services and requires the same bytes. It reports separately when only the packaging differs.

## Local runs

The local comparison without `--services-root` still builds both APKs so it can report how many entries changed after excluding signing records and ZIP metadata. This diagnostic does not determine stability. Both modes check the updated lock and preserve the caller’s strict import policy.

The adapter requires Android compiler reports made by this build, or proven as above, and compares them to the committed baselines with Skydoves’ own comparison function. Missing reports, invalid inputs, comparison failures and stability differences fail the job. Run the focused tests with `python3 -B -m unittest scripts.ci.test_tandoor_stability scripts.ci.test_tandoor_stability_native`. The local comparator test skips when the two runtime JARs are absent from the Gradle cache. CI provides both explicitly through `STABILITY_JARS`.
