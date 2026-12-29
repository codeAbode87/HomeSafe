"""Exercise the pinned Nines runner against the two stages of HomeSafe sign-in."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/nines/src"))
from nines.model import load_model
from nines.devices.apksim import ApksimDevice
from nines.runner import StepFailed, perform
from nines.tree import Screen, UiNode


def screen(*ids):
    return Screen("MainActivity", [UiNode(0, "View", rid, "v", (0, 0, 100, 100)) for rid in ids])


class JourneySignInTest(unittest.TestCase):
    def test_grants_local_network_before_connecting_with_external_network_blocked(self):
        for name in ("nines", "session"):
            with self.subTest(name=name):
                model = load_model(str(ROOT / f"journeys/{name}.yaml"))
                self.assertIn("--no-network", model.scene.launch_options)
                device = ApksimDevice()
                with patch.object(device, "_send", return_value="ok") as send:
                    perform(device, model.scene.start[0], model, {}, {})
                    send.assert_called_once_with("permission grant ACCESS_LOCAL_NETWORK")

    def test_sign_in_waits_past_the_loading_shell(self):
        model = load_model(str(ROOT / "journeys/nines.yaml"))
        reconnect = next(edge for edge in model.edges if edge.id == "sign_in.connect")
        for name, actions in (("start", model.scene.start), ("reconnect", reconnect.do)):
            with self.subTest(name=name):
                device = Mock()
                device.screen.side_effect = [
                    screen("shell_menu", "bottom_nav_home"),
                    screen("shell_menu", "bottom_nav_home", "home_feed"),
                ]
                perform(device, actions[-1], model, {}, {})
                self.assertEqual(device.screen.call_count, 2)

    def test_unavailable_permission_control_fails_setup(self):
        model = load_model(str(ROOT / "journeys/nines.yaml"))
        device = ApksimDevice()
        with patch.object(device, "_send", return_value="unknown command"):
            with self.assertRaisesRegex(StepFailed, "unknown command"):
                perform(device, model.scene.start[0], model, {}, {})

    def test_permanent_loading_shell_times_out(self):
        model = load_model(str(ROOT / "journeys/nines.yaml"))
        device = Mock()
        device.screen.return_value = screen("shell_menu", "bottom_nav_home")
        with patch("nines.runner.time.monotonic", side_effect=[0, 31]):
            with self.assertRaisesRegex(StepFailed, "absent after 30000 ms"):
                perform(device, model.scene.start[-1], model, {}, {})
