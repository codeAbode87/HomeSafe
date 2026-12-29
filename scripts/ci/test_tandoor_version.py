"""Every workflow and script must build the Tandoor revision in tandoor.version."""
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
PIN = re.compile(r"""(?:ENGINE_SHA|TANDOOR_REV)(?::| =) ["']?([0-9a-f]{40})\b"""
                 r"""|repository: aglose/tandoor\n +ref: ([0-9a-f]{40})\b"""
                 r"""|rev-parse HEAD\)" = ([0-9a-f]{40})\b""")


class TandoorVersionTest(unittest.TestCase):
    def test_every_pin_matches(self):
        pins = {}
        for path in (*(ROOT / ".github/workflows").glob("*.yml"), *(ROOT / "scripts/ci").glob("tandoor_*.py")):
            text = path.read_text()
            found = [next(filter(None, match)) for match in PIN.findall(text)]
            if "repository: aglose/tandoor" in text:
                self.assertTrue(found, f"{path.name} checks out Tandoor without a full commit ID")
            for pin in found:
                pins.setdefault(pin, set()).add(path.name)
        self.assertEqual(set(pins), {(ROOT / "tandoor.version").read_text().strip()}, f"Tandoor revisions differ: {pins}")


if __name__ == "__main__":
    unittest.main()
