# HomeSafe build runners

| Job | Required label | Hosted fallback |
| --- | --- | --- |
| iOS tests and build | homesafe-ios on the ARM MacBook Pro | macos-latest |
| Mac DMG | homesafe-dmg on the ARM MacBook Air | macos-15 |
| Tandoor Android debug and apksim | homesafe-android inside an isolated Linux x64 guest | ubuntu-24.04 |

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

CI compiles each pinned Tandoor commit once and keeps the binary in the Actions cache
(`.github/actions/tandoor-engine`). Compiling takes about three minutes. The first run after a change to
`tandoor.version` does it, and jobs that start together may each do it once.

Three jobs always compile their own: the Play publish job and its rehearsal in `tandoor-release.yml`, so that nothing
from a cache comes near the upload key, and the lock job in `dependency-updates.yml`, whose result is committed.

For a Tandoor commit with a published Linux x64 engine, review the SHA-256 from the
upstream build and put one line `<40-character commit>:<64-character SHA-256>` in
`.github/actions/tandoor-engine/linux-x64.pin`. The checkout must include
`engine/install_prebuilt.py`. Matching Linux x64 jobs verify the binary against that digest
and GitHub build provenance. They skip the Actions binary cache and fail if verification
or downloading fails. Other revisions and platforms keep the existing source build and cache.
Remove the pin to return all jobs to that path. Publishing and lock jobs remain separate.
