"""Pin what the merged release manifest asks for and exposes.

androidApp/release-manifest.txt lists every permission, HomeSafe's own components and every
exported one, whichever library it came from. A build that differs is refused until that file
is changed too, so a dependency update cannot add a permission or an entry point unnoticed.
"""
from pathlib import Path
import re

EXPECTED = Path(__file__).resolve().parents[2] / "androidApp/release-manifest.txt"
PACKAGE = "com.meticulouscreations.homesafe."
COMPONENTS = ("activity", "activity-alias", "service", "receiver", "provider")


def surface(manifest):
    """The lines for a manifest element tree whose attribute names have no namespace."""
    package = manifest.get("package")
    nodes = [node for node in manifest if node.tag.startswith(("uses-permission", "permission"))]
    nodes += [node for node in manifest.iterfind("application/*") if node.tag in COMPONENTS
              and (node.get("exported") == "true" or node.get("name").startswith(PACKAGE))]
    lines = set()
    for node in nodes:
        name = node.get("name")
        if name == package + ".DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION":
            name = name.replace(package, "${applicationId}")
        flags = ["disabled"] * (node.get("enabled") == "false") + ["exported"] * (node.get("exported") == "true")
        lines.add(" ".join([node.tag, name, *flags, *filter(None, [node.get("permission")])]))
    return lines


def differences(manifest):
    """Lines to remove from and add to release-manifest.txt. None means the manifest is as pinned."""
    expected = {line for line in EXPECTED.read_text().splitlines() if line and not line.startswith("#")}
    actual = surface(manifest)
    if not all(re.fullmatch(r"[\w.${} -]+", line, re.ASCII) for line in actual):
        raise ValueError("Unexpected characters in a manifest name")
    return [f"- {line}" for line in sorted(expected - actual)] + [f"+ {line}" for line in sorted(actual - expected)]
