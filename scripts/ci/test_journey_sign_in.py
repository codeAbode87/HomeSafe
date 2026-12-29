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

    def test_session_focus_survives_keyboard_resize_on_both_sign_ins(self):
        model = load_model(str(ROOT / "journeys/session.yaml"))
        edges = {edge.id: edge for edge in model.edges}
        self.assertEqual((edges["lose_process"].src, edges["lose_process"].dst), ("settings", "locked"))
        self.assertEqual(edges["lose_process"].do[0].args["command"], "process-death")
        for edge, start, username, password in (
            ("submit_with_keyboard", "signed_out", "admin", "correct-horse"),
            ("switch_accounts", "locked", "viewer", "just-looking"),
        ):
            with self.subTest(edge=edge):
                plan = edges[edge]
                self.assertEqual((plan.src, plan.dst), (start, "home"))
                self.assertEqual(plan.do[-1].args["timeout_ms"], 30000)
                self.assertEqual(plan.do[-1].args["present"].id, "home_feed")
                fields = ("sign_in_server_url", "sign_in_username", "sign_in_password", "sign_in_connect")
                device = ApksimDevice()
                focus = None
                keyboard = False
                events = []

                def layout():
                    if focus == "sign_in_connect":
                        return screen("home_feed")
                    # A tap sampled before the keyboard opened would now hit a different field.
                    top = 0 if keyboard else 200
                    return Screen("MainActivity", [UiNode(0, "View", rid, "cv",
                                  (0, top + n * 100, 100, top + (n + 1) * 100))
                                  for n, rid in enumerate(fields)])

                def send(command):
                    nonlocal focus, keyboard
                    verb, _, value = command.partition(" ")
                    if verb == "tap":
                        point = tuple(map(int, value.split()))
                        focus = next(n.rid for n in layout().nodes if n.centre() == point)
                        events.append(("tap", focus))
                    elif verb == "keyboard":
                        keyboard = value in ("soft on", "show")
                        events.append((value, focus))
                    elif verb == "type":
                        events.append(("type", focus, value, keyboard))
                    else:
                        self.assertEqual(verb, "key")
                    return "ok"

                with patch.object(device, "_send", side_effect=send), patch.object(device, "screen", side_effect=layout), \
                        patch("nines.runner._sleep"):
                    for action in plan.do:
                        perform(device, action, model, {}, {})
                prefix = []
                if start == "signed_out":
                    prefix = [("tap", fields[0]), ("type", fields[0], "http://localhost:8971", False)]
                self.assertEqual(events, prefix + [
                    ("tap", fields[1]), ("type", fields[1], username, False),
                    ("tap", fields[2]), ("soft on", fields[2]), ("show", fields[2]),
                    ("type", fields[2], password, True), ("hide", fields[2]), ("soft off", fields[2]),
                    ("tap", fields[3]),
                ])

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
