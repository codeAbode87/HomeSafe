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
            "Parameterized": """package org.junit.runners;
                public class Parameterized {
                    @java.lang.annotation.Retention(java.lang.annotation.RetentionPolicy.RUNTIME)
                    public @interface Parameters { String name(); }
                }""",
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
        for name, provider, template in (("AppHandoffJourneyTest", "apps", "{0}"),
                                         ("AppReplacementJourneyTest", "switches", "{0} to {1}"),
                                         ("UnlistedTest", "apps", "{0}")):
            sources[name] = f"""package com.meticulouscreations.homesafe.integration;
                import org.junit.runners.Parameterized;
                @org.junit.runner.RunWith(Parameterized.class)
                public final class {name} {{
                    @Parameterized.Parameters(name="{template}")
                    public static final java.util.List<?> {provider}() {{ throw new AssertionError(); }}
                    @org.junit.Test public void first() {{ }}
                }}"""
        for name, declaration in {
            "Literal": 'public String text = "Lorg/junit/Test;"; public void first() {}',
            "Ignored": "@Ignore @Test public void first() {}",
            "Static": "@Test public static void first() {}",
            "WithArg": "@Test public void first(int arg) {}",
            "Nonvoid": "@Test public int first() { return 1; }",
            "Hidden": "@Test private void first() {}",
            "BadRunner": "@Test public void first() {}",
            "IgnoredClass": "@Test public void first() {}",
            "UnexpectedRunner": "@Test public void first() {}",
        }.items():
            annotation = {"BadRunner": "@org.junit.runner.RunWith(Object.class)",
                          "UnexpectedRunner": "@org.junit.runner.RunWith(org.junit.runners.Parameterized.class)",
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
        for name in ("Ignored", "Static", "WithArg", "Nonvoid", "Hidden", "Literal", "BadRunner", "IgnoredClass",
                     "UnexpectedRunner"):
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

    def test_only_audited_parameterized_classes_with_exact_static_providers(self):
        prefix = "com.meticulouscreations.homesafe.integration."
        for name, provider in (("AppHandoffJourneyTest", b"apps"), ("AppReplacementJourneyTest", b"switches")):
            cls = prefix + name
            path = self.root / (cls.replace(".", "/") + ".class")
            self.assertEqual(methods.declared(path, cls), {"first"})
            raw = path.read_bytes()
            tmp = self.root / "mismatch.class"
            reader = methods.Reader(raw)
            reader.read(8)
            strings, _ = methods.constants(reader)
            index, = [key for key, text in strings.items() if text == provider]
            public_static_final = b"\x00\x19" + index.to_bytes(2, "big")
            public_final = b"\x00\x11" + index.to_bytes(2, "big")
            for old, new in ((public_static_final, public_final), (b"{0}", b"{9}"), (provider, provider.upper()),
                             (methods.PARAMETERS, methods.PARAMETERS.upper()),
                             (methods.RUN_WITH, methods.RUN_WITH.upper()),
                             (methods.PARAMETERIZED, methods.PARAMETERIZED.upper()),
                             (b"()Ljava/util/List;", b"()Ljava/util/Sets;")):
                with self.subTest(name=name, old=old):
                    self.assertIn(old, raw)
                    tmp.write_bytes(raw.replace(old, new))
                    with self.assertRaises(ValueError):
                        methods.declared(tmp, cls)
        other = prefix + "UnlistedTest"
        with self.assertRaises(ValueError):
            methods.declared(self.root / (other.replace(".", "/") + ".class"), other)
