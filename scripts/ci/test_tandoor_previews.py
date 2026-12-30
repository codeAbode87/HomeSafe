"""The UI previews' catalogue, file names and inputs, and that nothing in their workflow runs Gradle."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import os
from pathlib import Path
import re
import subprocess
import tempfile
from threading import Barrier, Event
import time
import unittest
from unittest.mock import patch

from scripts.ci import tandoor_previews as previews

ROOT = Path(__file__).resolve().parents[2]
SOURCE = '''package com.example

private const val WIDE = 1000

@Preview
@Preview(name = "Today, (in) Spanish", locale = "es")
@Composable
private fun TodayPreview() {
}

@Preview(widthDp = WIDE, fontScale = 1.5f, backgroundColor = 0xFF00FFL)
@Composable
fun WidePreview() {}
'''


class CatalogueTest(unittest.TestCase):
    def read(self, text, name="Weather.kt"):
        return previews.previews_in(text, "weather", Path(name))

    def test_every_annotation_is_a_preview_with_its_own_arguments(self):
        today, spanish, wide = self.read(SOURCE)
        self.assertEqual((today["cls"], today["function"], today["arguments"]), ("com.example.WeatherKt", "TodayPreview", {}))
        self.assertEqual(spanish["arguments"], {"name": "Today, (in) Spanish", "locale": "es"})
        self.assertEqual(wide["arguments"], {"widthDp": "1000", "fontScale": "1.5", "backgroundColor": "0xFF00FF"})

    def test_what_the_reader_cannot_resolve_is_an_error(self):
        for text in ("@Preview(widthDp = Sizes.WIDE)\nfun A() {}\n", "@Preview(\nfun A() {}\n", "@Preview(\"A\")\nfun A() {}\n",
                     "@Preview\nclass Holder {\n}\nfun later() {}\n", "@Preview\n"):
            with self.assertRaises(previews.PreviewError, msg=text):
                self.read(text)

    def test_two_previews_of_one_function_get_their_own_images(self):
        self.assertEqual(previews.image_names(self.read(SOURCE)), {
            "weather_TodayPreview": "Weather_TodayPreview",
            "weather_TodayPreview_2": "Weather_TodayPreview_2_Today, (in) Spanish",
            "weather_WidePreview": "Weather_WidePreview",
        })

    def test_the_repository_catalogue_has_no_colliding_images(self):
        found = previews.catalogue(ROOT)
        names = previews.image_names(found)
        self.assertGreater(len(found), 300)
        self.assertEqual(len({name.lower() for name in names.values()}), len(found))
        left, right = previews.batches(found)
        self.assertEqual(len(left) + len(right), len(found))
        self.assertEqual(previews.image_names(left) | previews.image_names(right), names)


class DrawTest(unittest.TestCase):
    def test_two_servers_share_the_build_and_keep_successes_when_one_fails(self):
        ready = Barrier(2, timeout=5)
        found = previews.previews_in(SOURCE, "weather", Path("Weather.kt"))

        def prepare(root, apk, renderer, work):
            (work / "inputs").write_text("prepared")
            return []

        def render(folder, words, drawn):
            self.assertEqual((folder / "inputs").read_text(), "prepared")
            ready.wait()
            if "WidePreview" in (folder / "previews.tsv").read_text():
                return "error weather_WidePreview: boom\n", False
            drawn.mkdir(exist_ok=True)
            (drawn / "weather_TodayPreview_2.png").write_bytes(b"image")
            return "", True

        with tempfile.TemporaryDirectory() as temp, patch.object(previews, "build") as build, \
                patch.object(previews, "catalogue", return_value=found), patch.object(previews, "prepare", prepare), \
                patch.object(previews, "start") as start, patch.object(previews, "wait_for"), \
                patch.object(previews, "render", render), redirect_stdout(io.StringIO()) as log, redirect_stderr(io.StringIO()):
            root = Path(temp)
            self.assertFalse(previews.draw(root, root / "out", "", root))
            build.assert_called_once_with(root, "--once")
            self.assertEqual(start.return_value.kill.call_count, 2)
            self.assertEqual(start.return_value.wait.call_count, 2)
            self.assertIn("error weather_WidePreview: boom", log.getvalue())
            self.assertEqual((root / "out/Weather_TodayPreview_2_Today, (in) Spanish.png").read_bytes(), b"image")


class InputsTest(unittest.TestCase):
    def test_the_debug_app_libraries_come_from_the_lock_in_order(self):
        lock = "\n".join(["library a:b:1 b-1.aar aa", "library c:d:2 d-2.jar cc", "[runtime :androidApp release]", "a:b:1",
                          "[runtime :androidApp debug]", ":app", "c:d:2", "a:b:1", "", "[other]", "x:y:1"])
        self.assertEqual(previews.runtime(lock), (["app"], [("c:d:2", "d-2.jar", "cc"), ("a:b:1", "b-1.aar", "aa")]))
        with self.assertRaises(previews.PreviewError):
            previews.runtime(lock.replace("library a:b:1 b-1.aar aa\n", ""))
        with self.assertRaises(previews.PreviewError):
            previews.runtime("")

    def test_parallel_downloads_keep_class_path_order_and_reuse_verified_jars(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            pins = folder / "pins"
            names = ["z", "a"]
            pins.write_text("".join(f"google g:{name}:1 {hashlib.sha256(name.encode()).hexdigest()}\n"
                                    for name in names))
            second = Event()

            def download(command, check):
                part = Path(command[command.index("--output") + 1])
                if part.name == "z-1.jar":
                    self.assertTrue(second.wait(timeout=5))
                    part.write_bytes(b"z")
                else:
                    part.write_bytes(b"a")
                    second.set()

            expected = [folder / f"{name}-1.jar" for name in names]
            with patch.object(previews.subprocess, "run", side_effect=download) as fetch:
                self.assertEqual(previews.renderer_jars(pins, folder), expected)
                self.assertEqual(previews.renderer_jars(pins, folder), expected)
                self.assertEqual(fetch.call_count, 2)
            self.assertEqual([jar.read_bytes() for jar in expected], [b"z", b"a"])

    def test_a_renderer_jar_that_is_not_the_pinned_one_is_refused(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder / "pins").write_text(f"# comment\ngoogle g.h:a:1 {'0' * 64}\n")
            original = previews.subprocess.run
            previews.subprocess.run = lambda command, check: Path(command[command.index("--output") + 1]).write_bytes(b"other")
            try:
                with self.assertRaises(previews.PreviewError):
                    previews.renderer_jars(folder / "pins", folder)
            finally:
                previews.subprocess.run = original
            self.assertFalse((folder / "a-1.jar").exists())

    def test_every_pin_is_complete(self):
        pins = [line.split() for line in (ROOT / "config/ui-previews-renderer.txt").read_text().splitlines() if not line.startswith("#")]
        for repository, coordinate, sha in pins:
            self.assertIn(repository, previews.REPOSITORIES)
            self.assertEqual(coordinate.count(":"), 2)
            self.assertRegex(sha, r"^[0-9a-f]{64}$")
        for artifact in ("layoutlib-runtime", "layoutlib-resources"):
            self.assertEqual(sum(f":{artifact}:" in pin[1] for pin in pins), 1)


# Stands in for the JVM: answers as tools/preview-server does, and fails for the word "broken".
JAVA = """#!/usr/bin/env python3
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import sys

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        broken = "only=broken" in self.path
        self.send_response(422 if broken else 200)
        self.end_headers()
        self.wfile.write(b"error a_B: boom\\n" if broken else self.path.encode() + b"\\n")

