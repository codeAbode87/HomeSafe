"""Compare stable desktop journey checkpoints with the last successful main run."""
from pathlib import Path
import shutil

from PIL import Image, ImageChops

source = Path("app/build/journeys/DesktopBreakpointJourneyTest.checkWindow")
previous = Path("build/previous-journeys")
current = Path("build/current-journeys")
diffs = Path("build/journey-diffs")
current.mkdir(parents=True, exist_ok=True)
diffs.mkdir(parents=True, exist_ok=True)
for width in (360, 740, 839, 840, 900, 1440):
    for screen in ("sign-in", "settings"):
        name = f"{screen}-{width}.png"
        # Fail on missing captures even when the screenshot helper swallowed an exception.
        (capture,) = source.glob(f"*-{name}")
        after = Image.open(capture).convert("RGB")
        if after.width != width:
            raise ValueError(f"{name} has unexpected dimensions {after.size}")
        shutil.copyfile(capture, current / name)
        if not (previous / name).exists():
            print(f"New checkpoint — {name}")
            continue
        before = Image.open(previous / name).convert("RGB")
        if before.size != after.size:
            print(f"::warning::{name} resized from {before.size} to {after.size}")
            continue
        delta = ImageChops.difference(before, after)
        if delta.getbbox():
            print(f"::notice::{name} changed. Review before, after and pixel differences in desktop-journeys.")
            strip = Image.new("RGB", (3 * width, after.height))
            for index, frame in enumerate((before, after, delta)):
                strip.paste(frame, (width * index, 0))
            strip.save(diffs / name)
