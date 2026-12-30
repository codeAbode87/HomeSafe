"""Name a saved benchmarkRelease APK after everything it is built from, and say why there is none for a base.

    tandoor_startup_key.py --head SHA [--base SHA]          head-key= and base-key= for the Actions cache
    tandoor_startup_key.py --explain KEY --newest KEY       why KEY isn't saved, from the newest one main saved

It needs JAVA_HOME, ENGINE_SHA, SDK_PACKAGES and IMAGE. The key ends in a digest of all parts in full. The short digests
before it only serve the explanation. What can't be judged has an empty key and is built.
"""
import argparse
import hashlib
import os
from pathlib import Path
import platform
import re
import sys

if __package__:
    from .tandoor_startup_inputs import fingerprint
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        from tandoor_startup_inputs import fingerprint
    finally:
        sys.path.pop(0)


PREFIX = "startup-apk-v3-"
# What decides how an APK is built and checked. tandoor_startup.py only chooses which ones to build.
BUILDER = ("tandoor_startup_build.py", "tandoor_startup_inputs.py", "tandoor_benchmark_native.py")
PARTS = {
    "source": "the app's sources differ. main may still be building this base, or the base isn't a commit of main",
    "engine": "another Tandoor engine",
    "builder": "other build scripts",
    "jdk": "another JDK",
    "sdk": "other Android SDK packages",
    "runner": "another runner image",
}


def digest(*values):
    return hashlib.sha256("\0".join(values).encode()).hexdigest()


def parts(root, commit, env):
    """A digest for each of PARTS, or None when one can't be told."""
    source = fingerprint(root, commit)
    try:
        runner = platform.system(), platform.machine(), env["IMAGE"]
        if source is None or not all((*runner, env["SDK_PACKAGES"])) or not re.fullmatch("[0-9a-f]{40}", env["ENGINE_SHA"]):
            return None
        jdk = (Path(env["JAVA_HOME"]) / "release").read_bytes()
        scripts = [Path(__file__).resolve().with_name(name).read_bytes() for name in BUILDER]
    except (KeyError, OSError):
        return None
    return {"source": source, "engine": digest(env["ENGINE_SHA"]), "jdk": hashlib.sha256(jdk).hexdigest(),
            "builder": digest(*(hashlib.sha256(script).hexdigest() for script in scripts)),
            "sdk": digest(env["SDK_PACKAGES"]), "runner": digest(*runner)}


def key(root, commit, env):
    found = parts(root, commit, env)
    if found is None:
        return ""
    return PREFIX + "-".join([*(found[name][:12] for name in PARTS), digest(*(found[name] for name in PARTS))])


def explain(wanted, newest):
    if not wanted:
        return ("It can't be identified: its checkout has a link, a submodule, a module in an ignored folder or a constant "
                "read from Git, or a tool is missing.")
    if newest == wanted:
        return "main saved it just after this job looked."
    pattern = re.escape(PREFIX) + "-".join(["([0-9a-f]{12})"] * len(PARTS)) + "-[0-9a-f]{64}"
    mine, saved = re.fullmatch(pattern, wanted), re.fullmatch(pattern, newest)
    if not mine or not saved:
        return "main has saved none that GitHub still keeps."
    other = [words for words, one, two in zip(PARTS.values(), mine.groups(), saved.groups(), strict=True) if one != two]
    return "Compared with the newest one main saved: " + "; ".join(other or ["another part of the key"]) + "."


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base")
    parser.add_argument("--head")
    parser.add_argument("--explain")
    parser.add_argument("--newest", default="")
    args = parser.parse_args(argv)
    if args.explain is not None:
        print("main has no saved APK for the base. " + explain(args.explain, args.newest))
        return
    for side in ("base", "head"):
        if commit := getattr(args, side):
            print(f"{side}-key={key(Path.cwd(), commit, os.environ)}")


if __name__ == "__main__":
    main()
