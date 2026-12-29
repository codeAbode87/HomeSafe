"""Run only the disposable ClipRange control. Never narrow an ordinary test gate."""
from collections import Counter
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import uuid
import xml.etree.ElementTree as ET

from scripts.ci.tandoor_axiom_control import CONTROL_CLASS, EXPECTED, require
from scripts.ci.tandoor_device_parity import read_suite, runner

IMAGE = "ghcr.io/aglose/apksim:0.104.0"
# Adding one second to 'from' shifts two starts and shortens two durations.
ASSERTIONS = {
    EXPECTED: ("1498.0", "1499.0"),
    CONTROL_CLASS + "#aDetectionAtTheEdgeOfWhatWasRecordedSlidesInWholeRatherThanBeingCut": ("14.5", "13.5"),
    CONTROL_CLASS + "#aDetectionLongerThanAClipMayBeKeepsItsStartAndStopsAtTheLimit": ("1098.0", "1099.0"),
    CONTROL_CLASS + "#anInstantaneousDetectionStillMakesAClipLongEnoughToSave": ("5.0", "4.0"),
}
FAILURES = frozenset(ASSERTIONS)


def check_report(path, selected, failures):
    require(path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1)
    rows = read_suite(path)
    require(Counter(key for _, key, *_ in rows) == Counter(selected))
    require(not any(retries for *_, retries in rows))
    require({key for _, key, failed, _ in rows if failed} == failures)
    messages = {}
    suite = ET.parse(path)
    require(len(suite.findall(".//testcase")) == len(rows))
    require(len(suite.findall(".//failure")) == len(failures))
    require(not suite.findall(".//error") and not suite.findall(".//skipped"))
    for case in suite.findall("testcase"):
        failure = case.find("failure")
        if failure is not None:
            key = case.get("classname") + "#" + case.get("name")
            message = failure.get("message", "")
            require(message.startswith("java.lang.AssertionError:"))
            require((failure.text or "").startswith(message))
            expected, actual = ASSERTIONS[key]
            numbers = re.findall(r"\d+\.\d+", message)
            require(numbers and numbers[0] == expected and numbers[-1] == actual)
            require(len(failure) == 0)
            messages[key] = message
    require(messages.keys() == failures)
    return messages


def execute(apk: Path, known: set[str], selected: set[str], *, mutated: bool) -> int:
    """The caller validates locked APK provenance and new selection against the baseline."""
    require(apk.resolve(strict=True) == apk and apk.is_file() and apk.suffix == ".apk" and apk.stat().st_size)
    require(FAILURES <= selected < known)
    require(all(re.fullmatch(r"[A-Za-z_$][\w$]*(?:\.[\w$]+)+#[\w$]+", key) for key in selected))
    full = {key for key in known if key.startswith(CONTROL_CLASS + "#")}
    require(len(full) == 9)  # pinned by tandoor_axiom_control.edit
    # Explicit methods even when all nine were selected. Run a separate
    # class filter as an oracle, including tests omitted by the selection.
    filters = ",".join(sorted(selected))
    require(len(filters.encode()) <= runner.MAX_CLASS_ARG)
    failures = FAILURES if mutated else set()
    observed = instrument(apk, filters, selected, failures)
    require(instrument(apk, CONTROL_CLASS, full, failures) == observed)
    return len(selected)


def instrument(apk, filters, cases, failures):
    name = "clip-control-" + uuid.uuid4().hex
    quiet = dict(stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                 env={k: os.environ[k] for k in ("PATH", "HOME")})
    with TemporaryDirectory() as directory:
        result = Path(directory) / "suite.xml"
        command = [
            "docker", "run", "--rm", "--pull=never", "--network=none", "--name", name,
            "-v", f"{apk}:/work/test.apk:ro", "-v", f"{directory}:/results",
            "--entrypoint", "instrument.py", IMAGE, "/work/test.apk", "/work/test.apk",
            "--xml", "/results/suite.xml", "-e", "class", filters, "--", "--headless",
        ]
        try:
            status = subprocess.run(command, timeout=120, **quiet).returncode
        except subprocess.TimeoutExpired:
            # Killing the Docker client alone can leave the test JVM running.
            subprocess.run(["docker", "rm", "-f", name], timeout=15, **quiet)
            raise ValueError("Device control timed out") from None
        require(status == int(bool(failures)))
        return check_report(result, cases, failures)
