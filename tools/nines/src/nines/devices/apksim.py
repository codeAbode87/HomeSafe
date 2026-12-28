"""The executor for apksim (github.com/aglose/apksim): one `apksim --headless --control auto` process per device,
driven over its control port, which answers one reply line to every command line.

The app ending is read from the instance's own log: apksim writes `FATAL EXCEPTION` for an uncaught exception and
`[apksim] exit N: reason` when the process finishes, and the control connection closes either way.
"""
from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
import tempfile
import time

from ..device import Device, DeviceError, DeviceGone, Unsupported
from ..tree import Screen, parse_apksim_tree

# How often the launch looks for the control port, the connection and the first frame.
LAUNCH_POLL_S = 0.05

# Replies that mean the command did not work (the app keeps running); apksim's own scripts test the same prefixes.
FAILED_REPLIES = ("error", "unknown", "usage", "not found", "no activity", "no window", "no picker")

# Each perturbation as (the commands that make it, the commands that undo it). `{}` in an undo is the value the
# device held before: a scene may already have set the appearance, the locale or the network on its own.
_ROTATE = ("rotate", "portrait")
_PERTURBATIONS = {
    "rotate": (["rotate landscape"], ["rotate {}"]),
    "recreate": (["recreate"], []),
    "process-death": (["process-death"], []),
    "background": (["home", "sleep 0.3", "resume"], []),  # a screen that animates for ever cannot `settle`
    "dark": (["appearance dark"], ["appearance {}"]),
    "fontscale": (["fontscale 1.5"], ["fontscale {}"]),
    "rtl": (["locale ar-EG"], ["locale {}"]),
    "offline": (["network offline"], ["network {}"]),
}
_UNDO_AXIS = {"rotate": "rotate", "dark": "appearance", "fontscale": "fontscale", "rtl": "locale", "offline": "network"}
_AXIS_DEFAULT = {"rotate": "portrait", "appearance": "light", "fontscale": "1.0", "locale": "en-US",
                 "network": "online"}


