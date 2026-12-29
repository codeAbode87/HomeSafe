"""Draw the UI previews from Tandoor's build, with the renderer Gradle's screenshot suite uses.

    python3 scripts/ci/tandoor_previews.py list
    python3 scripts/ci/tandoor_previews.py draw OUT_DIR [--only WORDS] [--renderer DIR]

Run it in the checkout whose previews to draw. `tandoor` must be on PATH, and JAVA_HOME and
ANDROID_HOME set. It builds the locked debug app, writes the renderer's input file from the build's
classes, resources and locked libraries, and has tools/preview-server draw each @Preview into
OUT_DIR as Module_Function_The preview's name.png. The renderer's own jars are the ones pinned by checksum in
config/ui-previews-renderer.txt, kept in --renderer DIR. No Gradle anywhere. See docs/ui-previews.md.

It exits non-zero when a preview couldn't be drawn, after drawing the others.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import urllib.error
import urllib.parse
import urllib.request
from zipfile import ZipFile

# This script's own checkout, which may draw another one (the merge base).
TOOLS = Path(__file__).resolve().parents[2]
REPOSITORIES = {"google": "https://dl.google.com/dl/android/maven2/", "central": "https://repo.maven.apache.org/maven2/"}
APP = "androidApp"


class PreviewError(Exception):
    pass


# --- The catalogue: every @Preview in the sources. The rules are :androidApp:generatePreviewTests's.

ANNOTATION = re.compile(r"^[ \t]*@Preview\b(?![\w.])", re.M)
FUNCTION = re.compile(r"^(?:(?:private|internal|public)\s+)?fun\s+(\w+)\s*\(", re.M)
CONSTANT = re.compile(r"^\s*(?:private |internal )?const val (\w+)(?:\s*:\s*\w+)?\s*=\s*([^\n]+?)\s*$", re.M)


def scan(text, start):
    """The characters from start on, with their index, the bracket depth before each and whether a string holds it."""
    depth, quoted, i = 0, False, start
    while i < len(text):
        c = text[i]
        if quoted and c == "\\":
            yield i, c, depth, True
            yield i + 1, text[i + 1:i + 2], depth, True
            i += 2
            continue
        if c == '"':
            quoted = not quoted
        yield i, c, depth, quoted
        if not quoted:
            depth += (c == "(") - (c == ")")
        i += 1


def closing(text, start):
    for i, c, depth, quoted in scan(text, start):
        if c == ")" and not quoted and depth == 1:
            return i
    return None


def split_arguments(text):
    parts, last = [], 0
    for i, c, depth, quoted in scan(text, 0):
        if c == "," and not quoted and depth == 0:
            parts.append(text[last:i])
            last = i + 1
    return [part.strip() for part in [*parts, text[last:]] if part.strip()]


def plain(raw, constants, path):
    """A literal, or a const val of the same file, as the renderer's parameters hold it: 1.5f is 1.5."""
    seen = set()
    while raw in constants and raw not in seen:
        seen.add(raw)
        raw = constants[raw]
    if raw.startswith('"'):
        return raw.removeprefix('"').removesuffix('"').replace('\\"', '"').replace("\\\\", "\\")
    if not re.match(r"-|\d|true$|false$", raw):
        raise PreviewError(f"{path}: @Preview argument '{raw}' isn't a literal or a const val of the same file")
    if raw.startswith("0x"):
        return raw.removesuffix("L")
    return raw[:-1] if raw[-1] in "fFL" else raw


