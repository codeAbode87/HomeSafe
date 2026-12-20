"""Runs a plan on devices: checks every step against the model, writes the trace and a bundle for every failure.

The runner knows nothing of a particular executor: it drives a `nines.device.Device`, one per worker, and reads
everything back through the model's own identity rules, so a walk's verdict is the same on any executor.
"""
from __future__ import annotations

import dataclasses
import json
import os
import queue
import re
import shutil
import signal
import socket
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Callable

from .device import Device, DeviceError, DeviceGone, Unsupported
from .model import EXIT, Action, Model, Service
from .plan import Plan, ScenePlan, Step, Walk
from .tree import Screen, Selector, UiNode, tap_target
from .trace import Event, TraceWriter

# Module-level so a test can shorten them: how long between the two reads that must agree, and between polls of a
# selector that is not on screen yet (a read takes ~50 ms, so polling at 100 ms costs the app little).
READ_GAP_S = 0.2
POLL_S = 0.1
STABLE_READS = 5
EXPECT_SETTLE_MS = 100  # how long the device may take to go idle before an expected screen is polled for
EXPECT_GAP_S = 0.1  # between the polls for it
REST_SETTLE_MS = 100  # a scroll's idle wait before its position is compared
REST_GAP_S = 0.1
SCROLL_LIMIT = 8
COMMAND_TIMEOUT_S = 600


_tls = threading.local()  # the walk being timed on this worker thread


class WalkTiming:
    """Where one walk's time went: seconds per phase (a device command by name, or a runner wait), and per step."""

    def __init__(self) -> None:
        self.phases: dict[str, float] = {}
        self.steps: list[dict] = []
        self._cur: dict[str, float] | None = None

    def add(self, phase: str, dt: float) -> None:
        self.phases[phase] = self.phases.get(phase, 0.0) + dt
        if self._cur is not None:
            self._cur[phase] = self._cur.get(phase, 0.0) + dt

    def begin(self) -> None:
        self._cur = {}

    def end(self, label: str, wall: float) -> None:
        cur, self._cur = self._cur or {}, None
        self.steps.append({"step": label, "seconds": round(wall, 3),
                           "phases": {k: round(v, 3) for k, v in sorted(cur.items(), key=lambda kv: -kv[1])}})


def _sleep(seconds: float, phase: str = "sleep") -> None:
    """A wait the runner chose (not the device's): counted in the walk's timing under `phase`."""
    t0 = time.monotonic()
    time.sleep(seconds)
    w = getattr(_tls, "timing", None)
    if w is not None:
        w.add(phase, time.monotonic() - t0)


_DEVICE_PHASES = {"launch": "launch", "settle": "settle", "screen": "read", "screenshot": "screenshot",
                  "log_lines": "log", "perturb": "perturb", "command": "command"}


class _TimedDevice:
    """The device a walk drives: every call is timed into the walk's `WalkTiming`, otherwise it is the device."""

    def __init__(self, device: Device, timing: WalkTiming):
        self._d, self._t = device, timing

    def __getattr__(self, name: str):
        attr = getattr(self._d, name)
        if not callable(attr) or name == "close":
            return attr
        phase = _DEVICE_PHASES.get(name, "input")

        def timed(*a, **kw):
            t0 = time.monotonic()
            try:
                return attr(*a, **kw)
            finally:
                self._t.add(phase, time.monotonic() - t0)
        return timed


class StepFailed(Exception):
    """An action could not be done (a selector never appeared, a command exited non-zero). The walk ends `failed`."""


@dataclass
class RunOptions:
    out_dir: str
    apk: str
    device_factory: Callable[[int], Device]  # worker index -> a new, unlaunched device
    jobs: int = 1
    only_walks: set[str] | None = None  # walk ids, or "scene/walk"
    keep_going: bool = True  # False: stop at the first failed walk
    # Called with the device, the walk and its status when a walk ends, while the app is still up (`nines look`).
    after_walk: Callable | None = None
    # True: a step that leads to a different screen returns as soon as that screen is on the display and passes its
    # checks (see `stable_screen`); False: every step waits for the device to go idle, as it always did.
    early_arrival: bool = True


@dataclass
class WalkResult:
    scene: str
    walk: str
    status: str  # passed | failed | blocked | crashed
    failures: list[str]
    steps_run: int  # steps attempted, the one that failed included; a step blocked before it started is not
    steps_total: int
    seconds: float


@dataclass
class RunResult:
    walks: list[WalkResult]
    trace_path: str
    ok: bool  # no failed or crashed walk


# ------------------------------------------------------------------------------------------------- reading the screen

def stable_screen(device: Device, settle_ms: int, expect: Callable[[Screen], bool] | None = None) -> Screen:
    """The screen once the device is idle and two reads READ_GAP_S apart agree, or the fifth read when they never do
    (a screen that animates for ever is judged as it is). An app that ended reads as a gone screen.

    With `expect`, a screen that never goes idle (a live "Connecting" animation) is not waited out: after a short
    settle the screen is polled, and the first of two consecutive reads with the same fingerprint that `expect`
    accepts is returned. A screen `expect` does not accept for the whole of `settle_ms` is read as above, so a wrong
    or unknown screen still costs the full time before it fails."""
    try:
        if expect is None:
            device.settle(settle_ms)
            return _agreeing_reads(device)
        t0 = time.monotonic()
        deadline = t0 + settle_ms / 1000
        device.settle(min(EXPECT_SETTLE_MS, settle_ms))  # the app has taken the input in before the first read
        prev = None
        while True:
            cur = device.screen()
            if prev is not None and cur.fingerprint() == prev.fingerprint() and expect(cur):
                return cur
            if time.monotonic() >= deadline:
                break
            prev = cur
            _sleep(EXPECT_GAP_S, "read_gap")
        return _agreeing_reads(device)
    except DeviceGone as g:
        if g.kind == "exit":
            return Screen("")
        raise


def _agreeing_reads(device: Device) -> Screen:
    prev = device.screen()
    for _ in range(STABLE_READS - 1):
        _sleep(READ_GAP_S, "read_gap")
        cur = device.screen()
        if cur.fingerprint() == prev.fingerprint():
            return cur
        prev = cur
    return prev


