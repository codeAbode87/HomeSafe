"""The executor for an emulator or a phone: adb for input and settings, `uiautomator dump` for the screen.

Every call to adb goes through one function, `run(args) -> str`, given the whole command line (adb, `-s SERIAL`, the
sub-command). Tests pass a fake; the default runs the real binary.
"""
from __future__ import annotations

import os
import re
import shlex
import subprocess
import time
import xml.etree.ElementTree as ET
from typing import Callable

from ..device import Device, DeviceError, DeviceGone, Unsupported
from ..tree import Screen, UiNode


def parse_uiautomator_xml(xml: str) -> list[UiNode]:
    """`uiautomator dump`'s hierarchy as flat records in tree order. The dump holds only what is on screen, so every
    node is visible; there is no `editable` attribute, so an EditText class stands in for it."""
    start, end = xml.find("<?xml"), xml.rfind("</hierarchy>")
    if start < 0 or end < 0:
        start = xml.find("<hierarchy")
    body = xml[start:end + len("</hierarchy>")] if start >= 0 and end >= 0 else xml
    try:
        root = ET.fromstring(body)
    except ET.ParseError as e:
        raise DeviceError(f"the UI dump is not XML: {e}") from None
    out: list[UiNode] = []

    def walk(el: ET.Element, depth: int) -> None:
        for n in el.findall("node"):
            a = n.attrib
            m = re.match(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]", a.get("bounds", ""))
            box = tuple(int(g) for g in m.groups()) if m else (0, 0, 0, 0)
            cls = a.get("class", "")
            flags = "v"
            for attr, ch in (("clickable", "c"), ("long-clickable", "l"), ("checkable", "k"), ("checked", "K"),
                             ("scrollable", "s"), ("focusable", "f"), ("password", "p")):
                if a.get(attr) == "true":
                    flags += ch
            if "EditText" in cls or a.get("editable") == "true":
                flags += "e"
            if a.get("enabled") == "false":
                flags += "d"
            out.append(UiNode(depth, cls, a.get("resource-id", ""), "".join(sorted(flags)), box, a.get("text", ""),
                              a.get("content-desc", ""), a.get("hint", "")))
            walk(n, depth + 1)

    walk(root, 0)
    return out


def _default_run(args: list[str], timeout: float = 120) -> str:
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        raise DeviceError(f"{args[0]!r} is not installed or not on PATH") from None
    except subprocess.TimeoutExpired:
        raise DeviceError(f"{' '.join(args)} timed out after {timeout:g} s") from None
    text = (p.stdout or "") + (p.stderr or "")
    # A non-zero status of a command run on the device is its own business (`pidof` finding nothing); adb's own
    # failures say so on stderr.
    if p.returncode != 0 and re.search(r"(^|\n)(adb: |error: )", p.stderr or ""):
        msg = (p.stderr or "").strip()
        if re.search(r"offline|not found|no devices|unauthorized", msg):
            raise DeviceGone("died", msg)
        raise DeviceError(f"{' '.join(args)}: {msg}")
    return text


# What a setting holds when it was never set, so restore has something to put back.
_DEFAULTS = {"accelerometer_rotation": "1", "user_rotation": "0", "font_scale": "1.0"}


