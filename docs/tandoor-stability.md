# Native Compose stability comparison

The `Native Compose stability comparison` workflow runs manually and on same-repository pull requests that change its implementation. The required Android build and stability gate runs the same comparison with Tandoor.

The job verifies both Git revisions and the SHA-256 hashes of the Skydoves 0.15.0 compiler and comparison JARs and Kotlin 2.5.0 standard library. In a disposable clone it builds the original locked Android debug app, then adds the local compiler plugin to the 11 KMP modules with baselines. It regenerates the clone’s debug lock and accepts only the expected compiler pins and affected module declaration hashes. The application dependencies, checksums, repositories, class paths and import record must remain unchanged.

The overlay orders the Skydoves analyzer before Compose rewrites composable function types. With Kotlin 2.5.0 and Skydoves 0.15.0, reversing this order changes the inferred stability of a class holding composable lambdas, such as Finance’s `TopicSection`, from `UNKNOWN` to `STABLE`. The comparison still rejects this change.

The required gate runs two independent matrix legs on separate runners at the same pinned commits. Delivery alone stages trusted debug services and exports the original signed APK after package and signer verification. Analysis compiles the locked `:app` Android library with the plugin, without Firebase inputs or delivery build state. Its dependencies cover all 11 reports. It exports the fresh reports before comparing baselines. Both legs must pass for `ci-green` and Play publishing. A failure leaves the other leg running so its verified artifacts remain available.

The synthetic delivery check still runs both phases sequentially in separate checkouts.

The local comparison without `--services-root` still builds both APKs so it can report how many entries changed after excluding signing records and ZIP metadata. This diagnostic does not determine stability. Both modes check the updated lock and preserve the caller’s strict import policy.

The adapter requires fresh Android compiler reports and compares them to the committed baselines with Skydoves’ own comparison function. Missing reports, invalid inputs, comparison failures and stability differences fail the job. Run the focused tests with `python3 -B -m unittest scripts.ci.test_tandoor_stability scripts.ci.test_tandoor_stability_native`. The local comparator test skips when the two runtime JARs are absent from the Gradle cache. CI provides both explicitly through `STABILITY_JARS`.
