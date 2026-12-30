# Native Compose stability comparison

The `Native Compose stability comparison` workflow runs manually and on same-repository pull requests that change its implementation. The required Android build and stability gate runs the same comparison with Tandoor.

The job verifies both Git revisions and the SHA-256 hashes of the Skydoves 0.15.0 compiler and comparison JARs and Kotlin 2.5.0 standard library. In a disposable clone it adds the local compiler plugin to the 11 KMP modules with baselines. It regenerates the clone’s debug lock and accepts only the expected compiler pins and affected module declaration hashes. The application dependencies, checksums, repositories, class paths and import record must remain unchanged.

The overlay orders the Skydoves analyzer before Compose rewrites composable function types. With Kotlin 2.5.0 and Skydoves 0.15.0, reversing this order changes the inferred stability of a class holding composable lambdas, such as Finance’s `TopicSection`, from `UNKNOWN` to `STABLE`. The comparison still rejects this change.

The required gate compiles once for both the reports and the debug APK:

1. In a clean clone it adds the plugin and builds the locked `:app` Android library, whose dependencies cover all 11 reports. There are no Firebase inputs yet. It exports the fresh reports.
2. It adds the trusted debug services and builds the signed `:androidApp` APK in the same clone, which reuses those compiled modules. If any report was written again, the plugin ran next to the services, and the job fails. It exports the APK after package and signer verification.
3. It compares the reports with the baselines. A failure here leaves both exports for review.

The plugin is part of each module’s compile key, so this build and one without the plugin never reuse each other’s compiled modules. It must not change what they hold, and two checks enforce that:

- `ci-green` compares a [fingerprint](../scripts/ci/tandoor_stability_classes.py) of every file the Kotlin compiler wrote for the 11 modules with the one from `tandoor-native`, which builds the same commit without the plugin. Every later build step sees the plugin’s effect only through those files. This runs whenever the native tests do. It would fail, for example, if a composable were annotated with `@TraceRecomposition`, because the plugin adds code there.
- `Native Compose stability comparison` builds the whole signed APK both ways with made-up services and requires the same bytes. It reports separately when only the packaging differs.

The local comparison without `--services-root` still builds both APKs so it can report how many entries changed after excluding signing records and ZIP metadata. This diagnostic does not determine stability. Both modes check the updated lock and preserve the caller’s strict import policy.

The adapter requires fresh Android compiler reports and compares them to the committed baselines with Skydoves’ own comparison function. Missing reports, invalid inputs, comparison failures and stability differences fail the job. Run the focused tests with `python3 -B -m unittest scripts.ci.test_tandoor_stability scripts.ci.test_tandoor_stability_native`. The local comparator test skips when the two runtime JARs are absent from the Gradle cache. CI provides both explicitly through `STABILITY_JARS`.