def previews_in(text, module, path):
    if "@Preview" not in text:
        return []
    package = re.search(r"^package\s+([\w.]+)", text, re.M)
    jvm_name = re.search(r'@file:JvmName\("(\w+)"\)', text)
    cls = jvm_name[1] if jvm_name else path.name.removesuffix(".kt").replace(".", "_") + "Kt"
    if package:
        cls = f"{package[1]}.{cls}"
    constants = dict(CONSTANT.findall(text))
    found, pending, at = [], [], 0
    while annotation := ANNOTATION.search(text, at):
        at = annotation.end()
        arguments = {}
        if text[at:at + 1] == "(":
            end = closing(text, at)
            if end is None:
                raise PreviewError(f"{path}: unclosed @Preview(")
            for argument in split_arguments(text[at + 1:end]):
                key, _, raw = (part.strip() for part in argument.partition("="))
                if not key or not raw:
                    raise PreviewError(f"{path}: can't read @Preview argument '{argument}' (write it as name = value)")
                arguments[key] = plain(raw, constants, path)
            at = end + 1
        pending.append(arguments)
        function = FUNCTION.search(text, at)
        if not function:
            raise PreviewError(f"{path}: @Preview with no function after it")
        between = text[at:function.start()]
        if ANNOTATION.search(between):
            continue
        if "{" in between or "=" in between:
            line = text.count("\n", 0, function.start()) + 1
            raise PreviewError(f"{path}: the @Preview before line {line} isn't on a top-level function")
        found += [dict(module=module, cls=cls, function=function[1], arguments=arguments) for arguments in pending]
        pending, at = [], function.end()
    return found


def catalogue(root):
    found = []
    modules = [root / "shared", root / "app", *sorted((root / "features").iterdir())]
    files = [path for module in modules for source in ("commonMain", "androidMain")
             for path in (module / "src" / source / "kotlin").rglob("*.kt")]
    for path in sorted(files, key=str):
        module = path.relative_to(root).as_posix().split("/src/")[0].rsplit("/", 1)[-1]
        found += previews_in(path.read_text(), module, path)
    return found


def catalogue_text(found):
    """tools/preview-server's format: tabs between the fields, U+001F between the arguments."""
    return "".join("\t".join((p["module"], p["cls"], p["function"], p["arguments"].get("name", ""),
                              "\x1f".join(f"{k}={v}" for k, v in p["arguments"].items()))) + "\n" for p in found)


def image_names(found):
    """What tools/preview-server calls each preview's image, and what the gallery does: its name is in it."""
    names, seen = {}, {}
    for preview in found:
        base = f"{preview['module']}_{preview['function']}"
        seen[base] = seen.get(base, 0) + 1
        drawn = base if seen[base] == 1 else f"{base}_{seen[base]}"
        name = preview["arguments"].get("name", "").replace("/", "-")
        names[drawn] = drawn[0].upper() + drawn[1:] + (f"_{name}" if name else "")
    return names


# --- The renderer's inputs.

def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def renderer_jars(pins, folder):
    """Google's renderer and Layoutlib, downloaded once and checked against their pins every time."""
    folder.mkdir(parents=True, exist_ok=True)
    jars = []
    for line in pins.read_text().splitlines():
        if line.startswith("#"):
            continue
        repository, coordinate, expected = line.split()
        group, artifact, version = coordinate.split(":")
        name = f"{artifact}-{version}.jar"
        jar = folder / name
        if not jar.is_file() or digest(jar) != expected:
            url = f"{REPOSITORIES[repository]}{group.replace('.', '/')}/{artifact}/{version}/{name}"
            part = folder / (name + ".part")
            subprocess.run(["curl", "--fail", "--silent", "--show-error", "--location", "--retry", "3", "--proto", "=https",
                            "--output", part, url], check=True)
            if digest(part) != expected:
                raise PreviewError(f"{url} isn't the pinned file")
            part.replace(jar)
        jars.append(jar)
    return jars


