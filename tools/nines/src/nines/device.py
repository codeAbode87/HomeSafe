"""What an executor must do to run walks: launch the app, read the screen, send input, disturb it.

`nines.devices.apksim.ApksimDevice` drives an apksim instance over its control channel; `nines.devices.adb.AdbDevice`
drives an emulator or a phone with adb and UiAutomator. The runner only knows this interface.
"""
from __future__ import annotations

from abc import ABC, abstractmethod

from .tree import Screen


class DeviceError(Exception):
    """A command the device refused or could not do; the app is still there."""


class Unsupported(DeviceError):
    """This executor cannot do that (a perturbation it has no way to make)."""


class DeviceGone(DeviceError):
    """The app ended. kind: "crash" (an uncaught exception), "exit" (it finished itself) or "died"; detail: the
    exception's first lines or the exit reason."""

    def __init__(self, kind: str, detail: str = ""):
        super().__init__(f"{kind}: {detail}" if detail else kind)
        self.kind = kind
        self.detail = detail


class Device(ABC):
    """One app instance. Coordinates are device pixels, as the `Screen`'s boxes."""

    name = "device"
    #: The perturbations this executor can make (names from nines.model.PERTURBATIONS).
    perturbations: frozenset = frozenset()

    @abstractmethod
    def launch(self, apk: str, options: list[str], fresh: bool, log_path: str) -> None:
        """Starts the app from its launcher activity and returns once it has drawn. `options` are this executor's
        own (apksim's command line); `fresh` starts with no app data; the instance's output goes to `log_path`."""

    @abstractmethod
    def close(self) -> None:
        """Ends the instance, whatever state it is in. Safe to call twice."""

    @abstractmethod
    def screen(self) -> Screen:
        """One read of what is on screen. A `Screen` whose `gone` is true when the app has no activity left.
        Raises DeviceGone when the app crashed or the instance died."""

    @abstractmethod
    def settle(self, max_ms: int = 1500) -> bool:
        """Waits until the UI is idle or max_ms passed; False when it never went idle (it animates for ever)."""

    @abstractmethod
    def tap(self, x: int, y: int) -> None: ...

    @abstractmethod
    def long_tap(self, x: int, y: int, ms: int = 600) -> None: ...

    @abstractmethod
    def swipe(self, x1: int, y1: int, x2: int, y2: int, ms: int = 300) -> None:
        """A drag with no fling, so the same swipe scrolls the same distance every run."""

    @abstractmethod
    def type_text(self, text: str) -> None:
        """Types into whatever has the focus."""

    @abstractmethod
    def key(self, name: str) -> None:
        """A key by Android's name without the KEYCODE_ prefix: ENTER, DEL, TAB, ESCAPE..."""

    @abstractmethod
    def back(self) -> None: ...

    @abstractmethod
    def open_url(self, url: str) -> None:
        """A deep link, as the system would deliver it to the running app."""

    @abstractmethod
    def command(self, raw: str) -> str:
        """An executor-specific command (the model's `device:` action); returns its reply."""

    @abstractmethod
    def perturb(self, name: str, restore: bool = False) -> None:
        """Makes the disturbance, or with restore=True undoes it (rotate back, light mode again, online again).
        One-shot disturbances (recreate, process-death, background) do everything on the first call and nothing on
        restore. Raises Unsupported for a name not in `perturbations`."""

    @abstractmethod
    def screenshot(self, path: str) -> bool:
        """Saves the app's pixels as a PNG; False when it could not."""

    @abstractmethod
    def log_lines(self) -> list[str]:
        """The app's log lines since the last call (the first call: since launch)."""