# ------------------------------------------------------------------------------------------------- actions

def _fmt_selector(sel: Selector, model: Model, contexts: dict, extra: dict) -> Selector:
    changes = {f.name: model.fmt(getattr(sel, f.name), contexts, extra) for f in dataclasses.fields(sel)
               if isinstance(getattr(sel, f.name), str)}
    return dataclasses.replace(sel, **changes)


def _wait_for(device: Device, sel: Selector, timeout_ms: int) -> tuple[Screen, UiNode]:
    deadline = time.monotonic() + timeout_ms / 1000
    while True:
        screen = device.screen()
        found = sel.find(screen)
        if found:
            return screen, found[0]
        if time.monotonic() >= deadline:
            raise StepFailed(f"nothing matches {sel} after {timeout_ms} ms")
        _sleep(POLL_S, "poll")


def _on_screen(screen: Screen, n: UiNode) -> bool:
    w, h = screen.size()
    x, y = n.centre()
    return 0 <= x < w and 0 <= y < h


def command_env(model: Model, contexts: dict, extra: dict) -> dict:
    env = dict(os.environ)
    env["NINES_OUT"] = str(extra.get("out", ""))
    env["NINES_SCENE"] = str(extra.get("scene", ""))
    env["NINES_WORKER"] = str(extra.get("worker", 0))
    for axis, value in contexts.items():
        env["NINES_CTX_" + re.sub(r"\W", "_", axis).upper()] = str(value)
    return env


def perform(device: Device, action: Action, model: Model, contexts: dict, extra: dict) -> None:
    """Does one action. Selectors wait for their node (up to the model's step timeout). Raises StepFailed; a
    DeviceGone from the device passes through, since the walk decides what an ended app means."""
    timeout = model.oracles.step_timeout_ms
    a = action.args
    fmt = lambda s: model.fmt(s, contexts, extra)  # noqa: E731
    sel = lambda s: _fmt_selector(s, model, contexts, extra)  # noqa: E731
    try:
        k = action.kind
        if k in ("tap", "long_tap"):
            screen, node = _wait_for(device, sel(a["selector"]), timeout)
            x, y = tap_target(screen, node).centre()
            (device.tap if k == "tap" else device.long_tap)(x, y)
        elif k == "scroll_to":
            _scroll_to(device, sel(a["selector"]), timeout)
        elif k == "type":
            _type(device, a, timeout, sel, fmt(a["text"]))
        elif k == "key":
            device.key(fmt(a["name"]))
        elif k == "back":
            device.back()
        elif k == "swipe":
            _swipe(device, a, timeout, sel)
        elif k == "open":
            device.open_url(fmt(a["url"]))
        elif k == "wait":
            _wait(device, a, sel)
        elif k == "wait_ms":
            _sleep(a["ms"] / 1000, "wait_ms")
        elif k == "device":
            device.command(fmt(a["command"]))
        elif k == "shell":
            _shell(model, fmt(a["command"]), contexts, extra)
        else:
            raise StepFailed(f"unknown action {k!r}")
    except DeviceGone:
        raise
    except DeviceError as e:  # Unsupported included: the model asks for something this executor cannot do
        raise StepFailed(f"{action.describe()}: {e}") from None


