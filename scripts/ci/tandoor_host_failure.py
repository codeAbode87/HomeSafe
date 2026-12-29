"""Summarize a failed native host run without printing any report text."""
import json
from pathlib import Path
import sys


def summary(path):
    try:
        with path.open("rb") as report:
            raw = report.read(16 * 1024 * 1024 + 1)
        if not raw:
            return "no report"
        if len(raw) > 16 * 1024 * 1024:
            return "report too large"
        data = json.loads(raw)
    except OSError:
        return "report unavailable"
    except (ValueError, RecursionError):
        return "invalid report"
    if (not isinstance(data, dict) or data.get("ok") is not False
            or not all(isinstance(data.get(key), list) for key in ("failures", "broken", "modules"))
            or type(data.get("failed")) is not int or data["failed"] != len(data["failures"])):
        return "unexpected report"
    return (f"failed cases={len(data['failures'])} broken steps={len(data['broken'])} "
            f"reported modules={len(data['modules'])}")


if __name__ == "__main__":
    print("Native host tests failed:", summary(Path(sys.argv[1])))
