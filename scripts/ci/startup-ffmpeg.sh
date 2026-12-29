#!/usr/bin/env bash
# Print only the bin directory for go2rtc-testsrc.sh. Never install system packages.
set -euo pipefail
umask 077

usable() {
  python3 -I -B - "$1" <<'PY'
import re
import subprocess
import sys

def run(*args):
    return subprocess.run([sys.argv[1], "-hide_banner", *args], timeout=15, check=True,
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout

try:
    if not re.search(rb"^\s*E\s+rtsp\s", run("-muxers"), re.M):
        sys.exit(1)
    # Match the live camera profile, but stop at one encoded frame with no server.
    frame = run("-loglevel", "error", "-nostdin", "-re", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=15",
                "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency", "-profile:v", "baseline",
                "-pix_fmt", "yuv420p", "-g", "1", "-frames:v", "1", "-f", "h264", "-")
    if not frame:
        sys.exit(1)
except (OSError, subprocess.SubprocessError):
    sys.exit(1)
PY
}

if existing=$(type -P ffmpeg) && [[ "$existing" == /* && "$existing" != *$'\n'* ]] && usable "$existing"; then
  dirname "$existing"
  exit 0
fi

if [[ "$(uname -s)" != Linux || "$(uname -m)" != x86_64 ]]; then
  echo 'A working FFmpeg with libx264 and RTSP is required outside Linux x86_64.' >&2
  exit 1
fi
if [[ "${RUNNER_TEMP:-}" != /* || "$RUNNER_TEMP" == *:* || "$RUNNER_TEMP" == *$'\n'* ]]; then
  echo 'Expected an absolute RUNNER_TEMP for FFmpeg.' >&2
  exit 1
fi
dir=$(mktemp -d "$RUNNER_TEMP/startup-ffmpeg.XXXXXXXX")
trap 'rm -rf -- "$dir"' EXIT
# Pin the manylinux2014 x86_64 wheel from https://pypi.org/pypi/imageio-ffmpeg/0.6.0/json.
url=https://files.pythonhosted.org/packages/a0/2d/43c8522a2038e9d0e7dbdf3a61195ecc31ca576fb1527a528c877e87d973/imageio_ffmpeg-0.6.0-py3-none-manylinux2014_x86_64.whl
sha256=c7e46fcec401dd990405049d2e2f475e2b397779df2519b544b8aab515195282
echo 'Fetching the pinned job-local FFmpeg binary.' >&2
curl -q -fsS --proto '=https' --connect-timeout 10 --max-time 60 --retry 2 --retry-max-time 120 \
  --max-filesize 33554432 -o "$dir/ffmpeg.whl" "$url"
python3 -I -B - "$dir" "$sha256" <<'PY'
import hashlib
from pathlib import Path
import shutil
import sys
import zipfile

root = Path(sys.argv[1])
with (root / "ffmpeg.whl").open("rb") as wheel:
    if hashlib.file_digest(wheel, "sha256").hexdigest() != sys.argv[2]:
        sys.exit("FFmpeg wheel checksum mismatch")
    with zipfile.ZipFile(wheel) as archive:
        member = "imageio_ffmpeg/binaries/ffmpeg-linux-x86_64-v7.0.2"
        if archive.namelist().count(member) != 1:
            sys.exit("Unexpected FFmpeg wheel layout")
        with archive.open(member) as src, (root / "ffmpeg").open("xb") as dst:
            shutil.copyfileobj(src, dst)
PY
rm -- "$dir/ffmpeg.whl"
chmod 700 "$dir/ffmpeg"
if ! usable "$dir/ffmpeg"; then
  echo 'FFmpeg failed the H.264 and RTSP check.' >&2
  exit 1
fi
printf '%s\n' "$dir"
trap - EXIT