class ApksimDevice(Device):
    name = "apksim"
    perturbations = frozenset(_PERTURBATIONS)

    def __init__(self, launcher: str = "apksim", headless: bool = True, startup_timeout_s: float = 180,
                 command_timeout_s: float = 120, animations: bool = False):
        """animations=False sets `animscale 0` once the app is up: transitions finish on their own, so a read right
        after an input is of the screen it led to, which is what UI tests of the app do on a device too."""
        self.launcher, self.headless = launcher, headless
        self.startup_timeout_s, self.command_timeout_s, self.animations = startup_timeout_s, command_timeout_s, animations
        self._proc: subprocess.Popen | None = None
        self._sock: socket.socket | None = None
        self._file = None
        self._ended: DeviceGone | None = None
        self._log_path = ""
        self._log_pos = 0
        self._stage: str | None = None
        self._axes: dict[str, str] = {}  # what the scene set through command(): perturbations restore to it

    # ---- lifecycle
    def launch(self, apk: str, options: list[str], fresh: bool, log_path: str) -> None:
        self.close()
        self._ended, self._log_path, self._log_pos, self._axes = None, os.path.abspath(log_path), 0, {}
        os.makedirs(os.path.dirname(self._log_path), exist_ok=True)
        cmd = [self.launcher] + (["--headless"] if self.headless else []) + (["--fresh"] if fresh else []) + \
              ["--control", "auto"] + list(options) + [apk]
        with open(self._log_path, "w") as log:
            try:
                self._proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                              env=dict(os.environ, APKSIM_LOGCAT="1"), start_new_session=True)
            except OSError as e:
                raise DeviceError(f"cannot start {self.launcher}: {e}") from None
        try:
            self._connect()
            self._expect("ping", "pong")
            deadline = time.monotonic() + self.startup_timeout_s
            # The first frame, not a settled screen: an app that animates for ever never settles.
            while not re.search(r"frames=[1-9]", self._send("stats")):
                if time.monotonic() > deadline:
                    raise DeviceError(f"drew no frame within {self.startup_timeout_s:g} s (see {self._log_path})")
                time.sleep(LAUNCH_POLL_S)
            if not self.animations:
                self._send("animscale 0")
        except BaseException:
            self.close()
            raise
        self._stage = tempfile.mkdtemp(prefix="nines-apksim-")

    def _connect(self) -> None:
        deadline = time.monotonic() + self.startup_timeout_s
        port = None
        while port is None:
            if self._proc.poll() is not None:
                raise DeviceError(f"{self.launcher} exited with status {self._proc.returncode} before its control "
                                  f"port was up: {self._log_tail()}")
            if time.monotonic() > deadline:
                raise DeviceError(f"no control port within {self.startup_timeout_s:g} s (see {self._log_path})")
            m = re.search(r"\[apksim\] control port (\d+)", self._read_log())
            port = int(m[1]) if m else None
            if port is None:
                time.sleep(LAUNCH_POLL_S)
        while True:
            try:
                self._sock = socket.create_connection(("127.0.0.1", port), timeout=2)
                self._sock.settimeout(self.command_timeout_s)
                self._file = self._sock.makefile("rw", encoding="utf-8", newline="\n")
                return
            except OSError:
                if self._proc.poll() is not None or time.monotonic() > deadline:
                    raise DeviceError(f"the control port {port} does not answer (see {self._log_path})") from None
                time.sleep(LAUNCH_POLL_S)

    def close(self) -> None:
        proc, self._proc = self._proc, None
        if proc is not None:
            if self._file is not None and proc.poll() is None:
                try:
                    self._file.write("quit\n")
                    self._file.flush()
                    self._file.readline()
                except (OSError, ValueError):
                    pass
            for stop in (None, proc.terminate, proc.kill):
                if stop:
                    stop()
                try:
                    proc.wait(timeout=30 if stop is None else 10)
                    break
                except subprocess.TimeoutExpired:
                    continue
        for f in (self._file, self._sock):
            try:
                if f:
                    f.close()
            except OSError:
                pass
        self._file = self._sock = None
        if self._ended is None and proc is not None:
            self._ended = DeviceGone("exit", "closed")
        if self._stage:
            shutil.rmtree(self._stage, ignore_errors=True)
            self._stage = None

    # ---- the control channel
    def _send(self, cmd: str) -> str:
        if self._ended:
            raise self._ended
        if self._file is None:
            raise DeviceError("the device is not launched")
        try:
            self._file.write(cmd + "\n")
            self._file.flush()
            raw = self._file.readline()
        except (OSError, ValueError):
            raw = ""
        if raw == "":  # end of stream: a quiet reply is a bare newline, so only the connection closing reads empty
            raise self._end(cmd)
        reply = raw.rstrip("\r\n")
        if reply.startswith("error: app crashed"):  # the command ran app code that threw: the process is ending
            raise self._end(cmd)
        return reply

    def _expect(self, cmd: str, want: str | None = None) -> str:
        reply = self._send(cmd)
        if want is not None and reply != want or want is None and reply.startswith(FAILED_REPLIES):
            raise DeviceError(f"{cmd!r}: {reply}")
        return reply

    def _end(self, cmd: str) -> DeviceGone:
        """Reads why the instance ended, from its log and its exit status."""
        proc = self._proc
        if proc is not None:
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        text = self._read_log()
        m = re.findall(r"\[apksim\] exit (\d+): ([^\n]*)", text)
        if "FATAL EXCEPTION" in text:
            i = text.index("FATAL EXCEPTION")
            lines = text[max(0, text.rfind("\n", 0, i)):].splitlines()
            g = DeviceGone("crash", "FATAL EXCEPTION " + "\n".join(lines[1:12]).strip()[:1500])
        elif m:
            g = DeviceGone("exit", m[-1][1])
        else:
            g = DeviceGone("died", f"the instance ended with status {proc.returncode if proc else '?'} after {cmd!r}")
        self._ended = g
        return g

    def _read_log(self) -> str:
        try:
            with open(self._log_path, errors="replace") as f:
                return f.read()
        except OSError:
            return ""

    def _log_tail(self) -> str:
        return self._read_log()[-500:].strip()

    # ---- reading
    def screen(self) -> Screen:
        try:
            act = self._send("activity")
            if act in ("none", ""):
                return Screen("")
            return Screen(act, parse_apksim_tree(self._send("nodes tree")))
        except DeviceGone as g:
            if g.kind == "exit":
                return Screen("")
            raise

    def settle(self, max_ms: int = 1500) -> bool:
        return self._send(f"settle {int(max_ms)} 100").startswith("settled")

    # ---- input
    def tap(self, x: int, y: int) -> None:
        self._expect(f"tap {x} {y}")

    def long_tap(self, x: int, y: int, ms: int = 600) -> None:
        # The control protocol has no long press: a drag that does not move is one (down, held, up), as long as it is
        # held past the platform's long-press timeout (400 ms on Android).
        self._expect(f"drag {x} {y} {x} {y} {max(int(ms), 800)}")

    def swipe(self, x1: int, y1: int, x2: int, y2: int, ms: int = 300) -> None:
        self._expect(f"drag {x1} {y1} {x2} {y2} {ms}")  # `swipe` flings; `drag` moves exactly as far as asked

    def type_text(self, text: str) -> None:
        if "\n" in text or "\r" in text:
            raise DeviceError("a line break cannot be typed through the control channel; press ENTER")
        self._expect(f"type {text}")

    def key(self, name: str) -> None:
        self._expect(f"key {name}")

    def back(self) -> None:
        self._expect("back")

    def open_url(self, url: str) -> None:
        self._expect(f"open {url}")

    def command(self, raw: str) -> str:
        reply = self._expect(raw)
        verb, _, arg = raw.partition(" ")
        if verb in ("appearance", "locale", "fontscale", "rotate", "network") and arg.strip():
            self._axes[verb] = arg.strip().split()[0]
        return reply

    # ---- disturbance
    def perturb(self, name: str, restore: bool = False) -> None:
        if name not in _PERTURBATIONS:
            raise Unsupported(f"apksim cannot make {name!r}")
        do, undo = _PERTURBATIONS[name]
        if not restore:
            for c in do:
                if c.startswith("sleep "):
                    time.sleep(float(c.split()[1]))
                else:
                    self._expect(c)
            return
        axis = _UNDO_AXIS.get(name)
        for c in undo:
            self._expect(c.format(self._axes.get(axis, _AXIS_DEFAULT[axis])))

    # ---- evidence
    def screenshot(self, path: str) -> bool:
        if not self._stage or re.search(r"\s", self._stage):
            return False
        staged = os.path.join(self._stage, "shot.png")
        try:
            # The instance writes only inside its state folder or the temp folder, and the protocol splits on
            # whitespace, so it captures into a staging file and the file is moved to where the caller wants it.
            self._expect(f"shot {staged}")
            if not os.path.isfile(staged):
                return False
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
            shutil.move(staged, path)
            return True
        except DeviceError:
            return False

    def log_lines(self) -> list[str]:
        try:
            with open(self._log_path, "rb") as f:
                f.seek(self._log_pos)
                data = f.read()
        except OSError:
            return []
        end = data.rfind(b"\n") + 1  # a line still being written waits for the next call
        self._log_pos += end
        lines = data[:end].decode(errors="replace").splitlines()
        return [ln for ln in lines if not ln.startswith("[apksim] ")]
