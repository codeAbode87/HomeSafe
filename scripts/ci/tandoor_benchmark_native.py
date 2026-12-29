"""Validate and list an APK's native libraries without exposing its entries."""
import hashlib
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED


ABIS = {"arm64-v8a", "armeabi-v7a", "x86", "x86_64"}
MAX_BYTES = 512 * 1024 * 1024


def inventory(apk):
    if apk.is_symlink() or not apk.is_file() or apk.stat().st_size > MAX_BYTES:
        raise ValueError
    libraries = {}
    abis = set()
    names = set()
    total = 0
    with ZipFile(apk) as archive:
        for entry in archive.infolist():
            name = entry.filename
            if name != entry.orig_filename or name in names or len(names) >= 65535:
                raise ValueError
            names.add(name)
            if not name.endswith(".so"):
                continue
            folder, abi, library = name.split("/")
            total += entry.file_size
            if (folder != "lib" or abi not in ABIS or library == ".so" or "\\" in library
                    or entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                    or not entry.file_size or total > MAX_BYTES or len(libraries) >= 1024):
                raise ValueError
            abis.add(abi)
            digest = hashlib.sha256()
            size = 0
            with archive.open(entry) as stream:
                while chunk := stream.read(1024 * 1024):
                    size += len(chunk)
                    digest.update(chunk)
            if size != entry.file_size:
                raise ValueError
            libraries[name] = (entry.compress_type, size, digest.digest())
    if abis != ABIS:
        raise ValueError
    return libraries