server = HTTPServer(("127.0.0.1", 0), Handler)
port, = [arg.split("=", 1)[1] for arg in sys.argv if arg.startswith("-Dpreview.portFile=")]
Path(port).write_text(str(server.server_port))
server.serve_forever()
"""


class LiveTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        java = self.root / "jdk/bin/java"
        java.parent.mkdir(parents=True)
        java.write_text(JAVA)
        java.chmod(0o755)
        self.key = "one"
        self.enterContext(patch.dict(os.environ, JAVA_HOME=str(self.root / "jdk")))
        self.enterContext(patch.multiple(previews, build=lambda root: root / "app.apk", catalogue=lambda root: [],
                                         prepare=lambda *args: [], server_key=lambda *args: self.key))
        self.folder = previews.live_folder(self.root)
        self.addCleanup(previews.stop, self.folder)

    def draw(self, words="a"):
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
            ok = previews.live(self.root, words, self.root / "out", self.root)
        return ok, out.getvalue()

    def test_the_server_stays_until_what_it_read_changes(self):
        ok, said = self.draw()
        self.assertTrue(ok)
        self.assertIn("/render?only=a&out=", said)
        first = previews.running(self.folder)
        self.assertTrue(first)
        self.assertEqual(self.draw("broken"), (False, "error a_B: boom\n"))
        self.assertEqual(previews.running(self.folder), first)
        self.key = "two"
        self.assertTrue(self.draw()[0])
        second = previews.running(self.folder)
        self.assertTrue(second)
        self.assertNotEqual(second, first)
        previews.stop(self.folder)
        self.assertIsNone(previews.running(self.folder))
        self.assertTrue(self.draw()[0])

    def test_another_process_with_the_recorded_id_is_left_alone(self):
        self.folder.mkdir(parents=True)
        other = subprocess.Popen(["sleep", "30"])
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        (self.folder / "pid").write_text(str(other.pid))
        self.assertIsNone(previews.running(self.folder))
        previews.stop(self.folder)
        time.sleep(0.1)
        self.assertIsNone(other.poll())


class BuildReportTest(unittest.TestCase):
    def test_a_compile_error_names_its_line(self):
        error = {"file": "a/B.kt", "line": 3, "column": 7, "message": "No.", "fix": None}
        self.assertEqual(previews.problems({"ok": False, "failed": [{"step": ":a kotlin", "errors": [error]}]}), "a/B.kt:3:7: No.")
        self.assertEqual(previews.problems({"errors": [dict(error, column=None)]}), "a/B.kt:3: No.")
        self.assertIn("no space", previews.problems({"errors": [{"file": None, "message": "no space"}]}))


class WorkflowTest(unittest.TestCase):
    def test_nothing_draws_with_gradle(self):
        workflow = (ROOT / ".github/workflows/ui-previews.yml").read_text()
        script = (ROOT / "scripts/render-ui-previews.sh").read_text()
        self.assertNotIn("setup-gradle", workflow)
        self.assertNotIn("gradlew", workflow + script)

    def test_a_new_renderer_draws_the_merge_base_again(self):
        workflow = (ROOT / ".github/workflows/ui-previews.yml").read_text()
        keys = re.findall(r"key: ui-previews-base-.*hashFiles\((.*)\)", workflow)
        self.assertEqual(len(keys), 2)
        for key in keys:
            for path in ("scripts/render-ui-previews.sh", "scripts/ci/tandoor_previews.py", "config/ui-previews-renderer.txt",
                         "tools/preview-server/PreviewServer.java", ".github/workflows/ui-previews.yml"):
                self.assertIn(f"'{path}'", key)
                self.assertTrue((ROOT / path).is_file())


if __name__ == "__main__":
    unittest.main()
