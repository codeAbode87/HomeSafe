"""What scripts/ci/ios_on_linux.py makes of the test executable's and the runner's answers."""
from pathlib import Path
import contextlib
import importlib.util
import plistlib
import re
import sys
import tempfile
import unittest
from unittest import mock

spec = importlib.util.spec_from_file_location("ios_on_linux", Path(__file__).with_name("ios_on_linux.py"))
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)

LIST = """[apksim] data slot /root/data pid 1
a.FirstTest.
  one
  two
a.uitest.ScreenTest.
  draws
a.EmptyTest.
[apksim] exit 0: the app's main returned
"""


def lines(*events):
    return "".join(f"##teamcity[{event}]\n" for event in events)


class ListTest(unittest.TestCase):
    def test_the_classes_and_their_tests_are_read(self):
        self.assertEqual(script.listed(LIST), {"a.FirstTest": ["one", "two"], "a.uitest.ScreenTest": ["draws"]})

    def test_every_class_is_in_exactly_one_part(self):
        classes = {f"a.C{i}Test": ["x"] * (i % 7 + 1) for i in range(40)} | {f"a.uitest.S{i}Test": ["x"] for i in range(6)}
        parts = script.split(classes, 4)
        self.assertEqual(len(parts), 4)
        self.assertEqual(sorted(name for part in parts for name in part), sorted(classes))
        self.assertLessEqual(max(sum(".uitest." in name for name in part) for part in parts), 2)

    def test_no_part_is_empty(self):  # an empty filter would run everything
        self.assertEqual(script.split({"a.OneTest": ["x"]}, 4), [["a.OneTest"]])


class OutcomeTest(unittest.TestCase):
    def test_each_test_has_its_outcome(self):
        found = script.outcomes(lines(
            "testSuiteStarted name='a.FirstTest' locationHint='ktest:suite://a.FirstTest'",
            "testStarted name='passes' locationHint='x'", "testFinished name='passes' duration='1'",
            "testStarted name='fails' locationHint='x'",
            "testFailed name='fails' message='Expected <|[1|]>, it|'s <2>' details='at a|nat b'", "testFinished name='fails' duration='1'",
            "testIgnored name='skipped'",
            "testSuiteFinished name='a.FirstTest'",
            "testSuiteStarted name='a.LastTest'", "testStarted name='crashes'"))
        self.assertEqual(found, {
            "a.FirstTest.passes": "passed",
            "a.FirstTest.fails": "Expected <[1]>, it's <2>\nat a\nat b",
            "a.FirstTest.skipped": "ignored",
            "a.LastTest.crashes": "the run ended during this test"})


