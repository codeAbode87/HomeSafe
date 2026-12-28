# Android debug with Kiln

Use JDK 21 and the Android SDK. The exact Kiln revision and SDK packages are in
[the native workflow](../.github/workflows/kiln-native.yml). From a clean clone,
put that revision's release binary on PATH and run

```sh
kiln build :androidApp --variant debug --locked --once
kiln test --variant debug --locked --again --once
```

These commands consume the tracked Android model without running Gradle.
The lock covers debug only. Do not use the debug signing fallback in the
generated model for a Play release.

With Greenlight v0.6.0 and Docker installed, run the remaining checks from
a checkout without Gradle APK outputs. The adapter stages APKs under build/
for the same headless runner CI uses. It refuses to overwrite existing APKs.

```sh
KILN_CMDLINE_TOOLS=24.0 python3 -B scripts/ci/kiln_greenlight.py
python3 -B scripts/ci/kiln_device_apks.py
scripts/ci/apksim-device-tests.py ghcr.io/aglose/apksim:0.104.0 apksim-results --isolate-e2e
```

The native job runs full suites. Keep the existing required Gradle CI jobs
for Axiom selection and recording, Compose stability, startup comparison
and publishing. The native workflow does not publish or use release secrets.

## Updating the model

After changing the Gradle build, check for drift with
`KILN_STRICT_IMPORT=1 kiln check --gradle --android-only --variant debug`.
To regenerate, work in a disposable clone of the committed change with no
local credentials. Remove only tracked kiln.xdl files and kiln.lock there.
Run `KILN_STRICT_IMPORT=1 kiln import --android-only --variant debug` and
`kiln check --android-only --variant debug --offline --model .kiln/gradle.json`.
Resolve all gaps and classpath order differences. Review generated files for
machine paths and sensitive values before committing. Never commit .kiln/.

The manual Android comparison checks the tracked debug model separately.
Its Gradle reference builds and the signed comparison import fresh models
inside disposable clones. A successful debug build does not qualify a release.
