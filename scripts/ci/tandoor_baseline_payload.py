"""Compare the nonMinifiedRelease app and profile generator before capture."""
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED

if __package__:
    from .tandoor_benchmark_native import inventory, MAX_BYTES
    from .tandoor_preview import APK_DEX_RE, parse_dex_bytes
else:
    from tandoor_benchmark_native import inventory, MAX_BYTES
    from tandoor_preview import APK_DEX_RE, parse_dex_bytes

PACKAGE = "com.meticulouscreations.homesafe."
APP = {PACKAGE + "MainActivity", PACKAGE + "weather.ui.WeatherAppKt"}
PRODUCER = {PACKAGE + "baselineprofile.BaselineProfileGenerator"}
MAX_DEX_BYTES = 128 * 1024 * 1024
MAX_TOTAL_DEX_BYTES = 256 * 1024 * 1024


def _classes(apk):
    if apk.is_symlink() or not apk.is_file() or apk.stat().st_size > MAX_BYTES:
        raise ValueError
    names = set()
    classes = set()
    indices = set()
    total = 0
    with ZipFile(apk) as archive:
        if len(archive.infolist()) > 65535:
            raise ValueError
        for entry in archive.infolist():
            name = entry.filename
            if (name != entry.orig_filename or name in names or "\\" in name or ":" in name
                    or not name.isprintable() or any(part in ("", ".", "..")
                                                     for part in name.removesuffix("/").split("/"))
                    or entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED) or entry.flag_bits & 1
                    or (entry.external_attr >> 16) & 0o170000 == 0o120000):
                raise ValueError
            names.add(name)
            if not name.endswith(".dex"):
                continue
            match = APK_DEX_RE.fullmatch(name)
            total += entry.file_size
            if (not match or not 0 < entry.file_size <= MAX_DEX_BYTES or total > MAX_TOTAL_DEX_BYTES
                    or len(indices) >= 64):
                raise ValueError
            indices.add(int(match.group(1) or 1))
            with archive.open(entry) as stream:
                data = stream.read(entry.file_size + 1)
            if len(data) != entry.file_size:
                raise ValueError
            defined = parse_dex_bytes(data, "profile")["classes"]
            del data
            if classes.intersection(defined):
                raise ValueError
            classes.update(defined)
    if not indices or indices != set(range(1, len(indices) + 1)):
        raise ValueError
    # D8 numbers synthetic classes independently in each build. Keep Kotlin
    # nested classes and anonymous objects in the comparison.
    return {name for name in classes if name.startswith(PACKAGE) and "$$ExternalSynthetic" not in name}


def compare(gradle_paths, native_paths):
    """Raise on mismatch. Never expose private archive entries, paths or classes."""
    stage = "pair"
    try:
        if set(gradle_paths) != {"apk", "testApk"} or set(native_paths) != set(gradle_paths):
            raise ValueError
        counts = {}
        for key, stage, required, disallowed in (("apk", "app", APP, PRODUCER),
                                                 ("testApk", "producer", PRODUCER, APP)):
            reference = _classes(gradle_paths[key])
            if (not required <= reference or reference & disallowed
                    or reference != _classes(native_paths[key])):
                raise ValueError
            counts[stage + "_classes"] = len(reference)
        stage = "native libraries"
        libraries = inventory(gradle_paths["apk"])
        if libraries != inventory(native_paths["apk"]):
            raise ValueError
        counts["native_libraries"] = len(libraries)
        return counts
    except Exception:
        raise ValueError(f"Invalid or mismatched profile payload ({stage})") from None