def runtime(lock):
    """The debug app's modules, and its libraries as (coordinate, file name, sha256), each in class path order."""
    lines = lock.splitlines()
    try:
        start = lines.index(f"[runtime :{APP} debug]") + 1
    except ValueError:
        raise PreviewError("tandoor.lock has no debug runtime for the app") from None
    entries = []
    for line in lines[start:]:
        if not line or line.startswith("["):
            break
        entries.append(line)
    files = {}
    for line in lines:
        if line.startswith("library "):
            _, coordinate, name, sha, *_ = line.split()
            files[coordinate] = (coordinate, name, sha)
    missing = [entry for entry in entries if not entry.startswith(":") and entry not in files]
    if missing or not entries:
        raise PreviewError(f"tandoor.lock doesn't say where {missing[:3] or 'anything'} comes from")
    return [e[1:] for e in entries if e.startswith(":")], [files[e] for e in entries if not e.startswith(":")]


def library_file(coordinate, name, sha, store):
    """Where Tandoor has a locked library: its store, or Gradle's downloads when the machine has them."""
    file = store / "files" / sha / name
    if file.is_file():
        return file
    gradle = Path(os.environ.get("GRADLE_USER_HOME") or Path.home() / ".gradle") / "caches/modules-2/files-2.1"
    for file in gradle.joinpath(*coordinate.split(":")).glob("*/*"):
        if file.suffix == Path(name).suffix and digest(file) == sha:
            return file
    raise PreviewError(f"{coordinate} isn't in Tandoor's store {store}")


def library_jars(libraries, store, work):
    """The libraries' class jars, out of their AARs where they are AARs."""
    jars = []
    for coordinate, name, sha in libraries:
        file = library_file(coordinate, name, sha, store)
        if name.endswith(".jar"):
            jars.append(file)
        elif name.endswith(".aar"):
            out = work / sha
            out.mkdir()
            with ZipFile(file) as aar:
                for entry in aar.namelist():
                    if entry == "classes.jar" or re.fullmatch(r"libs/[^/]+\.jar", entry):
                        jar = out / entry.replace("/", "-")
                        jar.write_bytes(aar.read(entry))
                        jars.append(jar)
        else:
            raise PreviewError(f"Unexpected library {name}")
    return jars


def project_classes(out, modules):
    app = out / APP
    folders = [app / "R-all.jar", app / "kotlin", app / "javac"]
    for module in modules:
        folders += [out / module / "kotlin", out / module / "javac"]
    classes = [path for path in folders if path.exists()]
    if len(classes) < 2 + len(modules):
        raise PreviewError("Tandoor's build left no classes for some modules")
    return classes


def properties(values):
    escape = lambda text: str(text).replace("\\", "\\\\").replace(":", "\\:").replace("=", "\\=")
    return "".join(f"{key}={escape(':'.join(map(str, v)) if isinstance(v, list) else v)}\n" for key, v in values.items())


def engine_inputs(apk, package, classes, jars, layoutlib, data, resources, fonts):
    key = "com.android.agp.test."
    everything = [*classes, *jars]
    return {
        key + "LAYOUTLIB_CLASSPATH": layoutlib, key + "LAYOUTLIB_DATA_DIR": data, key + "SDK_FONTS_DIR": fonts,
        key + "RESOURCES_AP_ARCHIVE": apk, key + "ANDROID_RES_DIRS": resources, key + "R_CLASS_JARS": [classes[0]],
        key + "MAIN_CLASSES": classes, key + "MAIN_CLASSPATH": everything,
        key + "TEST_CLASSES": classes, key + "TEST_CLASSPATH": everything,
        "com.android.junit.engine.tested.application.id": package,
    }


