"""The UI previews' catalogue, file names and inputs, and that nothing in their workflow runs Gradle."""
from pathlib import Path
import re
import tempfile
import unittest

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


class InputsTest(unittest.TestCase):
    def test_the_debug_app_libraries_come_from_the_lock_in_order(self):
        lock = "\n".join(["library a:b:1 b-1.aar aa", "library c:d:2 d-2.jar cc", "[runtime :androidApp release]", "a:b:1",
                          "[runtime :androidApp debug]", ":app", "c:d:2", "a:b:1", "", "[other]", "x:y:1"])
        self.assertEqual(previews.runtime(lock), (["app"], [("c:d:2", "d-2.jar", "cc"), ("a:b:1", "b-1.aar", "aa")]))
        with self.assertRaises(previews.PreviewError):
            previews.runtime(lock.replace("library a:b:1 b-1.aar aa\n", ""))
        with self.assertRaises(previews.PreviewError):
            previews.runtime("")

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
