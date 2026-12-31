# HomeSafe build runners

| Job | Required label | Hosted fallback |
| --- | --- | --- |
| iOS tests and build | homesafe-ios on the ARM MacBook Pro | macos-latest |
| Mac DMG | homesafe-dmg on the ARM MacBook Air | macos-15 |
| Tandoor Android debug and apksim | homesafe-android inside an isolated Linux x64 guest | ubuntu-24.04 |

Only the device suites use the Linux guest, and only one of their two parts. The other part, with `:app`'s
tests and the journeys, and the host tests, lint and model comparison run next to it. They are always on
`ubuntu-24.04`, because one guest would take the jobs in turn.

The Mac DMG and Tandoor jobs use the hosted selector in build-runner.yml.
It checks the existing RUNNER_STATUS_TOKEN inventory before queuing a job.
Only the two configured maintainers' same-repository pull requests and protected main builds qualify.
An unavailable inventory, busy machine or missing label selects hosted infrastructure.
The selector is a snapshot. If a runner disappears after selection, cancel the run,
set the repository variable HOMESAFE_HOSTED_ONLY to true and rerun **all** jobs.
Remove the variable after recovery. The existing IOS_RUNNER override and iOS watchdog operate independently.

Use dedicated, unprivileged build environments with no personal files, deployment credentials or signing keys.
Register the Air and Linux guest without default runner labels and add only their role label after a smoke test.
The Air requires Apple silicon, initialized Xcode and working disk image tools.
The Linux guest needs Rust, the Android SDK, and Docker inside the guest for apksim.
Both jobs provision JDK 21. Keep the Linux guest isolated from host mounts and Windows interop.
Runner labels route jobs and do not enforce access control. Review workflow changes before
authorizing any external contributor workflow. Keep release comparison and Play publishing on hosted runners.

## Prebuilt Tandoor

The lock job in `dependency-updates.yml` compiles its own Tandoor because it commits the result.
The Play bundle builder and its rehearsal require a pinned Linux x64 binary. Both call the pinned
installer directly and stop on a missing pin, mismatched commit, failed download, wrong digest or
failed build attestation. Neither restores an engine or compiled outputs from the Actions cache.
Separate hosted jobs sign and check the bundles without installing or running the Tandoor CLI.

For a Tandoor commit with a published Linux x64 engine, review the SHA-256 from the
upstream build and put one line `<40-character commit>:<64-character SHA-256>` in
`.github/actions/tandoor-engine/linux-x64.pin`. The checkout must include
`engine/install_prebuilt.py`. Matching Linux x64 jobs verify the binary against that digest
and GitHub build provenance. They skip the Actions binary cache and fail if verification
or downloading fails. Only ordinary jobs using `.github/actions/tandoor-engine` can fall back to
compiling from source and caching the engine on other platforms or revisions. When updating
`tandoor.version`, update the pin in the same change so release builds can still run.