class RunTest(unittest.TestCase):
    def test_runner_output_cannot_split_a_test_result(self):
        # Docker can write stderr between a TeamCity message and its newline, or inside the message.
        start = lines("testSuiteStarted name='a.Test'", "testStarted name='passes'", "testFinished name='passes' duration='0'")
        end = lines("testStarted name='fails'", "testFailed name='fails' message='wrong'", "testFinished name='fails'")
        first, last = end.split("wrong")
        diagnostic = "[apksim] exit 0: the app's main returned\n"
        emit = """
import os, sys
for fd, text in zip((1, 2, 1, 2, 1), sys.argv[1:]):
    os.write(fd, text.encode())
"""
        command = [sys.executable, "-c", emit, start[:-1], diagnostic, "\n" + first, "[app] log message\n", "wrong" + last]
        with tempfile.TemporaryDirectory() as out, mock.patch.object(script, "container", return_value=command):
            log = Path(out) / "tests-0.log"
            results, status = script.run_part("image", Path("Tests.app"), ["a.Test"], log, 10)
            self.assertEqual(status, 0)
            self.assertEqual(results, {"a.Test.passes": "passed", "a.Test.fails": "wrong"})
            self.assertEqual(log.read_text(), start + end)
            self.assertIn(diagnostic, log.with_suffix(".stderr.log").read_text())

    def run_with(self, part, listing=LIST, status=0):
        with tempfile.TemporaryDirectory() as out, \
                mock.patch.object(script.subprocess, "run", return_value=mock.Mock(stdout=listing, returncode=status)), \
                mock.patch.object(script, "run_part", side_effect=part):
            return script.run_tests("image", Path("Tests.app"), Path(out), 1, 1)

    def test_a_diagnostic_cannot_add_tests_to_the_listing(self):
        command = [sys.executable, "-c", "import sys; print('a.Test.'); print('  one', flush=True); print('  diagnostic', file=sys.stderr)"]
        with tempfile.TemporaryDirectory() as out, mock.patch.object(script, "container", return_value=command), \
                mock.patch.object(script, "run_part", return_value=({"a.Test.one": "passed"}, 0)):
            results, problems = script.run_tests("image", Path("Tests.app"), Path(out), 1, 1)
            self.assertEqual((results, problems), ({"a.Test.one": "passed"}, []))
            self.assertEqual((Path(out) / "list.stderr.log").read_text(), "  diagnostic\n")

    def test_a_test_that_never_ran_is_not_a_pass(self):
        results, problems = self.run_with(lambda *_: ({"a.FirstTest.one": "passed"}, 0))
        self.assertEqual(results, {"a.FirstTest.one": "passed", "a.FirstTest.two": "never ran", "a.uitest.ScreenTest.draws": "never ran"})
        self.assertEqual(problems, [])

    def test_a_crash_after_the_last_test_counts(self):
        _, problems = self.run_with(lambda *_: ({"a.FirstTest.one": "passed"}, 134))
        self.assertIn("exit 134", problems[0])

    def test_a_failed_test_explains_the_exit_status_itself(self):
        self.assertEqual(self.run_with(lambda *_: ({"a.FirstTest.one": "wrong"}, 1))[1], [])

    def test_an_executable_that_does_not_start_is_a_problem(self):
        self.assertEqual(len(self.run_with(None, listing="[apksim] exit 2", status=2)[1]), 1)
        self.assertEqual(len(self.run_with(None, listing="")[1]), 1)


class StringTest(unittest.TestCase):
    def test_the_arguments_go_in_their_places(self):
        self.assertEqual(script.string("camera_action_clip_description", "Back Yard"), "Clip a video from Back Yard")
        self.assertEqual(script.plural("settings_cameras_summary_all", 3, 3), "Detection on for all 3 cameras")
        self.assertEqual(script.plural("settings_cameras_summary_all", 1, 1), "Detection on for 1 camera")

    def test_a_key_that_is_gone_is_an_error(self):
        with self.assertRaises(KeyError):
            script.string("no_such_key")


class NodesTest(unittest.TestCase):
    def test_what_the_runner_answers_is_read(self):
        found = script.nodes('[48,-5,738,1133] clickable offscreen text="Say \\"hi; [1,2,3,4] \\\\" id="a_b" role="Button" actions="click" ; '
                             '[0,0,786,1704] id="home_feed" role="AccessibilityElement" ; [1,2,3,4] clickable role="Button" actions="click" ; ')
        self.assertEqual([(node.left, node.top, node.right, node.bottom, node.offscreen) for node in found],
                         [(48, -5, 738, 1133, True), (0, 0, 786, 1704, False), (1, 2, 3, 4, False)])
        self.assertEqual(found[0].values, {"text": 'Say "hi; [1,2,3,4] \\', "id": "a_b", "role": "Button", "actions": "click"})

    def test_only_all_of_the_words_or_the_id_are_the_node(self):
        node, = script.nodes('[0,0,1,1] text="Driveway, Connecting" id="card" ; ')
        self.assertTrue(node.is_("Driveway, Connecting") and node.is_("#card"))
        self.assertFalse(node.is_("Driveway") or node.is_("card") or node.is_("#car"))


S = script.string
PERSON = S("moments_title_in_zone", S("moments_label_person"), "porch")
NOT_NOW, BACK, CONNECT = S("connection_biometric_not_now"), S("common_back"), S("connection_connect")
NAV = ["Home", "Moments", "Settings"]
FIELDS = {"#sign_in_server_url": S("connection_server_url_placeholder"), "#sign_in_username": S("connection_username_placeholder"),
          "#sign_in_password": S("connection_password_placeholder")}