class AdbDevice(Device):
    name = "adb"
    perturbations = frozenset({"rotate", "dark", "fontscale", "background", "process-death"})

    def __init__(self, serial: str | None = None, package: str = "", adb: str = "adb",
                 run: Callable[[list[str]], str] | None = None, sleep: Callable[[float], None] = time.sleep,
                 launch_timeout_s: float = 30):
        self.serial, self.package, self.adb = serial, package, adb
        self._run = run or _default_run
        self._sleep = sleep
        self.launch_timeout_s = launch_timeout_s
        self._saved: dict[str, str] = {}
        self._pending_log: list[str] = []
        self._launched = False
        self._log_path = ""

    # ---- plumbing
    def _adb(self, *args: str) -> str:
        cmd = [self.adb] + (["-s", self.serial] if self.serial else []) + list(args)
        return self._run(cmd)

    def _shell(self, *args: str) -> str:
        return self._adb("shell", *args)

    def _need_package(self) -> str:
        if not self.package:
            raise DeviceError("AdbDevice needs the app's package name (package=...)")
        return self.package

    # ---- lifecycle
    def launch(self, apk: str, options: list[str], fresh: bool, log_path: str) -> None:
        """Installs the APK (`options` are extra `adb install` flags), clears its data when `fresh`, and starts it."""
        pkg = self._need_package()
        self._log_path = log_path
        out = self._adb("install", "-r", "-g", *options, apk)
        if "Success" not in out:
            raise DeviceError(f"install failed: {out.strip()[-300:]}")
        self._shell("am", "force-stop", pkg)
        if fresh:
            self._shell("pm", "clear", pkg)
        self._adb("logcat", "-c")
        self._pending_log = []
        self._start_app()
        self._launched = True

    def _start_app(self) -> None:
        pkg = self._need_package()
        self._shell("monkey", "-p", pkg, "-c", "android.intent.category.LAUNCHER", "1")
        deadline = time.monotonic() + self.launch_timeout_s
        while self._resumed_activity() is None:
            if time.monotonic() > deadline:
                raise DeviceError(f"{pkg} did not come to the front within {self.launch_timeout_s:g} s")
            self._sleep(0.3)

    def close(self) -> None:
        if not self._launched:
            return
        self._launched = False
        try:
            self._shell("am", "force-stop", self._need_package())
        except DeviceError:
            pass

    # ---- reading
    def _resumed_activity(self) -> str | None:
        """The foreground activity's class when it is the app's own, else None."""
        out = self._shell("dumpsys", "activity", "activities")
        m = re.search(r"(?:mResumedActivity|ResumedActivity|topResumedActivity)[^\n]*?\s([\w.]+)/([\w.$]+)", out)
        if not m or m.group(1) != self.package:
            return None
        cls = m.group(2)
        return self.package + cls if cls.startswith(".") else cls

    def _dump(self) -> str:
        for _ in range(3):
            out = self._shell("uiautomator", "dump", "/dev/stdout")
            if "<hierarchy" in out:
                return out
            # Some builds refuse /dev/stdout: dump to a file and read it back.
            self._shell("uiautomator", "dump", "/sdcard/nines-dump.xml")
            out = self._adb("exec-out", "cat", "/sdcard/nines-dump.xml")
            if "<hierarchy" in out:
                return out
            self._sleep(0.3)  # "could not get idle state": the screen is still moving
        raise DeviceError("uiautomator could not dump the screen")

    def screen(self) -> Screen:
        act = self._resumed_activity()
        if act is None:
            return self._gone()
        return Screen(act, parse_uiautomator_xml(self._dump()))

    def _gone(self) -> Screen:
        """The app is not in front: a crash (raised) if the log says it threw, else it finished (or went to the
        background and was not brought back, which a walk reads as the same): a gone screen."""
        lines = self._read_log()
        self._pending_log += lines
        for i, ln in enumerate(lines):
            # Another app's crash is not ours: the block names the process.
            if "FATAL EXCEPTION" in ln and any(f"Process: {self.package}" in x for x in lines[i + 1:i + 4]):
                raise DeviceGone("crash", "\n".join(lines[i:i + 13])[:1500])
        return Screen("")

    def settle(self, max_ms: int = 1500) -> bool:
        """uiautomator has no idle signal: the UI is idle when two dumps 150 ms apart are the same."""
        deadline = time.monotonic() + max_ms / 1000
        prev = None
        while True:
            try:
                cur = [n.to_json() for n in parse_uiautomator_xml(self._dump())]
            except DeviceError:
                cur = None
            if cur is not None and cur == prev:
                return True
            prev = cur
            if time.monotonic() >= deadline:
                return False
            self._sleep(0.15)

    # ---- input
    def tap(self, x: int, y: int) -> None:
        self._shell("input", "tap", str(x), str(y))

    def long_tap(self, x: int, y: int, ms: int = 600) -> None:
        self._shell("input", "swipe", str(x), str(y), str(x), str(y), str(ms))  # a press that stays put

    def swipe(self, x1: int, y1: int, x2: int, y2: int, ms: int = 300) -> None:
        self._shell("input", "swipe", str(x1), str(y1), str(x2), str(y2), str(ms))

    def type_text(self, text: str) -> None:
        if not text.isascii():
            raise Unsupported("`input text` types ASCII only")
        # The device's shell reads the argument again: spaces are %s to `input`, the rest need a backslash.
        escaped = re.sub(r"([^\w%@.,:/+=-])", lambda m: "%s" if m.group(1) == " " else "\\" + m.group(1), text)
        self._shell("input", "text", escaped)

    def key(self, name: str) -> None:
        self._shell("input", "keyevent", name if name.startswith("KEYCODE_") else f"KEYCODE_{name}")

    def back(self) -> None:
        self.key("BACK")

    def open_url(self, url: str) -> None:
        out = self._shell("am", "start", "-W", "-a", "android.intent.action.VIEW", "-d", shlex.quote(url),
                          self._need_package())
        if re.search(r"Error|Exception", out):
            raise DeviceError(f"cannot open {url}: {out.strip()[-300:]}")

    def command(self, raw: str) -> str:
        """Runs `raw` as a shell command on the device and returns what it printed."""
        return self._shell(*shlex.split(raw))

    # ---- disturbance
    def _get(self, namespace: str, key: str) -> str:
        v = self._shell("settings", "get", namespace, key).strip()
        return v if v and v != "null" else _DEFAULTS.get(key, "")

    def perturb(self, name: str, restore: bool = False) -> None:
        if name not in self.perturbations:
            raise Unsupported(f"adb cannot make {name!r}")
        pkg = self._need_package()
        if name == "rotate":
            if restore:
                self._shell("settings", "put", "system", "user_rotation", self._saved.get("user_rotation", "0"))
                self._shell("settings", "put", "system", "accelerometer_rotation",
                            self._saved.get("accelerometer_rotation", "1"))
            else:
                for k in ("accelerometer_rotation", "user_rotation"):
                    self._saved[k] = self._get("system", k)
                self._shell("settings", "put", "system", "accelerometer_rotation", "0")
                self._shell("settings", "put", "system", "user_rotation", "1")
        elif name == "dark":
            if restore:
                self._shell("cmd", "uimode", "night", self._saved.get("night", "auto"))
            else:
                out = self._shell("cmd", "uimode", "night")
                self._saved["night"] = "yes" if "yes" in out.lower() else "no" if "no" in out.lower() else "auto"
                self._shell("cmd", "uimode", "night", "yes")
        elif name == "fontscale":
            if restore:
                self._shell("settings", "put", "system", "font_scale", self._saved.get("font_scale", "1.0"))
            else:
                self._saved["font_scale"] = self._get("system", "font_scale")
                self._shell("settings", "put", "system", "font_scale", "1.5")
        elif not restore:  # one-shot: background and process death do everything on the first call
            self.key("HOME")
            self._sleep(1.0)
            if name == "process-death":
                self._shell("am", "kill", pkg)
                self._sleep(0.5)
            self._start_app()

    # ---- evidence
    def screenshot(self, path: str) -> bool:
        try:
            self._shell("screencap", "-p", "/sdcard/nines-shot.png")
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
            self._adb("pull", "/sdcard/nines-shot.png", path)
        except DeviceError:
            return False
        return os.path.isfile(path) and os.path.getsize(path) > 0

    def _read_log(self) -> list[str]:
        """What logcat holds, then cleared: the buffer is the app's alone on a test device."""
        out = self._adb("logcat", "-d", "-v", "threadtime")
        self._adb("logcat", "-c")
        return [ln for ln in out.splitlines() if ln.strip() and not ln.startswith("---------")]

    def log_lines(self) -> list[str]:
        lines, self._pending_log = self._pending_log + self._read_log(), []
        if self._log_path and lines:
            try:
                with open(self._log_path, "a") as f:
                    f.write("\n".join(lines) + "\n")
            except OSError:
                pass
        return lines
