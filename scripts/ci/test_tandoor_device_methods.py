"""Compile a tiny offline JVM fixture once. Never load or execute its classes."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

if __package__:
    from . import tandoor_device_methods as methods
else:
    import tandoor_device_methods as methods


class DeviceMethods(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        sources = {
            "Test": """package org.junit;
                @java.lang.annotation.Retention(java.lang.annotation.RetentionPolicy.RUNTIME)
                public @interface Test { long timeout() default 0; }""",
            "Ignore": """package org.junit;
                @java.lang.annotation.Retention(java.lang.annotation.RetentionPolicy.RUNTIME)
                public @interface Ignore {}""",
            "RunWith": """package org.junit.runner;
                @java.lang.annotation.Retention(java.lang.annotation.RetentionPolicy.RUNTIME)
                public @interface RunWith { Class<?> value(); }""",
            "AndroidJUnit4": "package androidx.test.ext.junit.runners; public final class AndroidJUnit4 {}",
            "Edited": """package sample;
                import org.junit.*;
                import org.junit.runner.RunWith;
                @RunWith(androidx.test.ext.junit.runners.AndroidJUnit4.class)
                public final class Edited {
                    static { if (true) throw new AssertionError(); }
                    public static final String TEXT = "Lorg/junit/Test;";
                    @Test(timeout=100L) public final void first() { }
                    @Test public void second() { }
                    public void helper() { }
                }""",
        }
        for name, declaration in {
            "Literal": 'public String text = "Lorg/junit/Test;"; public void first() {}',
            "Ignored": "@Ignore @Test public void first() {}",
            "Static": "@Test public static void first() {}",
            "WithArg": "@Test public void first(int arg) {}",
            "Nonvoid": "@Test public int first() { return 1; }",
            "Hidden": "@Test private void first() {}",
            "BadRunner": "@Test public void first() {}",
            "IgnoredClass": "@Test public void first() {}",
        }.items():
            annotation = {"BadRunner": "@org.junit.runner.RunWith(Object.class)",
                          "IgnoredClass": "@Ignore"}.get(name, "")
            sources[name] = f"package sample; import org.junit.*; {annotation} public class {name} {{ {declaration} }}"
        for name, code in sources.items():
            (cls.root / (name + ".java")).write_text(code)
        subprocess.run(["javac", "-J-Xmx96m", "-J-XX:ActiveProcessorCount=2", "--release", "17",
                        "-proc:none", "-d", ".", *(name + ".java" for name in sources)],
                       cwd=cls.root, capture_output=True, check=True, timeout=30)
        cls.edited = cls.root / "sample/Edited.class"

    def test_declared_only_and_matching_owner(self):
        self.assertEqual(methods.declared(self.edited, "sample.Edited"), {"first", "second"})
        with self.assertRaises(ValueError):
            methods.declared(self.edited, "sample.Other")

    def test_invalid_method_declarations(self):
        for name in ("Ignored", "Static", "WithArg", "Nonvoid", "Hidden", "Literal", "BadRunner", "IgnoredClass"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                methods.declared(self.root / f"sample/{name}.class", "sample." + name)

    def test_malformed_or_duplicate_declarations(self):
        raw = self.edited.read_bytes()
        tmp = self.root / "invalid.class"
        for data in (raw[:9], raw[:-1], raw + b"x", raw[:10] + b"\xff" + raw[11:],
                     raw.replace(b"\x00\x06second", b"\x00\x05first")):
            tmp.write_bytes(data)
            with self.assertRaises(ValueError):
                methods.declared(tmp, "sample.Edited")
