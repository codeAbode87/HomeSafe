"""Enable Google Services in a disposable locked model only for a debug client."""
import json
from pathlib import Path

from scripts.ci.tandoor_services_mode import stage
from scripts.ci.tandoor_services_overlay import apply


OVERLAY = Path(__file__).resolve().with_name("tandoor_services_overlay.json")


def _overlay():
    if OVERLAY.is_symlink() or not OVERLAY.is_file() or OVERLAY.stat().st_nlink != 1:
        raise ValueError("Expected a regular Google Services overlay")
    raw = OVERLAY.read_bytes()
    overlay = json.loads(raw.decode("utf-8"))
    # Canonical encoding disallows repeated keys, including escaped aliases.
    if raw != (json.dumps(overlay, indent=2, sort_keys=True) + "\n").encode():
        raise ValueError("Expected canonical Google Services overlay")
    return overlay


def stage_locked(source: Path, project: Path) -> str:
    """Use a fresh project for every invocation. Discard it after any failure."""
    mode = stage(source, project)
    if mode == "debug":
        try:
            # apply checks both complete model digests before replacing either file.
            apply(project, _overlay())
        except (OSError, ValueError, RuntimeError, TypeError):
            (project / "androidApp/google-services.json").unlink(missing_ok=True)
            raise ValueError("Cannot apply the locked Google Services overlay") from None
    return mode