class App:
    """The runner's control channel with HomeSafe behind it, as far as the journeys go. A test breaks one thing in it."""

    def __init__(self, **answers):
        self.answers, self.commands = answers, []
        self.screens = {
            "form": [CONNECT, "#sign_in_connect", "#sign_in_apps"],
            "drawer": [S("weather_drawer_subtitle")],
            "offer": [NOT_NOW],
            "home": ["#home_feed", *script.CAMERAS, *NAV],
            "moments": [S("moments_filter_all_cameras"), PERSON, *NAV],
            "settings": [S("presence_title"), script.plural("settings_cameras_summary_all", 3, 3), *NAV],
            "camera": [BACK, "Back Yard", S("camera_action_clip_description", "Back Yard"), S("camera_previous_detection"), *NAV],
        }
        self.taps = {"#sign_in_apps": "drawer", "#sign_in_connect": "offer", NOT_NOW: "home", "Home": "home",
                     "Moments": "moments", "Settings": "settings", "Back Yard": "camera", BACK: "home"}
        self.bar = "UITabBarButton"
        self.kept = ""  # the last server signed in to
        self.launch()

    def launch(self):
        self.screen, self.typed, self.focus = "form", {"#sign_in_server_url": self.kept}, None

    def nodes(self):
        """Each thing on a line of its own."""
        found = [(what, "") for what in self.screens[self.screen]]
        if self.screen == "form":
            found += [(field, self.typed.get(field) or hint) for field, hint in FIELDS.items()]
        return found

    def __call__(self, command):
        self.commands.append(command)
        verb, _, rest = command.partition(" ")
        if verb in self.answers:
            return self.answers[verb]
        if verb == "nodes":
            return "".join(f'[0,{10 * i},100,{10 * i + 10}] ' + (f'id="{what[1:]}" ' + (f'desc="{value}" ' if value else "") if what[0] == "#" else f'text="{what}" ') + "; "
                           for i, (what, value) in enumerate(self.nodes())).rstrip()
        if verb == "viewtree":
            return "UITabBar @0,1538 786x166; " + "; ".join(
                f'  {self.bar} @0,{10 * i} 100x10 click a11y="{what}"; UITabBarButtonLabel @0,{10 * i} 100x5 text="{what}"'
                for i, (what, _) in enumerate(self.nodes()) if what in NAV)
        if verb == "tap":
            what = self.nodes()[int(rest.split()[1]) // 10][0]
            if what in FIELDS:
                self.focus = what
            elif what == CONNECT:
                raise AssertionError("tapped the words, not the button")
            else:
                if what == "#sign_in_connect":
                    self.kept = self.typed["#sign_in_server_url"]
                self.screen = self.taps.get(what, self.screen)
        elif command == "key ENTER":
            self.focus = list(FIELDS)[list(FIELDS).index(self.focus) + 1]
        elif verb == "type":
            self.typed[self.focus] = "•" * len(rest) if self.focus == "#sign_in_password" else self.typed.get(self.focus, "") + rest
        elif verb == "restart":
            self.launch()
        return {"settle": "settled", "gaps": "none", "display": "786x1704 @2x"}.get(verb, "ok")


class JourneyTest(unittest.TestCase):
    def setUp(self):
        now = iter(range(10**9))
        for name, does in (("monotonic", lambda: next(now)), ("sleep", lambda _: None)):
            patch = mock.patch.object(script.time, name, side_effect=does)
            patch.start()
            self.addCleanup(patch.stop)

    def drive(self, journey, app=None):
        app = app or App()
        screen = script.Screen(app, "/out")
        journey(screen)
        return app, screen

    def fails(self, journey, app, *words):
        with self.assertRaises(script.Failed) as raised:
            self.drive(journey, app)
        for each in words:
            self.assertIn(each, str(raised.exception))

    def test_every_journey_passes_with_a_picture_of_each_step(self):
        pictures = {script.cold_launch: ["cold-launch"], script.drawer: ["drawer"], script.sign_in: ["sign-in-filled", "home"],
                    script.tabs: ["tab-moments", "tab-settings", "tab-home"], script.camera: ["camera", "camera-back"], script.restart: ["restart"]}
        self.assertEqual(set(pictures), set(script.OFFLINE + script.SIGNED_IN))
        for journey, names in pictures.items():
            with self.subTest(journey.__name__):
                app, _ = self.drive(journey)
                for name in names:
                    self.assertIn(f"shot /out/{name}.png", app.commands)

    def test_a_form_that_offers_a_server_at_first_fails(self):
        app = App()
        app.typed["#sign_in_server_url"] = "http://example.org"
        self.fails(script.cold_launch, app, FIELDS["#sign_in_server_url"], "never came")

    def test_a_drawer_that_does_not_open_fails(self):
        app = App()
        app.taps["#sign_in_apps"] = "form"
        self.fails(script.drawer, app, S("weather_drawer_subtitle"), "never came")

    def test_words_that_were_there_before_prove_nothing(self):
        app = App()
        app.screens["form"].append(S("weather_drawer_subtitle"))
        self.fails(script.drawer, app, "was on the screen before")

    def test_a_field_with_something_else_in_it_fails(self):
        app = App()
        app.typed["#sign_in_username"] = "x"
        self.fails(script.sign_in, app, "#sign_in_username", "never had “admin”")

    def test_a_server_that_refuses_the_login_fails(self):
        app = App()
        app.taps["#sign_in_connect"] = "form"
        self.fails(script.sign_in, app, NOT_NOW, "never came", "#sign_in_connect", "never went")

    def test_a_missing_camera_fails(self):
        app = App()
        app.screens["home"].remove("Driveway")
        self.fails(script.sign_in, app, "“Driveway” never came")

    def test_a_tab_whose_page_has_nothing_from_the_server_fails(self):
        for screen, content in (("moments", PERSON), ("settings", script.plural("settings_cameras_summary_all", 3, 3))):
            app = App()
            app.screens[screen].remove(content)
            self.fails(script.tabs, app, content, "never came")

    def test_a_tab_that_does_not_open_fails(self):
        for tab, stays, names in (("Moments", "home", "#home_feed"), ("Settings", "moments", PERSON)):
            app = App()
            app.taps[tab] = stays
            self.fails(script.tabs, app, names, "never went")

    def test_a_bar_that_the_system_did_not_make_fails(self):
        app = App()
        app.bar = "AccessibilityElement"
        self.fails(script.tabs, app, "The system's tab bar has no “Moments”")

    def test_another_camera_than_the_one_tapped_fails(self):
        app = App()
        app.screens["camera"][2] = S("camera_action_clip_description", "Driveway")
        self.fails(script.camera, app, "Clip a video from Back Yard", "never came")

    def test_a_back_button_that_does_nothing_fails(self):
        app = App()
        app.taps[BACK] = "camera"
        self.fails(script.camera, app, S("camera_previous_detection"), "never went")

    def test_a_camera_without_its_recordings_fails(self):
        app = App()
        app.screens["camera"].remove(S("camera_previous_detection"))
        self.fails(script.camera, app, S("camera_previous_detection"), "never came")

    def test_a_restart_that_forgets_the_server_fails(self):
        app = App()
        with mock.patch.object(app, "launch", side_effect=lambda: (setattr(app, "kept", ""), App.launch(app))):
            self.fails(script.restart, app, script.SERVER, "never had")

    def test_a_restart_that_does_nothing_fails(self):
        self.fails(script.restart, App(restart="ok"), "#home_feed", "never went")

    def test_a_missing_picture_or_a_tap_that_is_refused_fails(self):
        self.fails(script.cold_launch, App(shot="error: no"), "No picture")
        self.fails(script.drawer, App(tap="error: no"), "could not be tapped")

    def test_the_gaps_from_before_a_restart_are_kept(self):
        _, screen = self.drive(script.restart, App(gaps="function f; UIView g"))
        self.assertEqual(screen.gaps, {"function f", "UIView g"})


class RunAppTest(unittest.TestCase):
    def run_app(self, failing=(), server=contextlib.nullcontext):
        ran = []

        def run(journey, image, app, out, online):
            ran.append((journey, online))
            return script.Journey(journey.__doc__, ["no"] if journey in failing else [], [])
        with mock.patch.object(script, "fake_server", side_effect=lambda *_: server()):
            return script.run_app("image", Path("HomeSafe.app"), Path("server"), Path("out"), run), ran

    def test_only_the_journeys_that_sign_in_have_a_server(self):
        journeys, ran = self.run_app()
        self.assertEqual(ran, [(j, False) for j in script.OFFLINE] + [(j, True) for j in script.SIGNED_IN])
        self.assertFalse(any(journey.problems for journey in journeys))

    def test_a_journey_that_fails_hides_no_other(self):
        journeys, ran = self.run_app({script.drawer, script.tabs})
        self.assertEqual(len(ran), 6)
        self.assertEqual([journey.title for journey in journeys if journey.problems], [script.drawer.__doc__, script.tabs.__doc__])

    def test_what_needs_a_login_is_not_a_pass_without_one(self):
        journeys, ran = self.run_app({script.sign_in})
        self.assertEqual(len(ran), 3)
        self.assertEqual(len(journeys), 6)
        self.assertTrue(all("Did not run" in journey.problems[0] for journey in journeys[3:]))

    def test_a_server_that_does_not_start_is_no_pass(self):
        journeys, ran = self.run_app(server=mock.Mock(side_effect=script.Failed("no server")))
        self.assertEqual(len(ran), 2)
        self.assertEqual([journey.problems for journey in journeys[2:]], [["no server"]] * 4)


class ControlTest(unittest.TestCase):
    def control(self, answers):
        """What stands in for `docker exec`: a program that says these lines."""
        real = script.subprocess.Popen
        said = lambda command, **options: real(["printf", "%s\\n", *answers], **options)
        with mock.patch.object(script.subprocess, "Popen", said):
            control = script.Control("app", mock.Mock(**{"poll.return_value": None}), seconds=0)
        self.addCleanup(control.close)
        return control

    def test_an_error_of_dockers_is_not_the_runner(self):  # `docker exec` prints it where the answers come
        with self.assertRaisesRegex(ConnectionError, "OCI runtime exec failed"):
            self.control(["OCI runtime exec failed: exec: not found"])

    def test_no_more_answers_means_that_the_app_ended(self):
        control = self.control(["pong", "none"])
        self.assertEqual(control("gaps"), "none")
        with self.assertRaisesRegex(ConnectionError, "`nodes ids`"):
            control("nodes ids")


class PackageTest(unittest.TestCase):
    def test_the_executable_becomes_an_app_with_its_resources(self):
        with tempfile.TemporaryDirectory() as folder:
            tests = Path(folder) / "allDebugTest"
            (tests / "compose-resources").mkdir(parents=True)
            (tests / "all.kexe.dSYM").mkdir()
            (tests / "all.kexe").write_bytes(b"")
            app = script.package(tests, Path(folder))
            self.assertEqual(sorted(p.name for p in app.iterdir()), ["Info.plist", "all.kexe", "compose-resources"])
            self.assertEqual(plistlib.loads((app / "Info.plist").read_bytes())["CFBundleExecutable"], "all.kexe")
            self.assertTrue((app / "all.kexe").stat().st_mode & 0o100)


class XCUITest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)

    def test_the_five_selections_are_the_actual_swift_methods(self):
        swift = (script.ROOT / "iosApp/iosAppUITests/AppUITests.swift").read_text()
        self.assertEqual(len(set(script.XCUI_TESTS)), 5)
        self.assertCountEqual(script.XCUI_TESTS, re.findall(r"^\s*func (test\w+)\(", swift, re.M))

    def junit(self, method):
        return ('<testsuite tests="1" failures="0" errors="0" skipped="0">'
                f'<testcase classname="iosAppUITests.AppUITests" name="{method}"></testcase></testsuite>')

    def test_an_exit_code_or_a_report_alone_cannot_pass(self):
        method = script.XCUI_TESTS[0]
        report = self.out / "results.xml"
        good = self.junit(method)
        report.with_suffix(".xml.part").write_text(good)
        with self.assertRaises(script.Failed):
            script.check_xcuitest(report, method, 0)
        report.write_text(good)
        for status in (1, 124, 137):
            with self.assertRaises(script.Failed):
                script.check_xcuitest(report, method, status)
        for bad in ("", good[:-1], "<testsuite/>", good.replace(method, script.XCUI_TESTS[1]),
                    good.replace("iosAppUITests.", "Other."), good.replace('tests="1"', 'tests="0"'),
                    good.replace("</testsuite>", good[good.index("<testcase"):]),
                    *(good.replace(f'{key}="0"', f'{key}="1"') for key in ("skipped", "failures", "errors")),
                    *(good.replace("</testcase>", f"<{tag}/></testcase>") for tag in ("skipped", "failure", "error"))):
            with self.subTest(xml=bad), self.assertRaises(script.Failed):
                report.write_text(bad)
                script.check_xcuitest(report, method, 0)

    def drive(self, fail=None):
        commands = []

        @contextlib.contextmanager
        def run(name, command, log):
            commands.append(command)
            if name == "server":
                log.write_text("listening on 127.0.0.1")
                yield mock.Mock()
                return
            method = log.parent.name
            (log.parent / "results.xml").write_text(self.junit(method))
            process = mock.Mock()
            process.wait.return_value = 0
            if method == fail:
                process.wait.side_effect = script.subprocess.TimeoutExpired("runner", 390)
            yield process

        with mock.patch.object(script, "running", run), mock.patch("builtins.print"):
            status = script.run_xcuitests("image", Path("HomeSafe.app"), Path("iosAppUITests.xctest"), Path("fake"), self.out)
        return status, commands

    def test_one_fresh_runner_and_one_isolated_fake_per_method(self):
        status, commands = self.drive()
        self.assertEqual(status, 0)
        self.assertEqual(len(commands), 10)
        for method, server, app in zip(script.XCUI_TESTS, commands[::2], commands[1::2]):
            self.assertEqual(server[server.index("--network") + 1], "none")
            self.assertEqual(server[server.index("--host") + 1], "127.0.0.1")
            self.assertEqual(app[app.index("--network") + 1], "container:" + server[server.index("--name") + 1])
            self.assertEqual(app[app.index("--only") + 1], "AppUITests/" + method)
            self.assertEqual(app[app.index("--xcuitest") + 1], "/apps/iosAppUITests.xctest")
            self.assertEqual(app[-1], "/apps/HomeSafe.app")
            for flag in ("--headless", "--fresh", "--junit", "--attachments", "HOMESAFE_XCUI_FRESH=1",
                         "FAKE_FRIGATE_URL=http://localhost:8971", f"{(self.out / method).resolve()}:/out"):
                self.assertIn(flag, app)

    def test_a_timeout_fails_even_with_a_pass_report_and_the_others_still_run(self):
        status, commands = self.drive(fail=script.XCUI_TESTS[0])
        self.assertEqual(status, 1)
        self.assertEqual(len(commands), 10)
        self.assertIn("4 of 5 passed", (self.out / "summary.md").read_text())

    def test_the_dispatch_path_returns_the_failure_and_cleans_up(self):
        app, bundle, fake = self.out / "HomeSafe.app", self.out / "iosAppUITests.xctest", self.out / "fake"
        for file in (app / "Info.plist", bundle / "Info.plist", bundle / "iosAppUITests", fake / "lib/fake-frigate.jar"):
            file.parent.mkdir(parents=True, exist_ok=True)
            file.touch()
        out = self.out / "results"
        args = ["image", "--xcuitest", str(bundle), "--app", str(app), "--server", str(fake), "--out", str(out)]
        with mock.patch.object(script.signal, "signal"), mock.patch.object(script, "remove_containers") as cleanup, \
                mock.patch.object(script, "run_xcuitests", return_value=1) as dispatched, mock.patch.object(script, "run_app") as journeys:
            self.assertEqual(script.main(args), 1)
            cleanup.assert_called_once()
            dispatched.assert_called_once_with("image", app, bundle, fake, out)
            journeys.assert_not_called()
            with mock.patch("sys.stderr"), self.assertRaises(SystemExit):
                script.main(args)  # stale output cannot be reused
            dispatched.assert_called_once()

    def test_no_fake_server_means_no_pass(self):
        with mock.patch.object(script, "fake_server", side_effect=script.Failed("no server")), \
                mock.patch.object(script, "running") as run, mock.patch("builtins.print"):
            self.assertEqual(script.run_xcuitests("image", Path("app"), Path("bundle"), Path("fake"), self.out), 1)
            run.assert_not_called()


class SummaryTest(unittest.TestCase):
    def test_it_names_what_failed(self):
        text = script.summary({"a.T.x": "passed", "a.T.y": "wrong\nat z", "a.T.z": "ignored"}, ["Part 1 ended"],
                              [script.Journey("One", [], [], 3.2), script.Journey("Two", ["broke"], ["function f"], 4)])
        self.assertIn("1 passed, 1 failed, 1 ignored", text)
        self.assertIn("- `a.T.y`: wrong\n", text)
        self.assertIn("- Part 1 ended", text)
        self.assertIn("1 passed, 1 failed\n\n- One: passed (3 s)\n- Two: failed (4 s)\n  - broke\n", text)
        self.assertIn("does not have:** function f", text)


if __name__ == "__main__":
    unittest.main()
