"""Verify public debug-signed release fixtures. Never authorize a release."""
import hashlib
import hmac
import os
from pathlib import Path
import subprocess
from zipfile import ZipFile

if __package__:
    from .tandoor_preview import PUBLIC_DEBUG_CERT_SHA256
    from .tandoor_release import valid_split_report
else:
    from tandoor_preview import PUBLIC_DEBUG_CERT_SHA256
    from tandoor_release import valid_split_report


# Categories emitted by the pinned engine's diagnose_aabs. Only literals
# from this list may reach CI, never arbitrary fields from the diagnostics.
CATEGORIES = """
    signing_structure identity modules manifest resources bundle_config dex abi native assets services
    payload compression profile app_metadata dependencies debug_symbols r8_metadata r8_compose
    r8_kept_classes r8_classes r8_reports r8_configuration r8_seeds
""".split()


def require(condition):
    if not condition:
        raise ValueError


def digest(path):
    require(path.resolve(strict=True) == path and path.is_file() and path.stat().st_size)
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def jdk(env, bundle, tool, *args):
    # No build environment overrides or signing inputs are needed to verify.
    isolated = {name: env[name] for name in ("HOME", "JAVA_HOME", "PATH", "TMPDIR")}
    java = Path(isolated["JAVA_HOME"])
    require(java.is_absolute())
    command = [java / "bin" / tool, "-J-Duser.language=en", "-J-Duser.country=US",
               "-J-Duser.home=" + isolated["HOME"], "-J-Djava.io.tmpdir=" + isolated["TMPDIR"],
               *args, bundle]
    return subprocess.run(command, cwd=bundle.parent, env=isolated, check=True, timeout=180,
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
                          ).stdout.decode("utf-8", "replace")


def verify_fixture_signer(driver, bundle, env):
    # The protected verifier rejects debug signing. This separate fixture
    # requires exactly the public debug certificate and one signature block.
    with ZipFile(bundle) as archive:
        names = archive.namelist()
        require(len(names) == len(set(names)))
        signature, = [m[1] for name in names if (m := driver.SIG_SF_RE.fullmatch(name))]
        block, = [m[1] for name in names if (m := driver.SIG_BLOCK_RE.fullmatch(name))]
        require(signature.upper() == block.upper())
    driver.check_jarsigner_output(jdk(env, bundle, "jarsigner", "-verify"), "fixture")
    certs = jdk(env, bundle, "keytool", "-printcert", "-jarfile")
    (fingerprint, _), = driver.parse_keytool_signers(certs)
    require(hmac.compare_digest(fingerprint, PUBLIC_DEBUG_CERT_SHA256))


def verify(driver, reference_aab, candidate_aab, reference_r8, candidate_r8, version, env):
    stage = "inputs"
    categories = set()
    try:
        require(type(version.code) is int and version.code > 0 and isinstance(version.name, str) and version.name.strip())
        bundles = (reference_aab, candidate_aab)
        before = tuple(map(digest, bundles))
        require(not reference_aab.samefile(candidate_aab))
        for reports in (reference_r8, candidate_r8):
            require(reports.is_dir() and reports.resolve(strict=True) == reports)
        require(not reference_r8.samefile(candidate_r8))
        stage = "signer.gradle"
        verify_fixture_signer(driver, reference_aab, env)
        stage = "signer.tandoor"
        verify_fixture_signer(driver, candidate_aab, env)
        stage = "static"
        # The signed diagnostics path also checks strong manifest digests for
        # every payload entry and binds each external R8 map to its bundle.
        result = driver.diagnose_aabs(
            reference_aab, candidate_aab, reference_r8=reference_r8, candidate_r8=candidate_r8,
            expected_package="com.meticulouscreations.homesafe", expected_version_code=version.code,
            expected_version_name=version.name, allow_unsigned=False,
        )
        require(type(result) is dict and type(result["findings"]) is list)
        categories = {row["category"] for row in result["findings"]
                      if type(row) is dict and type(row.get("category")) is str}
        require(result["ok"] is True and result["scope"] == "static-aab-diagnostics-only"
                and result["authorizes_qualification"] is False and result["external_r8_checked"] is True
                and result["findings"] == [] and result["summary"]["baseline_profile_present"] is True)
        abis = result["summary"]["abis"]
        require(type(abis) is list and all(type(abi) is str and abi.strip() for abi in abis)
                and abis == sorted(set(abis)) and {"arm64-v8a", "x86_64"} <= set(abis))
        require(tuple(map(digest, bundles)) == before)
        stage = "splits"
        # The pinned driver verifies bundletool's digest and signs generated
        # APKs with one disposable identity. Both device ABIs are mandatory here.
        from homesafe_splits import compare_splits
        report = compare_splits(
            reference_aab, candidate_aab, bundletool=Path(os.environ["TANDOOR_BUNDLETOOL"]),
            expected_package="com.meticulouscreations.homesafe", expected_version_code=version.code,
            expected_abis=abis, env=env,
        )
        require(valid_split_report(report))
        require(tuple(map(digest, bundles)) == before)
    except Exception:
        # Tool output, archive entry names, R8 diagnostics and paths are private.
        print(f"fixture.{stage}", flush=True)
        for label in CATEGORIES:
            if label in categories:
                print(f"fixture.static.{label}", flush=True)
        raise ValueError(f"Public bundle fixture failed during {stage}") from None
