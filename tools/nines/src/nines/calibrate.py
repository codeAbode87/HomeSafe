"""Calibration: turn coverage into a measured detection rate. Seeded faults ("mutants") are run against the plan; a
mutant is detected when the run fails. Also the ledger of bugs that escaped to users, filed by the level that would
have caught them."""
from __future__ import annotations

import datetime
import math
import os
import subprocess
from dataclasses import dataclass
from typing import Callable

import yaml

from .obligations import LEVELS

ESCAPE_LEVELS = LEVELS + ("none",)


class CalibrationError(ValueError):
    pass


def wilson_lower(detected: int, total: int, z: float = 1.96) -> float:
    """Lower bound of the Wilson score interval: a small sample must not look like a guarantee."""
    if total <= 0:
        return 0.0
    p = detected / total
    z2 = z * z
    centre = p + z2 / (2 * total)
    margin = z * math.sqrt(p * (1 - p) / total + z2 / (4 * total * total))
    return max(0.0, (centre - margin) / (1 + z2 / total))


def nines(detected: int, total: int) -> float | None:
    """-log10(1 - d). With every mutant caught the rate is 1 and the log is infinite, but n mutants can show no more
    than log10(n), so that is the cap."""
    if total <= 0:
        return None
    if detected >= total:
        return math.log10(total)
    return -math.log10(1 - detected / total) + 0.0  # + 0.0: no "-0.0" for a detection rate of zero


# ------------------------------------------------------------------------------------------------------ mutants

@dataclass
class Mutant:
    id: str
    description: str = ""
    apk: str | None = None  # absolute once loaded
    build: str | None = None
    base: str = "."  # the mutants file's folder: where `build` runs


def load_mutants(path: str) -> list[Mutant]:
    base = os.path.dirname(os.path.abspath(path))
    with open(path) as f:
        data = yaml.safe_load(f)
    if data is None:
        return []
    if not isinstance(data, list):
        raise CalibrationError(f"{path}: expected a list of mutants")
    out, seen = [], set()
    for i, d in enumerate(data):
        if not isinstance(d, dict) or not d.get("id"):
            raise CalibrationError(f"{path}: mutant #{i + 1} needs an id")
        mid = str(d["id"])
        if mid in seen:
            raise CalibrationError(f"{path}: duplicate mutant id {mid!r}")
        seen.add(mid)
        if bool(d.get("apk")) == bool(d.get("build")):
            raise CalibrationError(f"{path}: mutant {mid!r} needs exactly one of apk and build")
        apk = d.get("apk")
        if apk:
            apk = str(apk)
            apk = apk if os.path.isabs(apk) else os.path.normpath(os.path.join(base, apk))
        out.append(Mutant(mid, str(d.get("description", "")), apk, d.get("build"), base))
    return out


def _build(m: Mutant) -> str:
    proc = subprocess.run(m.build, shell=True, cwd=m.base, capture_output=True, text=True)
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout).strip().splitlines()[-1:] or [""]
        raise CalibrationError(f"build exited {proc.returncode}: {tail[0]}")
    lines = [l.strip() for l in proc.stdout.splitlines() if l.strip()]
    if not lines:
        raise CalibrationError("build printed no APK path")
    return lines[-1] if os.path.isabs(lines[-1]) else os.path.normpath(os.path.join(m.base, lines[-1]))


def calibrate(mutants: list[Mutant], run_fn: Callable[[str, str], bool], out_dir: str) -> dict:
    """run_fn(apk, out_dir) is True when the run passed, i.e. the mutant survived. A mutant that cannot be built or
    run says nothing about detection, so it is listed with its error and kept out of the totals."""
    rows, detected, total = [], 0, 0
    for m in mutants:
        row = {"id": m.id, "description": m.description, "detected": None, "error": None}
        try:
            apk = _build(m) if m.build else m.apk
            if not os.path.exists(apk):
                raise CalibrationError(f"no APK at {apk}")
            mdir = os.path.join(out_dir, m.id)
            os.makedirs(mdir, exist_ok=True)
            row["detected"] = not run_fn(apk, mdir)
        except Exception as e:  # a broken mutant must not stop the others
            row["error"] = str(e) or type(e).__name__
        if row["error"] is None:
            total += 1
            detected += bool(row["detected"])
        rows.append(row)
    return {"mutants": rows, "total": total, "detected": detected,
            "rate": detected / total if total else None,
            "wilson_lower": wilson_lower(detected, total) if total else None,
            "nines": nines(detected, total)}


# ------------------------------------------------------------------------------------------------------ escapes

def load_escapes(path: str) -> list[dict]:
    with open(path) as f:
        data = yaml.safe_load(f)
    if data is None:
        return []
    if not isinstance(data, list):
        raise CalibrationError(f"{path}: expected a list of escapes")
    out, seen = [], set()
    for i, d in enumerate(data):
        if not isinstance(d, dict):
            raise CalibrationError(f"{path}: entry #{i + 1} is not a mapping")
        for key in ("id", "title", "level"):
            if d.get(key) in (None, ""):
                raise CalibrationError(f"{path}: entry #{i + 1} needs {key}")
        # `level: none` is a string, but `level: null` or `~` is None and is caught above as missing.
        level = str(d["level"])
        if level not in ESCAPE_LEVELS:
            raise CalibrationError(f"{path}: escape {d['id']!r} has level {level!r}; use one of "
                                   f"{', '.join(ESCAPE_LEVELS)}")
        if d["id"] in seen:
            raise CalibrationError(f"{path}: duplicate escape id {d['id']!r}")
        seen.add(d["id"])
        e = dict(d)
        e["level"] = level
        if isinstance(e.get("date"), (datetime.date, datetime.datetime)):
            e["date"] = e["date"].isoformat()
        out.append(e)
    return out


def summarise_escapes(escapes: list[dict]) -> dict:
    by_level = {l: 0 for l in ESCAPE_LEVELS}
    for e in escapes:
        if e.get("level") not in by_level:
            raise CalibrationError(f"escape {e.get('id')!r} has level {e.get('level')!r}")
        by_level[e["level"]] += 1
    return {"total": len(escapes), "by_level": by_level, "model_gaps": by_level["none"]}
