"""Validate the locked server build before handing its ordered classpath to Java."""
import json
import os
from pathlib import Path
import sys
from zipfile import ZipFile


def classpath(stream):
    raw = stream.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise ValueError("oversized build report")
    report = json.loads(raw)
    entries = report["runtimeClasspath"]
    jar = Path.cwd() / ".tandoor/main/fake-frigate/fake-frigate.jar"
    store = Path(os.environ["TANDOOR_STORE"]).resolve() / "files"
    gradle = Path(os.environ["GRADLE_USER_HOME"]).resolve() / "caches/modules-2/files-2.1"
    if (report["ok"] is not True or report["module"] != ":fake-frigate"
            or not isinstance(entries, list) or len(entries) < 2
            or report["jar"] != entries[0] or entries[0] != str(jar)):
        raise ValueError("unexpected server artifact")
    for index, entry in enumerate(entries):
        path = Path(entry)
        if (not path.is_absolute() or str(path.resolve(strict=True)) != entry
                or not path.is_file() or path.suffix != ".jar" or not entry.isprintable()
                or os.pathsep in entry
                or (index and not path.is_relative_to(store) and not path.is_relative_to(gradle))):
            raise ValueError("invalid runtime JAR")
    # The startup gate doesn't necessarily request a recorded clip.
    clip = "fake-frigate/two-seconds.mp4"
    source = Path("fake-frigate/src/main/resources") / clip
    with ZipFile(jar) as archive:
        main = archive.getinfo("com/meticulouscreations/homesafe/fakefrigate/MainKt.class")
        size = source.stat().st_size
        if (not main.file_size or not size or archive.getinfo(clip).file_size != size
                or archive.read(clip) != source.read_bytes()):
            raise ValueError("incomplete server JAR")
    return os.pathsep.join(entries)


if __name__ == "__main__":
    print(classpath(sys.stdin.buffer))
