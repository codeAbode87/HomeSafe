#!/usr/bin/env bash
# Starts a go2rtc on this machine that serves ffmpeg test patterns under the fake Frigate's stream
# names, so an app on apksim signed in to the fake (at localhost) gets real live video instead of a
# failed join. The fake Frigate deliberately has no go2rtc of its own.
#
#   scripts/ci/go2rtc-testsrc.sh <log-dir> [stream ...]
#
# Streams default to the fake household's cameras (FakeFrigateState.household()): front_door,
# back_yard, and driveway with its separate driveway_sub grid stream. Needs ffmpeg with libx264.
# The API listens on 1984 and WebRTC on 127.0.0.1:8555, which is where an app on apksim reaches this
# machine too. Exits non-zero unless /api/streams lists every stream.
#
# The video arrives over HLS: apksim's Linux image has no H.264 decoder for WebRTC, so go2rtc
# refuses the app's offer ("codecs not matched") and the app goes on with the HLS it started beside
# it. On a Mac apksim decodes it and WebRTC wins.
#
# Every stream is kept running (preload) with nothing but keyframes. Joined cold instead, a refused
# WebRTC offer stopped the ffmpeg the HLS join had just started, and half the runs got their picture
# five seconds later, from the player's next try; and a keyframe a second made each join wait for
# the next one. So the cold-launch gate times the app's join, not ffmpeg's start.
#
# Run again with the same log dir, it stops the go2rtc it started there and starts a new one.
set -euo pipefail

# The release baseline-profile.yml pins too; its linux_amd64 asset's checksum is verified below.
GO2RTC_VERSION=1.9.14
GO2RTC_SHA256=32d616af226bd731678ffde328b94cfb94e30339bfefc469cfb76323144615a6
LOG_DIR=${1:?log dir}
shift
STREAMS=("$@")
[ ${#STREAMS[@]} -gt 0 ] || STREAMS=(front_door back_yard driveway driveway_sub)

mkdir -p "$LOG_DIR"
# GO2RTC_BIN runs a go2rtc already on this machine instead (a Mac rehearsing the CI job, say).
BIN=${GO2RTC_BIN:-$LOG_DIR/go2rtc}
if [ ! -x "$BIN" ]; then
  curl -fsSL -o "$BIN" "https://github.com/AlexxIT/go2rtc/releases/download/v${GO2RTC_VERSION}/go2rtc_linux_amd64"
  echo "$GO2RTC_SHA256  $BIN" | sha256sum --check --quiet || { echo "::error::go2rtc download failed its checksum"; rm -f "$BIN"; exit 1; }
  chmod +x "$BIN"
fi

# Baseline H.264, so every decoder takes it. TCP because it is all go2rtc's RTSP server takes: ffmpeg
# offers UDP first, is refused (461), and now and then gives up there.
SOURCE='exec:ffmpeg -hide_banner -loglevel error -re -f lavfi -i testsrc2=size=640x360:rate=15 -c:v libx264 -preset ultrafast -tune zerolatency -profile:v baseline -pix_fmt yuv420p -g 1 -rtsp_transport tcp -f rtsp {output}'
{
  echo 'api: { listen: ":1984" }'
  echo 'rtsp: { listen: ":8554" }'
  # Loopback, not ":8555": for a bare port go2rtc binds UDP on the non-loopback interfaces only.
  echo 'webrtc: { listen: "127.0.0.1:8555", candidates: ["127.0.0.1:8555"], ice_servers: [] }'
  echo 'streams:'
  for s in "${STREAMS[@]}"; do echo "  $s: \"$SOURCE\""; done
  echo 'preload:'
  for s in "${STREAMS[@]}"; do echo "  $s: video"; done
} > "$LOG_DIR/go2rtc.yaml"

# The one this script started here before, and the ffmpegs it was running. Waited for, so its
# ports are free for the next; an ffmpeg left behind would only lose its connection and exit.
PID_FILE=$LOG_DIR/go2rtc.pid
if [ -f "$PID_FILE" ]; then
  OLD=$(cat "$PID_FILE")
  if kill -0 "$OLD" 2>/dev/null; then
    pkill -P "$OLD" 2>/dev/null || true
    kill "$OLD" 2>/dev/null || true
    for _ in $(seq 1 50); do
      kill -0 "$OLD" 2>/dev/null || break
      sleep 0.1
    done
    if kill -0 "$OLD" 2>/dev/null; then
      kill -9 "$OLD" 2>/dev/null || true
      sleep 0.2
    fi
  fi
  rm -f "$PID_FILE"
fi

# Appended, so the log in the job's artifact is every go2rtc of the run and not just the last.
nohup "$BIN" -config "$LOG_DIR/go2rtc.yaml" >> "$LOG_DIR/go2rtc.log" 2>&1 &
echo $! > "$PID_FILE"
for _ in $(seq 1 150); do
  if LISTED=$(curl -sf http://127.0.0.1:1984/api/streams); then
    for s in "${STREAMS[@]}"; do
      python3 -c 'import json,sys; sys.exit(0 if sys.argv[1] in json.load(sys.stdin) else 1)' "$s" <<<"$LISTED" \
        || { echo "::error::go2rtc is up but does not list $s"; cat "$LOG_DIR/go2rtc.log"; exit 1; }
    done
    echo "go2rtc serving: ${STREAMS[*]}"
    exit 0
  fi
  sleep 0.2
done
echo "::error::go2rtc did not start"; cat "$LOG_DIR/go2rtc.log"; exit 1
