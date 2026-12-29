"""Check method coverage against real JVM bytecode and internally consistent XML."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET

from scripts.ci import tandoor_device_methods as device
from scripts.ci import tandoor_host_methods as methods, tandoor_hosts as hosts


class HostMethods(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.classes = Path(temp.name).resolve()
        sources = {
            "Test": """package org.junit;
                @java.lang.annotation.Retention(java.lang.annotation.RetentionPolicy.RUNTIME)
                public @interface Test { long timeout() default 0; }""",
            "Ignore": """package org.junit;
                @java.lang.annotation.Retention(java.lang.annotation.RetentionPolicy.RUNTIME)
                public @interface Ignore {}""",
            "IgnoredTest": """package sample;
                public class IgnoredTest { @org.junit.Ignore @org.junit.Test public void omitted() {} }""",
            "InheritedTest": """package sample;
                public class InheritedTest extends AtlasTest { @org.junit.Test public void own() {} }""",
            "InterfaceTest": """package sample;
                interface WithCases { @org.junit.Test default void inherited() {} }
                public class InterfaceTest implements WithCases { @org.junit.Test public void own() {} }""",
            "AtlasTest": """package sample;
                public class AtlasTest {
                    static { if (true) throw new AssertionError(); }
                    @org.junit.Test(timeout = 42L) public final void first() {}
                    @org.junit.Test public void second() {}
                    public void helper() {}
                }""",
            "OtherTest": """package sample;
                public class OtherTest { @org.junit.Test public void first() {} }""",
            "ServerTest": """package sample;
                public class ServerTest { @org.junit.Test public void first() {} }""",
            "Helper": """package sample; public class Helper { public void helper() {} }""",
            "Ambiguous": """package sample;
                public class Ambiguous {
                    public static final String TEXT = "Lorg/junit/Test;";
                    public void helper() {}
                }""",
        }
        for name, source in sources.items():
            (cls.classes / f"{name}.java").write_text(source)
        subprocess.run(["javac", "-J-Xmx96m", "-J-XX:ActiveProcessorCount=2", "--release", "17",
                        "-proc:none", "-d", ".", *(name + ".java" for name in sources)],
                       cwd=cls.classes, capture_output=True, check=True, timeout=30)

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        (self.root / "tandoor.lock").write_text("[compile :atlas@test debug release]\n[compile :fake-frigate@test]\n")
        self.base = self.root / ".tandoor/debug"
        self.atlas = self.base / "atlas@test"
        self.java = self.atlas / "javac/sample/OtherTest.class"
        for module, kind, name in (("atlas", "kotlin", "AtlasTest"), ("atlas", "javac", "OtherTest"),
                                   ("atlas", "kotlin", "Helper"), ("fake-frigate", "javac", "ServerTest")):
            folder = self.base / f"{module}@test" / kind / "sample"
            folder.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(self.classes / f"sample/{name}.class", folder / f"{name}.class")

    def report(self, atlas=("first", "second"), other=("first",), swap=False, extra=()):
        modules = []
        for module, classes in (
            ("atlas", [("AtlasTest", atlas), ("ServerTest" if swap else "OtherTest", other), *extra]),
            ("fake-frigate", [("OtherTest" if swap else "ServerTest", ("first",))]),
        ):
            xml = self.base / f"{module}@test/results"
            if xml.exists():
                shutil.rmtree(xml)
            xml.mkdir()
            count = 0
            for name, tests in classes:
                if not tests:
                    continue
                owner = "sample." + name
                suite = ET.Element("testsuite", name=owner, tests=str(len(tests)), errors="0", failures="0", skipped="0")
                for test in tests:
                    ET.SubElement(suite, "testcase", classname=owner, name=test)
                    count += 1
                ET.ElementTree(suite).write(xml / f"TEST-{owner}.xml")
            modules.append(dict(module=":" + module, xml=str(xml), same=False, passed=count, failed=0, skipped=0))
        report = dict(ok=True, modules=modules, passed=sum(m["passed"] for m in modules), failed=0, skipped=0)
        # Each negative result passes the existing module and aggregate checks.
        self.assertEqual(hosts.verify(self.root, report), report["passed"])
        return report

    def test_exact_coverage_across_both_compiler_roots(self):
        self.assertEqual(methods.verify(self.root, self.report()), 4)

    def test_cli_rejects_missing_class_despite_consistent_totals(self):
        for missing in (False, True):
            report = self.report(other=() if missing else ("first",))
            (self.root / "host.json").write_text(json.dumps(report))
            result = subprocess.run([sys.executable, "-B", hosts.__file__, "host.json"], cwd=self.root,
                                    capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode == 0, not missing, result.stderr)
            if not missing:
                self.assertEqual(result.stdout.strip(), "Verified 4 host tests across 2 modules")

    def test_backtick_names_are_host_only(self):
        # Kotlin backticks permit JVM names javac cannot spell. Change only
        # the equal-length UTF8 entry of an otherwise real test method.
        path = self.atlas / "kotlin/sample/AtlasTest.class"
        raw = path.read_bytes()
        name = "a, b's"
        self.assertEqual(raw.count(b"\x00\x06second"), 1)
        path.write_bytes(raw.replace(b"\x00\x06second", b"\x00\x06" + name.encode()))
        self.assertEqual(methods.verify(self.root, self.report(atlas=("first", name))), 4)
        with self.assertRaises(ValueError):
            device.declared(path, "sample.AtlasTest")
        with self.assertRaises(ValueError):
            methods.verify(self.root, self.report())

    def test_unknown_or_ignored_tests_are_not_silently_excluded(self):
        for name, listed in (("IgnoredTest", ()), ("InheritedTest", ("own",)),
                             ("InterfaceTest", ("own",)), ("Ambiguous", ())):
            with self.subTest(name=name):
                report = self.report(extra=[(name, listed)])
                path = self.java.with_name(name + ".class")
                shutil.copyfile(self.classes / "sample" / path.name, path)
                with self.assertRaises(ValueError):
                    methods.verify(self.root, report)
                path.unlink()

    def test_missing_class_or_method_extra_duplicate_or_replaced(self):
        for change in (dict(other=()), dict(atlas=("first",)), dict(atlas=("first", "second", "helper")),
                       dict(atlas=("first", "second", "second")), dict(atlas=("first", "first")),
                       dict(atlas=("first", "helper")), dict(swap=True)):
            with self.subTest(change=change):
                report = self.report(**change)
                with self.assertRaises(ValueError):
                    methods.verify(self.root, report)

    def test_compiled_class_missing_or_corrupt(self):
        report = self.report()
        self.java.unlink()
        with self.assertRaises(ValueError):
            methods.verify(self.root, report)
        self.java.write_bytes(b"not bytecode")
        with self.assertRaises(ValueError):
            methods.verify(self.root, report)

    def test_linked_class_compiler_root_or_xml(self):
        report = self.report()
        for path in (self.java, self.atlas / "javac", self.atlas / "results/TEST-sample.AtlasTest.xml"):
            with self.subTest(path=path.name):
                other = self.root / path.name
                path.rename(other)
                path.symlink_to(other)
                with self.assertRaises(ValueError):
                    methods.verify(self.root, report)
                path.unlink()
                other.rename(path)

    def test_hardlinks_and_duplicate_compiled_owners(self):
        report = self.report()
        for path in (self.java, self.atlas / "results/TEST-sample.AtlasTest.xml"):
            link = self.root / "alias"
            link.hardlink_to(path)
            with self.assertRaises(ValueError):
                methods.verify(self.root, report)
            link.unlink()
        shutil.copyfile(self.java, self.atlas / "kotlin/sample/OtherTest.class")
        with self.assertRaises(ValueError):
            methods.verify(self.root, report)