def _scroll_to(device: Device, sel: Selector, timeout_ms: int) -> None:
    deadline = time.monotonic() + timeout_ms / 1000
    swipes = 0
    while True:
        screen = device.screen()
        if any(_on_screen(screen, n) for n in sel.find(screen)):
            return
        scrollers = [n for n in screen.nodes if n.visible and "s" in n.flags]
        if not scrollers:
            if time.monotonic() >= deadline:
                raise StepFailed(f"scroll_to {sel}: no scrollable node on screen")
            _sleep(POLL_S, "poll")  # a page still loading has no list yet
            continue
        if swipes >= SCROLL_LIMIT:
            raise StepFailed(f"scroll_to {sel}: not found after {SCROLL_LIMIT} swipes")
        w, h = screen.size()
        big = max(scrollers, key=lambda n: max(0, min(n.box[2], w) - max(n.box[0], 0)) *
                  max(0, min(n.box[3], h) - max(n.box[1], 0)))
        l, t, r, b = max(big.box[0], 0), max(big.box[1], 0), min(big.box[2], w), min(big.box[3], h)
        x = (l + r) // 2
        device.swipe(x, t + (b - t) * 3 // 4, x, t + (b - t) // 4)
        swipes += 1
        _at_rest(device, 500)


def _drag_page(device: Device, screen: Screen, down: bool) -> bool:
    """One no-fling drag on the screen's largest scrollable node; False when nothing scrolls."""
    scrollers = [n for n in screen.nodes if n.visible and "s" in n.flags]
    if not scrollers:
        return False
    w, h = screen.size()
    big = max(scrollers, key=lambda n: max(0, min(n.box[2], w) - max(n.box[0], 0)) *
              max(0, min(n.box[3], h) - max(n.box[1], 0)))
    l, t, r, b = max(big.box[0], 0), max(big.box[1], 0), min(big.box[2], w), min(big.box[3], h)
    x = (l + r) // 2
    lo, hi = t + (b - t) * 3 // 4, t + (b - t) // 4
    device.swipe(x, lo, x, hi) if down else device.swipe(x, hi, x, lo)
    _at_rest(device, 500)
    return True


def _whole_page(device: Device, first: Screen, limit: int = 4) -> Screen:
    """The page as one screen: what `first` shows plus what up to `limit` drags down bring into view, then dragged back
    to where it was. Larger text or a rotation pushes a screen's markers below the fold without changing the screen:
    reading the whole page tells that apart from a screen that really changed."""
    nodes = list(first.nodes)
    seen = {(n.cls, n.rid, n.text, n.desc) for n in nodes}
    screen, drags = first, 0
    while drags < limit and _drag_page(device, screen, down=True):
        drags += 1
        screen = device.screen()
        new = [n for n in screen.nodes if (n.cls, n.rid, n.text, n.desc) not in seen]
        if not new:
            break
        nodes.extend(new)
        seen.update((n.cls, n.rid, n.text, n.desc) for n in new)
    for _ in range(drags):
        _drag_page(device, device.screen(), down=False)
    return Screen(first.activity, nodes)


def _type(device: Device, a: dict, timeout: int, sel, text: str) -> None:
    if a.get("into") is not None:
        screen, node = _wait_for(device, sel(a["into"]), timeout)
        x, y = tap_target(screen, node).centre()
        device.tap(x, y)
    if a.get("clear"):
        field_ = None
        if a.get("into") is not None:
            field_ = next(iter(sel(a["into"]).find(device.screen())), None)
        if field_ is None:
            field_ = next((n for n in device.screen().nodes if n.visible and "e" in n.flags), None)
        device.key("MOVE_END")
        for _ in range(len(field_.text if field_ else "") + 2):
            device.key("DEL")
    device.type_text(text)
    if a.get("submit"):
        device.key("ENTER")


def _swipe(device: Device, a: dict, timeout: int, sel) -> None:
    if a.get("on") is not None:
        _, node = _wait_for(device, sel(a["on"]), timeout)
        l, t, r, b = node.box
    else:
        l, t = 0, 0
        r, b = device.screen().size()
    cx, cy = (l + r) // 2, (t + b) // 2
    dx, dy = int((r - l) * a.get("amount", 0.5) / 2), int((b - t) * a.get("amount", 0.5) / 2)
    # The direction is where the finger goes: "up" scrolls a list's content down.
    x1, y1, x2, y2 = {"up": (cx, cy + dy, cx, cy - dy), "down": (cx, cy - dy, cx, cy + dy),
                      "left": (cx + dx, cy, cx - dx, cy), "right": (cx - dx, cy, cx + dx, cy)}[a["dir"]]
    device.swipe(x1, y1, x2, y2)
    # A tap sent while the list is still moving stops the scroll instead of pressing: wait for it to come to rest.
    _at_rest(device, 800)


def _at_rest(device: Device, max_ms: int) -> None:
    """Returns when the device is idle, or when two reads REST_GAP_S apart show every node where it was (a list that
    stopped moving on a screen that animates for ever), or after max_ms. The idle wait is short: a screen that
    never goes idle would use all of it."""
    device.settle(min(REST_SETTLE_MS, max_ms))
    deadline = time.monotonic() + max_ms / 1000
    prev = _geometry(device.screen())
    while time.monotonic() < deadline:
        _sleep(REST_GAP_S, "rest_gap")
        cur = _geometry(device.screen())
        if cur == prev:
            return
        prev = cur


def _geometry(screen: Screen) -> tuple:
    return tuple((n.box, n.text) for n in screen.nodes)


def _wait(device: Device, a: dict, sel) -> None:
    want_present = "present" in a
    s = sel(a["present"] if want_present else a["absent"])
    ms = a.get("timeout_ms", 10000)
    deadline = time.monotonic() + ms / 1000
    while True:
        if bool(s.find(device.screen())) == want_present:
            return
        if time.monotonic() >= deadline:
            raise StepFailed(f"wait: {s} still {'absent' if want_present else 'present'} after {ms} ms")
        _sleep(POLL_S, "poll")


def _shell(model: Model, command: str, contexts: dict, extra: dict) -> None:
    rc, tail = run_command(command, model.root, command_env(model, contexts, extra))
    if rc != 0:
        raise StepFailed(f"shell {command!r} exited {rc}: {tail}")


def run_command(command: str, cwd: str, env: dict, log_path: str | None = None) -> tuple[int, str]:
    """A host command through the shell: (exit status, the last of its output). -1 when it timed out."""
    try:
        p = subprocess.run(command, shell=True, cwd=cwd, env=env, capture_output=True, text=True,
                           timeout=COMMAND_TIMEOUT_S, stdin=subprocess.DEVNULL)
        rc, out = p.returncode, (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired as e:
        rc, out = -1, f"timed out after {COMMAND_TIMEOUT_S} s\n" + ((e.stdout or b"").decode(errors="replace")
                                                                   if isinstance(e.stdout, bytes) else (e.stdout or ""))
    if log_path:
        with open(log_path, "a") as f:
            f.write(f"$ {command}\n{out}\n[exit {rc}]\n")
    return rc, out.strip()[-500:]


# ------------------------------------------------------------------------------------------------- services

class _Backend:
    """What one scene needs from the host: services up and ready, then the setup commands; torn down in reverse."""

    def __init__(self, run: "_Run", scene: ScenePlan, worker: int):
        self.run, self.scene, self.worker = run, scene, worker
        self.model = run.model
        self.extra = {"worker": worker, "out": run.out, "scene": scene.id}
        self.procs: list[subprocess.Popen] = []
        self.log_prefix = os.path.join(run.out, "logs", f"{scene.id}" + (f"-w{worker}" if run.model.scene.per_walk
                                                                         else ""))
        self.set_up = False

    def _fmt(self, s: str) -> str:
        return self.model.fmt(s, self.scene.contexts, self.extra)

    def up(self) -> str | None:
        """None when everything is ready, else why it is not."""
        env = command_env(self.model, self.scene.contexts, self.extra)
        for i, svc in enumerate(self.model.scene.services):
            err = self._start(i, svc, env)
            if err:
                self.down(teardown=False)
                return err
        self.set_up = True
        for cmd in self.model.scene.setup:
            rc, tail = run_command(self._fmt(cmd), self.model.root, env, self.log_prefix + "-setup.log")
            if rc != 0:
                self.down()
                return f"setup {self._fmt(cmd)!r} exited {rc}: {tail}"
        return None

    def _start(self, i: int, svc: Service, env: dict) -> str | None:
        cmd = self._fmt(svc.cmd)
        log = f"{self.log_prefix}-service{i}.log"
        cwd = os.path.join(self.model.root, self._fmt(svc.cwd)) if svc.cwd else self.model.root
        with open(log, "w") as out:
            p = subprocess.Popen(cmd, shell=True, cwd=cwd, env=env, stdout=out, stderr=subprocess.STDOUT,
                                 stdin=subprocess.DEVNULL, start_new_session=True)
        self.procs.append(p)
        deadline = time.monotonic() + svc.timeout_s
        while True:
            if p.poll() is not None:
                return f"service {cmd!r} exited {p.returncode} before it was ready (see {log})"
            if svc.ready_tcp is None and svc.ready_log is None:
                time.sleep(0.2)  # nothing to wait for: only catch a service that dies at once
                return None if p.poll() is None else f"service {cmd!r} exited {p.returncode} (see {log})"
            if svc.ready_tcp is not None and _port_open(int(svc.ready_tcp)):
                return None
            if svc.ready_log is not None:
                try:
                    with open(log, errors="replace") as f:
                        if re.search(self._fmt(svc.ready_log), f.read()):
                            return None
                except OSError:
                    pass
            if time.monotonic() >= deadline:
                return f"service {cmd!r} not ready after {svc.timeout_s:g} s (see {log})"
            time.sleep(0.1)

    def down(self, teardown: bool = True):
        if teardown and self.set_up:
            env = command_env(self.model, self.scene.contexts, self.extra)
            for cmd in self.model.scene.teardown:
                run_command(self._fmt(cmd), self.model.root, env, self.log_prefix + "-teardown.log")
        for p in reversed(self.procs):
            _stop(p)
        self.procs, self.set_up = [], False


def _port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3):
            return True
    except OSError:
        return False


def _stop(p: subprocess.Popen) -> None:
    """The service and whatever the shell started under it."""
    for sig, wait in ((signal.SIGTERM, 5), (signal.SIGKILL, 5)):
        try:
            os.killpg(p.pid, sig)
        except (ProcessLookupError, PermissionError):
            pass
        try:
            p.wait(timeout=wait)
            return
        except subprocess.TimeoutExpired:
            continue


# ------------------------------------------------------------------------------------------------- one walk

class _End(Exception):
    def __init__(self, status: str, failures: list[str]):
        super().__init__(status)
        self.status, self.failures = status, failures


@dataclass
class _Obs:
    """One arrival, read against the model."""
    screen: Screen
    node: str | None
    hits: list[str]
    params: dict
    assumed: list
    failures: list[str]
    fingerprint: str

    @property
    def ok(self) -> bool:
        return self.node is not None and not self.failures


class _Walker:
    def __init__(self, run: "_Run", scene: ScenePlan, walk: Walk, device: Device, worker: int):
        self.run, self.model = run, run.model
        self.timing = WalkTiming()
        self.scene, self.walk, self.worker = scene, walk, worker
        self.device = _TimedDevice(device, self.timing)
        self.ctx = scene.contexts
        self.extra = {"worker": worker, "out": run.out, "scene": scene.id}
        self.vars = self.model.initial_vars()
        self.node: str | None = None  # where the last arrival says the app is
        self.params: dict = {}
        self.steps_run = 0
        self.where: dict = {"step": None}
        self.expected: dict = {}
        self.last: _Obs | None = None
        self.log_tail: list[str] = []
        self.bundle_rel = os.path.join("bundles", f"{scene.id}-{walk.id}")

    # ---- trace
    def emit(self, kind: str, **kw) -> None:
        self.run.write(Event(kind=kind, scene=self.scene.id, walk=self.walk.id, **kw))

    def _finding(self, rule: str, detail: str, obs: _Obs | None) -> None:
        bundle = None
        if obs is not None:
            bundle = self._write_screen(obs.screen)
        self.emit("finding", rule=rule, detail=detail, node=obs.node if obs else None,
                  fingerprint=obs.fingerprint if obs else None, bundle=bundle)

    def _write_screen(self, screen: Screen | None) -> str | None:
        d = os.path.join(self.run.out, self.bundle_rel)
        os.makedirs(d, exist_ok=True)
        if screen is not None:
            with open(os.path.join(d, "tree.json"), "w") as f:
                json.dump({"fingerprint": screen.fingerprint(), **screen.to_json()}, f, indent=1)
        try:
            self.device.screenshot(os.path.join(d, "screen.png"))
        except Exception:  # a dead device has no pixels: the tree and the log are what is left
            pass
        return self.bundle_rel

    # ---- reading
    def _lines(self) -> list[str]:
        try:
            lines = list(self.device.log_lines())
        except Exception:
            return []
        self.log_tail = (self.log_tail + lines)[-500:]
        return lines

    def observe(self, screen: Screen, vars_: dict) -> _Obs:
        t0 = time.monotonic()
        try:
            return self._observe(screen, vars_)
        finally:
            self.timing.add("identify", time.monotonic() - t0)

    def _observe(self, screen: Screen, vars_: dict) -> _Obs:
        node, hits = self.model.identify(screen, self.ctx)
        fp = screen.fingerprint()
        failures: list[str] = []
        params: dict = {}
        assumed: list = []
        obs = _Obs(screen, node, hits, params, assumed, failures, fp)
        if node is None and len(hits) > 1:
            failures.append(f"ambiguous screen: {', '.join(hits)} all match")
            self._finding("ambiguous", f"{', '.join(hits)} all match this screen", obs)
        elif node is None:
            policy = self.model.oracles.unknown_screen
            msg = f"no node recognises this screen ({screen.activity.rsplit('.', 1)[-1] or 'no activity'}, {fp})"
            if policy == "fail":
                failures.append(msg)
            elif policy == "warn":
                self._finding("unknown-screen", msg, obs)
        elif node != EXIT:
            seen, assumed_ = self.model.observe_params(node, screen, self.ctx, vars_)
            params.update(seen)
            assumed.extend(assumed_)
            failures.extend(self.model.failed_checks(node, screen, self.ctx, vars_, params))
        for line in self._lines():
            if any(re.search(rx, line) for rx in self.model.oracles.log_fail):
                failures.append(f"log: {line.strip()[:200]}")
                break
        self.last = obs
        return obs

    def _arrived(self, node: str, vars_: dict, params: dict | None = None) -> Callable[[Screen], bool]:
        """Whether a screen is `node`, passing its checks (and showing `params` when given): what a step wants, so it
        need not wait for an app that never goes idle. Reads nothing from the device and emits nothing."""
        def ok(screen: Screen) -> bool:
            n, _ = self.model.identify(screen, self.ctx)
            if n != node:
                return False
            if node == EXIT:
                return True
            seen, _a = self.model.observe_params(node, screen, self.ctx, vars_)
            if params is not None and seen != params:
                return False
            return not self.model.failed_checks(node, screen, self.ctx, vars_, seen)
        return ok

    def emit_arrive(self, obs: _Obs, via: str) -> None:
        self.emit("arrive", node=obs.node, via=via, fingerprint=obs.fingerprint,
                  activity=obs.screen.activity or None, params=obs.params, assumed=obs.assumed, ok=obs.ok,
                  failures=obs.failures)

    # ---- the walk
    def run_walk(self) -> tuple[str, list[str]]:
        _tls.timing = self.timing
        try:
            return self._run_walk()
        finally:
            _tls.timing = None

    def _step_timed(self, label: str, fn, *args) -> None:
        self.timing.begin()
        t0 = time.monotonic()
        try:
            fn(*args)
        finally:
            self.timing.end(label, time.monotonic() - t0)

    def _run_walk(self) -> tuple[str, list[str]]:
        try:
            self._step_timed("start", self._start)
            for i, step in enumerate(self.walk.steps):
                self.where = {"step": i, "detail": dataclasses.asdict(step)}
                self.expected = {"node": step.node, "edge": step.edge, "perturb": step.perturb}
                label = f"{i} {step.edge or 'perturb:' + str(step.perturb)}"
                if step.kind == "edge":
                    self._step_timed(label, self._edge, step)
                elif step.kind == "perturb":
                    self._step_timed(label, self._perturb, step)
                else:
                    raise _End("failed", [f"step {i}: unknown kind {step.kind!r}"])
            self.where = {"step": None}
            self._verify()
            return "passed", []
        except _End as e:
            return e.status, e.failures
        except DeviceGone as g:  # outside a step's own handling (launch, start actions, the final reads)
            return ("crashed" if g.kind == "crash" else "failed"), [f"app {g}"]

    def _start(self) -> None:
        m, d = self.model, self.device
        self.where = {"step": "launch"}
        log = os.path.join(self.run.out, "logs", f"{self.scene.id}-{self.walk.id}-device.log")
        opts = [m.fmt(o, self.ctx, self.extra) for o in m.scene.launch_options]
        try:
            d.launch(self.run.options.apk, opts, m.scene.fresh, log)
        except DeviceGone:
            raise
        except DeviceError as e:
            raise _End("failed", [f"launch: {e}"]) from None
        self.where = {"step": "start"}
        for a in m.scene.start:
            try:
                perform(d, a, m, self.ctx, self.extra)
            except StepFailed as e:
                raise _End("failed", [f"start: {e}"]) from None
        self.expected = {"node": m.start}
        obs = self.observe(stable_screen(d, m.oracles.settle_ms, self._arrived(m.start, self.vars) if self.run.options.early_arrival else None), self.vars)
        self.node, self.params = obs.node, obs.params
        self.emit_arrive(obs, "start")
        if obs.node != m.start:
            raise _End("failed", [f"the walk starts on {m.start}, but the app shows {obs.node or 'an unrecognised screen'}"]
                       + obs.failures)
        if obs.failures:
            raise _End("failed", obs.failures)

    def _gone(self, g: DeviceGone, kind: str, **ev) -> None:
        """The app ended in the middle of a step: the step's event says so, and the walk ends."""
        self.emit(kind, ok=False, failures=[f"app {g}"], **ev)
        raise _End("crashed" if g.kind == "crash" else "failed", [f"step {self.where['step']}: app {g}"])

    def _edge(self, step: Step) -> None:
        m, d = self.model, self.device
        i = self.where["step"]
        try:
            edge = m.edge(step.edge or "")
        except KeyError:
            raise _End("failed", [f"step {i}: the plan names edge {step.edge!r}, which the model does not have"]) from None
        ev = dict(edge=edge.id, src=step.src, dst=step.node)
        if edge.src != step.src or edge.dst != step.node or step.src != self.node:
            self.emit("edge", node=self.node, ok=False, failures=["the plan does not fit the model or the screen"], **ev)
            raise _End("failed", [f"step {i} ({edge.id}): the plan expects {step.src} -> {step.node} but the model has "
                                  f"{edge.src} -> {edge.dst} and the app is on {self.node}"])
        seen = {k: v for k, v in self.params.items() if v is not None}
        if not m.edge_enabled(edge, self.ctx, self.vars, seen):
            raise _End("blocked", [f"step {i}: the guard of {edge.id} ({edge.when.source if edge.when else ''}) does not "
                                   f"hold with what {self.node} shows ({seen})"])
        self.steps_run = i + 1
        try:
            screen = None
            try:
                for a in edge.do:
                    perform(d, a, m, self.ctx, self.extra)
            except DeviceGone as g:
                if not (g.kind == "exit" and step.node == EXIT):
                    raise
                screen = Screen("")
            except StepFailed as e:
                self.emit("edge", node=self.node, ok=False, failures=[str(e)], **ev)
                raise _End("failed", [f"step {i} ({edge.id}): {e}"]) from None
            vars_ = m.apply(edge, self.ctx, self.vars)
            # A step that leads back to the screen it left cannot tell its result from the screen before it: it waits for idle.
            expect = self._arrived(step.node, vars_) if step.node != step.src and self.run.options.early_arrival else None
            obs = self.observe(screen or stable_screen(d, m.oracles.settle_ms, expect), vars_)
        except DeviceGone as g:
            self._gone(g, "edge", node=self.node, **ev)
        led = obs.node
        failures = [] if led == step.node else [f"led to {led or 'an unrecognised screen'}, expected {step.node}"]
        self.emit("edge", node=led, ok=not failures, failures=failures, **ev)
        self.emit_arrive(obs, edge.id)
        self.node, self.params, self.vars = led, obs.params, vars_
        if failures or obs.failures:
            raise _End("failed", [f"step {i} ({edge.id}): {f}" for f in failures + obs.failures])

    def _perturb(self, step: Step) -> None:
        m, d = self.model, self.device
        i, name = self.where["step"], step.perturb or ""
        lenient = m.perturb_rule(step.src, name)[1]
        ev = dict(perturb=name, lenient=True if lenient else None)
        self.steps_run = i + 1
        before_node, before = self.node, dict(self.params)
        if step.node != step.src:
            return self._perturb_elsewhere(step, lenient, ev)
        try:
            try:
                d.perturb(name)
            except Unsupported as e:
                self.run.unsupported(self.scene.id, self.walk.id, name, step.node, str(e))
                return
            after = self.observe(stable_screen(d, m.oracles.settle_ms), self.vars)
            # Read the whole page while the setting is still applied, then again after it is undone. A lenient
            # perturbation is not compared while applied (the screen is laid out differently): only alive and not
            # some other verified node.
            if not lenient:
                after = self._judged(after, before_node, before)
            d.perturb(name, restore=True)
            restored = self.observe(stable_screen(d, m.oracles.settle_ms), self.vars)
            restored = self._judged(restored, before_node, before)
        except DeviceGone as g:
            self._gone(g, "perturb", node=before_node, **ev)
        except DeviceError as e:
            self.emit("perturb", node=before_node, ok=False, failures=[str(e)], **ev)
            raise _End("failed", [f"step {i} (perturb {name}): {e}"]) from None
        failures: list[str] = []
        if lenient:
            failures.extend(self._lenient_failures(after, before_node, name))
        for label, o in (("under", after), ("after restoring", restored)):
            if lenient and o is after:
                continue
            if o.node != before_node:
                failures.append(f"{label} {name} the app shows {o.node or 'an unrecognised screen'}, not {before_node}")
            elif o.params != before:
                failures.append(f"{label} {name} {before_node}'s parameters went from {before} to {o.params}")
            failures.extend(f"{label} {name}: {f}" for f in o.failures)
        self.emit("perturb", node=before_node, ok=not failures, failures=failures, **ev)
        if not lenient:
            self.emit_arrive(after, f"perturb:{name}")
        self.emit_arrive(restored, f"perturb:{name}")
        self.node, self.params = restored.node, restored.params
        if failures:
            raise _End("failed", [f"step {i} (perturb {name}): {f}" for f in failures])

    def _lenient_failures(self, o: "_Obs", expected: str, name: str) -> list[str]:
        """The reduced rules for a screen read while a lenient perturbation is applied: the app is alive (a crash or a
        log line the oracle fails on), and if a node is recognised it is not another verified one. An unrecognised
        screen, other parameter classes and failing checks are all acceptable."""
        out = [f"under {name}: {f}" for f in o.failures if f.startswith("log:")]
        if o.node == EXIT:
            out.append(f"under {name} the app has gone")
        elif o.node is not None and o.node != expected and not self.model.nodes[o.node].pending:
            out.append(f"under {name} the app shows {o.node}, not {expected}")
        return out

    def _judged(self, o: "_Obs", expected: str, before: dict) -> "_Obs":
        return self._look_further(o, expected) if (o.node != expected or o.params != before or o.failures) else o

    def _look_further(self, o: "_Obs", expected: str) -> "_Obs":
        """Judges a perturbed screen on the whole page, not only what fits on it. Only the screen as first read can fail
        to show the node, its parameters or its checks because they moved below the fold; a node that is really gone or
        a state that really changed reads the same way on the whole page. The device is left where it was."""
        try:
            page = _whole_page(self.device, o.screen)
        except DeviceError:
            return o
        m = self.model
        node, hits = m.identify(page, self.ctx)
        if node != expected:
            return o
        params, assumed = m.observe_params(node, page, self.ctx, self.vars)
        failures = [f for f in o.failures if f.startswith("log:")]
        failures += m.failed_checks(node, page, self.ctx, self.vars, params)
        return _Obs(o.screen, node, hits, params, assumed, failures, o.fingerprint)

    def _perturb_elsewhere(self, step: Step, lenient: bool, ev: dict) -> None:
        """A perturbation the model says leads to another node (a killed process returns to sign-in): the screen must
        be that node afterwards and pass its checks (a lenient one is only held to the reduced rules while applied).
        The device's setting is then restored and the expected node must still be shown. The walk ends here."""
        m, d = self.model, self.device
        i, name = self.where["step"], step.perturb or ""
        self.steps_run = i + 1
        src, dest = self.node, step.node
        restored = None
        try:
            try:
                d.perturb(name)
            except Unsupported as e:
                self.run.unsupported(self.scene.id, self.walk.id, name, step.src, str(e))
                return
            expect = self._arrived(dest, self.vars) if self.run.options.early_arrival and not lenient else None
            after = self.observe(stable_screen(d, m.oracles.settle_ms, expect), self.vars)
            applied: list[str] = []
            if lenient:
                applied = self._lenient_failures(after, dest, name)
            elif after.node != dest:
                applied = [f"after {name} the app shows {after.node or 'an unrecognised screen'}, expected {dest}"]
            else:
                applied = [f"after {name}: {f}" for f in after.failures]
            d.perturb(name, restore=True)
            if not applied:  # a failure already reported is not reported twice
                restored = self.observe(stable_screen(d, m.oracles.settle_ms, self._arrived(dest, self.vars)), self.vars)
        except DeviceGone as g:
            self._gone(g, "perturb", node=src, **ev)
        except DeviceError as e:
            self.emit("perturb", node=src, ok=False, failures=[str(e)], **ev)
            raise _End("failed", [f"step {i} (perturb {name}): {e}"]) from None
        failures = list(applied)
        if restored is not None:
            if restored.node != dest:
                failures.append(f"after restoring {name} the app shows {restored.node or 'an unrecognised screen'}, "
                                f"expected {dest}")
            else:
                failures.extend(f"after restoring {name}: {f}" for f in restored.failures)
        self.emit("perturb", node=src, ok=not failures, failures=failures, **ev)
        shown = after if (not lenient or after.node == dest or restored is None) else restored
        if lenient and shown is after and after.node != dest:
            pass  # a lenient read that is not the destination has no arrival to record
        else:
            self.emit_arrive(shown, f"perturb:{name}")
        last = restored or after
        self.node, self.params = last.node, last.params
        if failures:
            raise _End("failed", [f"step {i} (perturb {name}): {f}" for f in failures])

    def _verify(self) -> None:
        env = command_env(self.model, self.ctx, self.extra)
        for cmd in self.model.scene.verify:
            c = self.model.fmt(cmd, self.ctx, self.extra)
            rc, tail = run_command(c, self.model.root, env,
                                   os.path.join(self.run.out, "logs", f"{self.scene.id}-{self.walk.id}-verify.log"))
            if rc != 0:
                self.where = {"step": "verify", "detail": c}
                raise _End("failed", [f"verify {c!r} exited {rc}: {tail}"])

    def write_bundle(self, status: str, failures: list[str]) -> None:
        d = os.path.join(self.run.out, self.bundle_rel)
        self._lines()  # whatever the app logged on its way down is the evidence of a crash
        self._write_screen(self.last.screen if self.last else None)
        with open(os.path.join(d, "log.txt"), "w") as f:
            f.write("\n".join(self.log_tail) + ("\n" if self.log_tail else ""))
        last = self.last
        with open(os.path.join(d, "failure.json"), "w") as f:
            json.dump({"scene": self.scene.id, "walk": self.walk.id, "status": status, "failures": failures,
                       "contexts": self.ctx, "vars": self.vars, "step": self.where.get("step"),
                       "step_detail": self.where.get("detail"), "expected": self.expected,
                       "actual": {"node": last.node if last else None, "candidates": last.hits if last else [],
                                  "fingerprint": last.fingerprint if last else None,
                                  "activity": last.screen.activity if last else None,
                                  "params": last.params if last else None},
                       "steps_run": self.steps_run, "steps_total": len(self.walk.steps)}, f, indent=1, default=str)


# ------------------------------------------------------------------------------------------------- the run

class _Run:
    def __init__(self, model: Model, plan: Plan, options: RunOptions):
        self.model, self.plan, self.options = model, plan, options
        self.out = os.path.abspath(options.out_dir)
        self.trace_path = os.path.join(self.out, "trace.jsonl")
        self.results: list[WalkResult] = []
        self.skipped: list[str] = []
        self.timings: list[dict] = []
        self.scene_seconds: list[dict] = []  # per scene: seconds to start its services and run setup (up), stop them (down)
        self.previous_seconds: dict[str, dict[str, float]] = {}  # scene -> walk -> seconds, from the last run.json
        self.devices: dict[int, Device] = {}
        self._lock = threading.Lock()
        self._unsupported: set[str] = set()
        self.stop = threading.Event()
        self.writer: TraceWriter | None = None

    def write(self, e: Event) -> None:
        with self._lock:
            self.writer.write(e)

    def unsupported(self, scene: str, walk: str, name: str, node: str, why: str) -> None:
        """One finding per run and perturbation, whichever walk meets it first."""
        with self._lock:
            if name in self._unsupported:
                return
            self._unsupported.add(name)
            self.writer.write(Event(kind="finding", scene=scene, walk=walk, rule="unsupported-perturbation", node=node,
                                    detail=f"{name}: {why or 'this executor cannot make it'}"))

    def device(self, worker: int) -> Device:
        with self._lock:
            if worker not in self.devices:
                self.devices[worker] = self.options.device_factory(worker)
            return self.devices[worker]

    def wanted(self, scene: ScenePlan, walk: Walk) -> bool:
        only = self.options.only_walks
        return only is None or walk.id in only or f"{scene.id}/{walk.id}" in only

    def finish(self, r: WalkResult) -> None:
        with self._lock:
            self.results.append(r)
        if r.status in ("failed", "crashed") and not self.options.keep_going:
            self.stop.set()

    def blocked(self, scene: ScenePlan, walk: Walk, why: str) -> None:
        self.write(Event(kind="walk_start", scene=scene.id, walk=walk.id, contexts=scene.contexts))
        self.write(Event(kind="walk_end", scene=scene.id, walk=walk.id, status="blocked", failures=[why], steps_run=0,
                         steps_total=len(walk.steps)))
        self.finish(WalkResult(scene.id, walk.id, "blocked", [why], 0, len(walk.steps), 0.0))

    def run_walk(self, scene: ScenePlan, walk: Walk, worker: int) -> None:
        t0 = time.monotonic()
        backend = None
        if self.model.scene.per_walk:
            backend = _Backend(self, scene, worker)
            why = backend.up()
            if why:
                self.blocked(scene, walk, why)
                return
        self.write(Event(kind="walk_start", scene=scene.id, walk=walk.id, contexts=scene.contexts))
        w = None
        status, failures = "failed", []
        try:
            device = self.device(worker)
            w = _Walker(self, scene, walk, device, worker)
            status, failures = w.run_walk()
            self.timings.append({"scene": scene.id, "walk": walk.id, "worker": worker, "phases": w.timing.phases,
                                 "steps": w.timing.steps})
            if self.options.after_walk is not None and status != "crashed":
                try:
                    self.options.after_walk(device, walk, status)
                except Exception:  # a look at the screen must not change the walk's verdict
                    pass
            if status in ("failed", "crashed"):
                try:
                    w.write_bundle(status, failures)
                except Exception:  # the verdict stands even when the evidence could not be written
                    pass
        except Exception as e:  # a bug here must not lose the trace of the walks around it
            status, failures = "failed", [f"internal error: {type(e).__name__}: {e}"]
        finally:
            dev = self.devices.get(worker)
            if dev is not None:
                tc = time.monotonic()
                try:
                    dev.close()
                except Exception:
                    pass
                if w is not None:
                    w.timing.add("close", time.monotonic() - tc)
            if backend:
                backend.down()
        steps_run = w.steps_run if w else 0
        self.write(Event(kind="walk_end", scene=scene.id, walk=walk.id, status=status, failures=failures,
                         steps_run=steps_run, steps_total=len(walk.steps)))
        self.finish(WalkResult(scene.id, walk.id, status, failures, steps_run, len(walk.steps),
                               round(time.monotonic() - t0, 3)))

    def _longest_first(self, scene: ScenePlan, walks: list[Walk]) -> list[Walk]:
        """The longest walks start first, so the last ones to finish are short: with several workers the run ends
        when the busiest does. How long a walk takes is what the previous run in this folder measured, else its step
        count. Only the order the workers pick walks in changes, never what a walk does."""
        before = self.previous_seconds.get(scene.id, {})
        if not all(before.get(w.id) for w in walks):
            before = {}  # seconds and step counts are not comparable: all or nothing
        return sorted(walks, key=lambda w: -(before.get(w.id) or len(w.steps)))

    def run_scene(self, scene: ScenePlan) -> None:
        walks = [w for w in scene.walks if self.wanted(scene, w)]
        if not walks:
            return
        backend = None
        if not self.model.scene.per_walk:
            backend = _Backend(self, scene, 0)
            tu = time.monotonic()
            why = backend.up()
            self.scene_seconds.append({"scene": scene.id, "up": round(time.monotonic() - tu, 3)})
            if why:
                for w in walks:
                    self.blocked(scene, w, why)
                return
        try:
            todo: queue.Queue = queue.Queue()
            for w in self._longest_first(scene, walks):
                todo.put(w)

            def work(worker: int):
                while not self.stop.is_set():
                    try:
                        walk = todo.get_nowait()
                    except queue.Empty:
                        return
                    self.run_walk(scene, walk, worker)

            n = max(1, min(self.options.jobs, len(walks)))
            if n == 1:
                work(0)
            else:
                threads = [threading.Thread(target=work, args=(i,), name=f"nines-worker-{i}") for i in range(n)]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join()
            left = []
            while not todo.empty():
                left.append(todo.get_nowait())
            self.skipped.extend(f"{scene.id}/{w.id}" for w in walks if w in left)  # in the plan's order
        finally:
            if backend:
                td = time.monotonic()
                backend.down()
                if self.scene_seconds and self.scene_seconds[-1]["scene"] == scene.id:
                    self.scene_seconds[-1]["down"] = round(time.monotonic() - td, 3)


def timing_summary(timings: list[dict], results: list[WalkResult], scenes: list[dict] | None = None) -> dict:
    """The `timing` block of run.json: seconds per phase over all walks (device-seconds, so more than the wall time
    when workers overlap), per walk, and the ten slowest steps."""
    total: dict[str, float] = {}
    per_walk = []
    slow = []
    secs = {(r.scene, r.walk): r.seconds for r in results}
    for t in timings:
        for k, v in t["phases"].items():
            total[k] = total.get(k, 0.0) + v
        per_walk.append({"scene": t["scene"], "walk": t["walk"], "seconds": secs.get((t["scene"], t["walk"])),
                         "phases": {k: round(v, 3) for k, v in sorted(t["phases"].items(), key=lambda kv: -kv[1])}})
        slow.extend({"scene": t["scene"], "walk": t["walk"], **st} for st in t["steps"])
    slow.sort(key=lambda st: -st["seconds"])
    edges: dict[str, dict] = {}
    for st in slow:
        e = edges.setdefault(st["step"].split(" ", 1)[-1], {"count": 0, "seconds": 0.0, "phases": {}})
        e["count"] += 1
        e["seconds"] += st["seconds"]
        for k, v in st["phases"].items():
            e["phases"][k] = e["phases"].get(k, 0.0) + v
    edges = {k: {"count": v["count"], "seconds": round(v["seconds"], 3),
                 "phases": {p: round(x, 3) for p, x in sorted(v["phases"].items(), key=lambda kv: -kv[1])}}
             for k, v in sorted(edges.items(), key=lambda kv: -kv[1]["seconds"])}
    return {"phases": {k: round(v, 3) for k, v in sorted(total.items(), key=lambda kv: -kv[1])},
            "scenes": scenes or [], "walks": per_walk, "slowest_steps": slow[:10], "edges": edges}


def run_plan(model: Model, plan: Plan, options: RunOptions) -> RunResult:
    """Runs every scene of the plan, one after the other, and each scene's walks on up to `jobs` devices at once."""
    run = _Run(model, plan, options)
    os.makedirs(os.path.join(run.out, "logs"), exist_ok=True)
    os.makedirs(os.path.join(run.out, "bundles"), exist_ok=True)
    if os.path.exists(run.trace_path):
        os.remove(run.trace_path)  # this folder holds one run
    if os.path.isdir(os.path.join(run.out, "bundles")):
        for d in os.listdir(os.path.join(run.out, "bundles")):
            shutil.rmtree(os.path.join(run.out, "bundles", d), ignore_errors=True)
    try:
        with open(os.path.join(run.out, "run.json")) as f:
            for w in json.load(f).get("walks", []):
                if w.get("status") == "passed" and w.get("seconds"):
                    run.previous_seconds.setdefault(w["scene"], {})[w["walk"]] = float(w["seconds"])
    except (OSError, ValueError, AttributeError, KeyError):
        pass
    t0 = time.monotonic()
    run.writer = TraceWriter(run.trace_path)
    try:
        for scene in plan.scenes:
            if run.stop.is_set():
                run.skipped.extend(f"{scene.id}/{w.id}" for w in scene.walks if run.wanted(scene, w))
                continue
            run.run_scene(scene)
    finally:
        for dev in run.devices.values():
            try:
                dev.close()
            except Exception:
                pass
        run.writer.close()
    order = {(s.id, w.id): (si, wi) for si, s in enumerate(plan.scenes) for wi, w in enumerate(s.walks)}
    results = sorted(run.results, key=lambda r: order.get((r.scene, r.walk), (0, 0)))
    ok = not any(r.status in ("failed", "crashed") for r in results)
    with open(os.path.join(run.out, "run.json"), "w") as f:
        json.dump({"ok": ok, "model_digest": model.digest(), "plan_model_digest": plan.model_digest,
                   "seconds": round(time.monotonic() - t0, 3), "skipped": run.skipped,
                   "walks": [dataclasses.asdict(r) for r in results],
                   "timing": timing_summary(run.timings, results, run.scene_seconds)}, f, indent=1)
    return RunResult(results, run.trace_path, ok)
