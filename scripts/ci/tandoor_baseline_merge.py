"""Compare one capture to the pinned AndroidX merge task without a second device run."""
from datetime import datetime
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile
from zipfile import ZipFile

GRADLE = "gradle-9.9.4"
PLUGIN = "benchmark-baseline-profile-gradle-plugin"
VERSION = "1.6.0-alpha03"
# The task needs Gradle's own libraries on its class path. Nothing here runs a Gradle build.
DOWNLOADS = {
    "gradle.zip": (f"https://services.gradle.org/distributions/{GRADLE}-bin.zip",
                   "b2e9488498a2495d12f499d55c9a16fc48b1961ef051d384e13276e333de9f9b"),
    "plugin.jar": (f"https://dl.google.com/dl/android/maven2/androidx/benchmark/{PLUGIN}/{VERSION}/{PLUGIN}-{VERSION}.jar",
                   "72981d764f480fc595a226684450e2df4d4aef9d771a2410a539e58c77b63cbd"),
}
OUTPUTS = {"baseline-prof.txt", "startup-prof.txt"}
DATED = re.compile(r"BaselineProfileGenerator_generate-(startup|baseline)-prof-([0-9]{4}(?:-[0-9]{2}){5})\.txt")

# HomeSafe consumes both profiles without filtering. Run only the plugin task
# action, with a fresh Gradle project, no wrapper, build scripts or repositories.
DRIVER = """
import java.io.File;
import java.util.List;
import org.gradle.testfixtures.ProjectBuilder;
import androidx.baselineprofile.gradle.consumer.task.MergeBaselineProfileTask;

class Merge {
    public static void main(String[] args) {
        var project = ProjectBuilder.builder().withProjectDir(new File(".").getAbsoluteFile())
            .withGradleUserHomeDir(new File("gradle")).build();
        project.getGradle().getStartParameter().setOffline(true);
        var task = project.getTasks().register("mergeEvidence", MergeBaselineProfileTask.class).get();
        task.getVariantName().set("release");
        task.getLibrary().set(false);
        task.getHasDependencies().set(true);
        task.getLastTask().set(false);
        task.getFilterRules().set(List.of());
        task.getPrintWarningNoBaselineProfileRulesGenerated().set(false);
        task.getPrintWarningNoStartupProfileRulesGenerated().set(false);
        task.getPrintWarningVariantHasNoBaselineProfileDependency().set(false);
        task.getBaselineProfileFileCollection().from(new File("dated").getAbsoluteFile());
        task.getBaselineProfileDir().set(new File("merged").getAbsoluteFile());
        task.exec();
    }
}
"""


def require(condition):
    if not condition:
        raise ValueError("Invalid baseline merge evidence")


def read(path):
    require(path.resolve(strict=True) == path and path.is_file() and path.stat().st_nlink == 1)
    data = path.read_bytes()
    require(data)
    return data


def inventory(directory):
    require(directory.resolve(strict=True) == directory and directory.is_dir())
    result = {}
    kinds = set()
    for path in directory.iterdir():
        match = DATED.fullmatch(path.name)
        require(match and match[1] not in kinds)
        datetime.strptime(match[2], "%Y-%m-%d-%H-%M-%S")
        kinds.add(match[1])
        result[path.name] = read(path)
    # includeInStartupProfile=true can produce only a startup input. AndroidX
    # includes that input in the baseline as well.
    require("startup" in kinds)
    return result


def download(work, env):
    """Fetch the merge task before anything is built, so a missing one fails early."""
    folder = work / "androidx"
    folder.mkdir()
    for name, (url, _) in DOWNLOADS.items():
        subprocess.run(["curl", "--fail", "--silent", "--location", "--retry", "3", "--proto", "=https",
                        "--output", folder / name, url], env={"HOME": env["HOME"], "PATH": env["PATH"]},
                       check=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        verified(folder, name)


def verified(folder, name):
    path = folder / name
    require(path.resolve(strict=True) == path and path.stat().st_nlink == 1)
    with path.open("rb") as stream:
        require(hashlib.file_digest(stream, "sha256").hexdigest() == DOWNLOADS[name][1])
    return path


def tools(folder, root):
    """Unpack Gradle's libraries from the archive that was just checked."""
    with ZipFile(verified(folder, "gradle.zip")) as archive:
        archive.extractall(root, [name for name in archive.namelist() if name.startswith(GRADLE + "/lib/")])
    return root / GRADLE / "lib", verified(folder, "plugin.jar").read_bytes()


def merge(root, env, lib, plugin):
    (root / "Merge.java").write_text(DRIVER)
    (root / "plugin.jar").write_bytes(plugin)
    (root / "merged").mkdir()
    classpath = os.pathsep.join((str(lib / "*"), str(lib / "plugins/*"), "plugin.jar"))
    command = [Path(env["JAVA_HOME"]) / "bin/java", "-Xmx384m", "-XX:ActiveProcessorCount=2",
               "--add-opens=java.base/java.lang=ALL-UNNAMED", f"-Duser.home={root}",
               f"-Djava.io.tmpdir={root}", "-cp", classpath, "Merge.java"]
    result = subprocess.run(command, cwd=root, env={"HOME": str(root), "PATH": env["PATH"]},
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            timeout=90)
    require(result.returncode == 0)


def compare(work, env, output):
    """Leave the original inputs intact for the caller to discard after success."""
    try:
        require(output.parent == work and output.resolve(strict=True) == output)
        original = inventory(output / "inputs")
        expected = {name: read(output / name) for name in OUTPUTS}
        with tempfile.TemporaryDirectory(dir=work) as tmp:
            root = Path(tmp)
            dated = root / "dated"
            dated.mkdir()
            for name, data in original.items():
                (dated / name).write_bytes(data)
            merge(root, env, *tools(work / "androidx", root))
            require(original == inventory(dated) == inventory(output / "inputs"))
            require({p.name for p in (root / "merged").iterdir()} == OUTPUTS)
            for name, data in expected.items():
                require(read(output / name) == data == read(root / "merged" / name))
        return tuple(output / "inputs" / name for name in original)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        raise ValueError("AndroidX baseline merge comparison failed") from None