def draw(root, out, words, renderer):
    java = Path(os.environ["JAVA_HOME"]) / "bin/java"
    sdk = Path(os.environ["ANDROID_HOME"])
    store = Path(os.environ.get("TANDOOR_STORE") or Path.home() / ".cache/tandoor")
    lock = root / "tandoor.lock"
    before = digest(lock) if lock.is_file() else None
    built = subprocess.run(["tandoor", "build", f":{APP}", "--variant", "debug", "--locked", "--once", "--json"],
                           cwd=root, stdout=subprocess.PIPE, text=True)
    report = json.loads(built.stdout) if built.stdout.strip() else {}
    if built.returncode or report.get("ok") is not True:
        raise PreviewError("Tandoor's debug build failed:\n" + json.dumps(report.get("errors") or report.get("broken") or [], indent=2))
    if before is None or digest(lock) != before:
        raise PreviewError("tandoor.lock changed during the build")
    apk = Path(report["apk"])
    found = catalogue(root)
    modules, libraries = runtime(lock.read_text())
    layoutlib = renderer_jars(TOOLS / "config/ui-previews-renderer.txt", renderer)
    package = subprocess.check_output([sdk / "build-tools/36.0.0/aapt2", "dump", "packagename", apk], text=True).strip()
    with TemporaryDirectory(prefix="tandoor-previews.") as temp:
        work = Path(temp).resolve()
        data = work / "layoutlib"
        native, = [jar for jar in layoutlib if jar.name.startswith("layoutlib-runtime-")]
        with ZipFile(native) as archive:
            archive.extractall(data)
        framework, = [jar for jar in layoutlib if jar.name.startswith("layoutlib-resources-")]
        shutil.copyfile(framework, data / "data/framework_res.jar")
        (work / "aar").mkdir()
        inputs = engine_inputs(apk, package, project_classes(apk.parents[1], modules),
                               library_jars(libraries, store, work / "aar"), layoutlib, data, [], sdk / "fonts")
        (work / "inputs").write_text(properties(inputs))
        (work / "previews.tsv").write_text(catalogue_text(found))
        with (work / "server.log").open("wb") as log:
            server = subprocess.Popen(
                [java, "-Xmx3g", "-Djava.awt.headless=true", "-Dlayoutlib.thread.timeout=60000", f"-Dpreview.root={root}",
                 f"-Dpreview.catalogue={work / 'previews.tsv'}", f"-Dpreview.portFile={work / 'port'}",
                 "-cp", ":".join(map(str, layoutlib)), TOOLS / "tools/preview-server/PreviewServer.java"],
                cwd=work, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                env=dict(os.environ, **{"com.android.junit.engine.input.parameters": str(work / "inputs")}))
        try:
            deadline = time.monotonic() + 180
            while not (work / "port").is_file() or not (work / "port").read_text():
                if server.poll() is not None or time.monotonic() > deadline:
                    raise PreviewError("The renderer didn't start:\n" + (work / "server.log").read_text(errors="replace")[-4000:])
                time.sleep(0.2)
            drawn = work / "drawn"
            query = urllib.parse.urlencode({"only": words or "*", "out": str(drawn)})
            url = f"http://127.0.0.1:{(work / 'port').read_text()}/render?{query}"
            try:
                with urllib.request.urlopen(url, timeout=2400) as response:
                    log, ok = response.read().decode(), True
            except urllib.error.HTTPError as error:
                log, ok = error.read().decode(), False
        finally:
            server.kill()
            server.wait()
        out.mkdir(parents=True, exist_ok=True)
        for name, shown in image_names(found).items():
            if (drawn / f"{name}.png").is_file():
                shutil.move(drawn / f"{name}.png", out / f"{shown}.png")
                log = log.replace(f"{drawn / name}.png\n", f"{shown}.png\n")
        if not ok and "\nerror " not in "\n" + log:
            log += "\nThe renderer's log:\n" + (work / "server.log").read_text(errors="replace")[-6000:]
    print(log, end="")
    return ok


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list")
    drawing = commands.add_parser("draw")
    drawing.add_argument("out", type=Path)
    drawing.add_argument("--only", default="")
    drawing.add_argument("--renderer", type=Path, default=Path.home() / ".cache/homesafe-previews")
    args = parser.parse_args(argv)
    root = Path.cwd().resolve()
    try:
        if args.command == "list":
            for preview in catalogue(root):
                print(preview["module"], preview["function"], preview["arguments"].get("name", ""), sep="\t")
            return 0
        return 0 if draw(root, args.out.absolute(), args.only, args.renderer.absolute()) else 1
    except PreviewError as error:
        print(f"::error::{error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
