"""Offline synthetic tests for scripts/ci/tandoor_preview.py.

Runs completely offline with no real Gradle build, Tandoor binary, Android SDK,
JDK keytool, keystore access, device launch, or network.
"""

import base64
from contextlib import contextmanager, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile
import zlib

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.ci import preview_notifications as notifications  # noqa: E402
from scripts.ci import tandoor_preview as kp  # noqa: E402

SYNTHETIC_DEBUG_FP = "1122334455667788" * 4
OTHER_FP = "8877665544332211" * 4


def make_dex(class_names, *, version=b"039", method_ids_size=12):
    """Build a minimal structurally valid DEX file with exact class_defs and method_ids_size."""
    descriptors = sorted(f"L{name.replace('.', '/')};".encode("utf-8") for name in class_names)
    n = len(descriptors)
    header_size = 0x70
    string_ids_off = header_size
    type_ids_off = string_ids_off + n * 4
    class_defs_off = type_ids_off + n * 4
    data_off = class_defs_off + n * 32

    string_offs = []
    string_blob = bytearray()
    for desc in descriptors:
        string_offs.append(data_off + len(string_blob))
        length = len(desc)
        assert length < 128
        string_blob.append(length)
        string_blob.extend(desc)
        string_blob.append(0)

    file_size = data_off + len(string_blob)
    buf = bytearray(file_size)
    buf[0:8] = b"dex\n" + version + b"\0"
    struct.pack_into("<II", buf, 32, file_size, header_size)
    struct.pack_into("<IIII", buf, 56, n, string_ids_off, n, type_ids_off)
    struct.pack_into("<I", buf, 88, method_ids_size)
    struct.pack_into("<II", buf, 96, n, class_defs_off)
    for idx, off in enumerate(string_offs):
        struct.pack_into("<I", buf, string_ids_off + idx * 4, off)
        struct.pack_into("<I", buf, type_ids_off + idx * 4, idx)
        struct.pack_into("<I", buf, class_defs_off + idx * 32, idx)
    buf[data_off:] = string_blob
    return bytes(buf)


def make_baseline_profile(dex_entries, *, prof_version=b"010\0", profm_version=b"002\0"):
    """Build valid baseline.prof (P/010 or S/015) and baseline.profm (002) bound to DEX entries."""
    body = bytearray()
    for name, dex_bytes in dex_entries.items():
        crc = zlib.crc32(dex_bytes) & 0xFFFFFFFF
        method_ids_size, = struct.unpack_from("<I", dex_bytes, 88)
        name_bytes = name.encode("utf-8")
        body.extend(struct.pack("<HHIII", len(name_bytes), 0, 0, crc, method_ids_size))
        body.extend(name_bytes)
    comp = zlib.compress(bytes(body))
    prof = b"pro\0" + prof_version + struct.pack("<BII", len(dex_entries), len(body), len(comp)) + comp
    meta_body = b"\x00" * 8
    meta_comp = zlib.compress(meta_body)
    profm = b"prm\0" + profm_version + struct.pack("<HII", len(dex_entries), len(meta_body), len(meta_comp)) + meta_comp
    return prof, profm


def make_binary_xml(line_number):
    """Build a minimal ResXMLTree binary chunk whose lineNumber varies."""
    node = struct.pack("<HHIII", 0x0102, 16, 16, line_number, 0xFFFFFFFF)
    header = struct.pack("<HHI", 3, 8, 8 + len(node))
    return header + node


def make_r8_dir(
    directory,
    *,
    tandoor_layout=False,
    mapping_text=None,
    config_text="-keep class com.meticulouscreations.homesafe.MainActivity\n-keep class org.webrtc.** { *; }\n",
    seeds_text="com.meticulouscreations.homesafe.MainActivity\n",
):
    directory.mkdir(parents=True, exist_ok=True)
    if mapping_text is None:
        mapping_text = (
            "# compiler: R8\n"
            "com.meticulouscreations.homesafe.HomeSafeApplication -> com.meticulouscreations.homesafe.HomeSafeApplication:\n"
            "com.meticulouscreations.homesafe.MainActivity -> com.meticulouscreations.homesafe.MainActivity:\n"
            "com.meticulouscreations.homesafe.InternalHelper -> a.b:\n"
            "com.meticulouscreations.homesafe.ServiceApi -> c.d:\n"
            "com.meticulouscreations.homesafe.ServiceImpl -> c.e:\n"
            "ComposeStackTrace -> $$compose:\n"
            "    1:1:void Screen():10:10 -> $m$0\n"
        )
    (directory / "mapping.txt").write_text(mapping_text, encoding="utf-8")
    cfg_dir = directory / "r8" if tandoor_layout else directory
    cfg_dir.mkdir(parents=True, exist_ok=True)
    (cfg_dir / "configuration.txt").write_text(config_text, encoding="utf-8")
    if seeds_text is not None:
        (cfg_dir / "seeds.txt").write_text(seeds_text, encoding="utf-8")


def make_preview_apk(
    path,
    *,
    dex_classes=(
        "com.meticulouscreations.homesafe.HomeSafeApplication",
        "com.meticulouscreations.homesafe.MainActivity",
        "a.b",
        "c.e",
    ),
    service_entry=("c.d", "c.e\n"),
    res_xml_line=10,
    native_bytes=b"\x7fELFdemo",
    native_compress=ZIP_STORED,
    include_profile=True,
    corrupt_profile_crc=False,
    app_metadata="appMetadataVersion=1.1\nandroidGradlePluginVersion=9.6.0-alpha08\n",
    extra_entries=None,
):
    dex = make_dex(dex_classes)
    dex_for_profile = dex if not corrupt_profile_crc else make_dex(["x.y"])
    prof, profm = make_baseline_profile({"classes.dex": dex_for_profile})
    path.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(path, "w") as zf:
        zf.writestr("AndroidManifest.xml", b"manifest", compress_type=ZIP_DEFLATED)
        zf.writestr("resources.arsc", b"arsc", compress_type=ZIP_STORED)
        zf.writestr("classes.dex", dex, compress_type=ZIP_STORED)
        zf.writestr("res/ab.xml", make_binary_xml(res_xml_line), compress_type=ZIP_DEFLATED)
        zf.writestr("res/cd.xml", make_binary_xml(res_xml_line), compress_type=ZIP_DEFLATED)
        zf.writestr("lib/arm64-v8a/libdemo.so", native_bytes, compress_type=native_compress)
        if include_profile:
            zf.writestr(kp.PROFILE_ENTRY, prof, compress_type=ZIP_STORED)
            zf.writestr(kp.PROFILE_META_ENTRY, profm, compress_type=ZIP_STORED)
        if app_metadata is not None:
            zf.writestr(kp.APP_METADATA_ENTRY, app_metadata.encode("utf-8"), compress_type=ZIP_DEFLATED)
        if service_entry is not None:
            iface, providers = service_entry
            zf.writestr(f"META-INF/services/{iface}", providers.encode("utf-8"), compress_type=ZIP_DEFLATED)
        for name, data in (extra_entries or {}).items():
            zf.writestr(name, data, compress_type=ZIP_DEFLATED)
    return dex


def make_fake_sdk(root):
    tools = root / "sdk/build-tools/36.0.0"
    tools.mkdir(parents=True, exist_ok=True)
    for name in ("aapt2", "apksigner", "zipalign"):
        tool = tools / name
        tool.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        tool.chmod(0o755)
    java_bin = root / "jdk/bin"
    java_bin.mkdir(parents=True, exist_ok=True)
    for name in ("java", "keytool"):
        tool = java_bin / name
        tool.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        tool.chmod(0o755)
    return {
        "ANDROID_HOME": str(root / "sdk"),
        "JAVA_HOME": str(root / "jdk"),
        "PATH": os.environ.get("PATH", ""),
    }


def make_sdk_tool_responder(
    *,
    ref_apk,
    cand_apk,
    ref_signer=SYNTHETIC_DEBUG_FP,
    cand_signer=SYNTHETIC_DEBUG_FP,
    ref_package=kp.DEFAULT_PREVIEW_PACKAGE,
    cand_package=kp.DEFAULT_PREVIEW_PACKAGE,
    ref_version_code=42,
    cand_version_code=42,
    ref_version_name="1.0.357-preview",
    cand_version_name="1.0.357-preview",
    ref_label="HomeSafe Preview",
    cand_label="HomeSafe Preview",
    ref_debuggable=False,
    cand_debuggable=False,
    ref_test_only=False,
    cand_test_only=False,
    ref_icon_colors=("0xff7b4fd6", "0xff2a1458"),
    cand_icon_colors=("0xff7b4fd6", "0xff2a1458"),
    ref_extra_component=None,
    cand_extra_component=None,
):
    def side_for(apk_arg):
        return "ref" if Path(apk_arg).resolve() == Path(ref_apk).resolve() else "cand"

    def fake_run(cwd, env, args, stage):
        tool = Path(args[0]).name
        if tool == "zipalign":
            return b""
        if tool == "apksigner":
            side = side_for(args[-1])
            fp = ref_signer if side == "ref" else cand_signer
            return f"Number of signers: 1\nSigner #1 certificate SHA-256 digest: {fp}\n".encode("ascii")
        if tool == "aapt2":
            sub = args[2]
            apk_arg = args[3]
            side = side_for(apk_arg)
            pkg = ref_package if side == "ref" else cand_package
            vc = ref_version_code if side == "ref" else cand_version_code
            vn = ref_version_name if side == "ref" else cand_version_name
            lbl = ref_label if side == "ref" else cand_label
            dbg = ref_debuggable if side == "ref" else cand_debuggable
            test_only = ref_test_only if side == "ref" else cand_test_only
            colors = ref_icon_colors if side == "ref" else cand_icon_colors
            extra_comp = ref_extra_component if side == "ref" else cand_extra_component

            if sub == "badging":
                return (
                    f"package: name='{pkg}' versionCode='{vc}' versionName='{vn}'\n"
                    "sdkVersion:'33'\n"
                    "targetSdkVersion:'37'\n"
                    f"application-label:'{lbl}'\n"
                    "launchable-activity: name='com.meticulouscreations.homesafe.AppIconClassic' label='' icon=''\n"
                ).encode("utf-8")
            if sub == "resources":
                return (
                    f"Package name={pkg} id=7f\n"
                    "  type drawable id=07\n"
                    "    resource 0x7f070001 drawable/ic_launcher_background\n"
                    "      () (file) res/ab.xml type=XML\n"
                    "    resource 0x7f070002 drawable/$ic_launcher_background__0\n"
                    "      () (file) res/cd.xml type=XML\n"
                    "  type string id=0e\n"
                    "    resource 0x7f0e0001 string/app_name\n"
                    f'      () "{lbl}"\n'
                ).encode("utf-8")
            if sub == "xmltree":
                target = args[5]
                if target == "AndroidManifest.xml":
                    dbg_line = "      A: android:debuggable(0x0101000f)=(type 0x12)0xffffffff\n" if dbg else ""
                    test_line = "      A: android:testOnly(0x01010272)=true\n" if test_only else ""
                    extra_lines = (
                        f"      E: service (line=99)\n"
                        f'        A: android:name(0x01010003)="{extra_comp}" (Raw: "{extra_comp}")\n'
                        if extra_comp
                        else ""
                    )
                    return (
                        "N: android=http://schemas.android.com/apk/res/android (line=1)\n"
                        "  E: manifest (line=2)\n"
                        f'    A: package="{pkg}" (Raw: "{pkg}")\n'
                        "    E: application (line=10)\n"
                        f"{dbg_line}{test_line}"
                        '      A: android:name(0x01010003)="com.meticulouscreations.homesafe.HomeSafeApplication" '
                        '(Raw: "com.meticulouscreations.homesafe.HomeSafeApplication")\n'
                        "      E: activity (line=20)\n"
                        '        A: android:name(0x01010003)="com.meticulouscreations.homesafe.MainActivity" '
                        '(Raw: "com.meticulouscreations.homesafe.MainActivity")\n'
                        "      E: activity-alias (line=30)\n"
                        '        A: android:name(0x01010003)="com.meticulouscreations.homesafe.AppIconClassic" '
                        '(Raw: "com.meticulouscreations.homesafe.AppIconClassic")\n'
                        '        A: android:targetActivity(0x01010202)="com.meticulouscreations.homesafe.MainActivity" '
                        '(Raw: "com.meticulouscreations.homesafe.MainActivity")\n'
                        '        A: android:exported(0x01010010)=true\n'
                        '        E: intent-filter\n'
                        '          E: action\n'
                        '            A: android:name="android.intent.action.MAIN"\n'
                        '          E: category\n'
                        '            A: android:name="android.intent.category.LAUNCHER"\n'
                        f"{extra_lines}"
                    ).encode("utf-8")
                if target == "res/cd.xml":
                    items = "\n".join(
                        f"    E: item (line={i + 1})\n"
                        f"      A: http://schemas.android.com/apk/res/android:color(0x010101a5)=(type 0x1c){color}"
                        for i, color in enumerate(colors)
                    )
                    return f"N: android=http://schemas.android.com/apk/res/android\n  E: gradient (line=1)\n{items}\n".encode("utf-8")
                return b"E: vector (line=1)\n"
        raise AssertionError(f"unexpected tool call: {args}")

    return fake_run


class PreviewSpecAndEnvTests(unittest.TestCase):
    def test_reads_real_homesafe_preview_properties_without_key_access(self):
        spec = kp.read_preview_spec(REPO_ROOT, version_code=42, release_pr=357)
        self.assertEqual(spec["package"], "com.meticulouscreations.homesafe.preview")
        self.assertEqual(spec["version_code"], 42)
        self.assertEqual(spec["version_name"], "1.0.357-preview")
        self.assertEqual(spec["label"], "HomeSafe Preview")
        self.assertEqual(spec["preview_colors"], ("ff7b4fd6", "ff2a1458"))
        self.assertEqual(
            spec["org_gradle_project_env"],
            {
                "ORG_GRADLE_PROJECT_previewBuild": "true",
                "ORG_GRADLE_PROJECT_versionCode": "42",
                "ORG_GRADLE_PROJECT_releasePr": "357",
            },
        )
        self.assertEqual(
            spec["gradle_property_args"],
            ("-PpreviewBuild=true", "-PversionCode=42", "-PreleasePr=357"),
        )

        default_spec = kp.read_preview_spec(REPO_ROOT)
        self.assertEqual(default_spec["version_code"], 1)
        self.assertEqual(default_spec["version_name"], "1.0-preview")
        self.assertNotIn("ORG_GRADLE_PROJECT_releasePr", default_spec["org_gradle_project_env"])
        self.assertEqual(default_spec["gradle_property_args"], ("-PpreviewBuild=true", "-PversionCode=1"))

    def test_rejects_invalid_version_inputs_and_missing_preview_diffs(self):
        for bad_vc in (0, -1, True, kp.MAX_VERSION_CODE + 1):
            with self.assertRaises(kp.Blocked):
                kp.validate_version_inputs(version_code=bad_vc)
        for bad_pr in (0, -3, False):
            with self.assertRaises(kp.Blocked):
                kp.validate_version_inputs(version_code=1, release_pr=bad_pr)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "gradle.properties").write_text("appVersionBase=2.0\n", encoding="utf-8")
            for rel, body in (
                (kp.MAIN_STRINGS_REL, '<resources><string name="app_name">HomeSafe</string></resources>'),
                (kp.PREVIEW_STRINGS_REL, '<resources><string name="app_name">HomeSafe</string></resources>'),
                (kp.MAIN_ICON_BG_REL, '<vector><item color="#34322F"/></vector>'),
                (kp.PREVIEW_ICON_BG_REL, '<vector><item color="#7B4FD6"/></vector>'),
            ):
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_text(body, encoding="utf-8")
            (root / kp.DEBUG_KEYSTORE_REL).write_bytes(b"public-placeholder")
            with self.assertRaisesRegex(kp.Blocked, "app_name"):
                kp.read_preview_spec(root)

            (root / kp.PREVIEW_STRINGS_REL).write_text(
                '<resources><string name="app_name">HomeSafe Preview</string></resources>', encoding="utf-8"
            )
            (root / kp.PREVIEW_ICON_BG_REL).write_text('<vector><item color="#34322F"/></vector>', encoding="utf-8")
            with self.assertRaisesRegex(kp.Blocked, "colors"):
                kp.read_preview_spec(root)

    def test_sanitized_env_strips_credentials_and_blocks_unsupported_overrides(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            ambient = {
                "PATH": "/usr/bin",
                "JAVA_HOME": "/opt/jdk",
                "ANDROID_SDK_ROOT": "/opt/sdk",
                "ANDROID_KEYSTORE_BASE64": "secret",
                "ANDROID_KEYSTORE_PASSWORD": "secret",
                "RELEASE_STORE_PASSWORD": "secret",
                "GOOGLE_SERVICES_JSON": "secret",
                "PLAY_SERVICE_ACCOUNT_JSON": "secret",
                "HOMESAFE_CACHE_PASSWORD": "secret",
                "ORG_GRADLE_PROJECT_requireReleaseSigning": "true",
                "ORG_GRADLE_PROJECT_previewBuild": "false",
            }
            env = kp.sanitized_env(work, base_env=ambient)
            self.assertEqual(env["ANDROID_HOME"], "/opt/sdk")
            self.assertTrue(env["PATH"].startswith("/opt/jdk/bin" + os.pathsep))
            self.assertEqual(env["TANDOOR_STRICT_IMPORT"], "1")
            self.assertEqual(env["TANDOOR_CACHE"], "off")
            for forbidden in (
                "ANDROID_KEYSTORE_BASE64",
                "ANDROID_KEYSTORE_PASSWORD",
                "RELEASE_STORE_PASSWORD",
                "GOOGLE_SERVICES_JSON",
                "PLAY_SERVICE_ACCOUNT_JSON",
                "HOMESAFE_CACHE_PASSWORD",
                "ORG_GRADLE_PROJECT_requireReleaseSigning",
                "ORG_GRADLE_PROJECT_previewBuild",
            ):
                self.assertNotIn(forbidden, env)

            with self.assertRaisesRegex(kp.Blocked, "unsupported preview Gradle property"):
                kp.sanitized_env(work, base_env=ambient, preview_env={"ORG_GRADLE_PROJECT_requireReleaseSigning": "true"})


class CheckoutAndTandoorTests(unittest.TestCase):
    def _init_repo(self, root, files):
        root.mkdir(parents=True, exist_ok=True)
        for rel, content in files.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, bytes):
                path.write_bytes(content)
            else:
                path.write_text(content, encoding="utf-8")
        git = ["git", "-c", "user.name=test", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
        subprocess.run([*git, "init", "-q"], cwd=root, check=True)
        subprocess.run([*git, "add", "-A"], cwd=root, check=True)
        subprocess.run([*git, "commit", "-qm", "init"], cwd=root, check=True)

    def test_checkout_strips_committed_android_debug_model_in_disposable_clone(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            src = work / "src"
            dest = work / "dest"
            self._init_repo(src, {
                "gradle.properties": "appVersionBase=1.0\n",
                "tandoor.xdl": 'project { name "HomeSafe" }\n',
                "androidApp/tandoor.xdl": "androidApplication {}\n",
                "tandoor.lock": "[libraries]\n\n[import]\ndebug\nabc\n\n[import scope]\nandroid\n",
            })
            kp.checkout(src, dest, dict(os.environ))
            self.assertFalse((dest / "tandoor.xdl").exists())
            self.assertFalse((dest / "androidApp/tandoor.xdl").exists())
            self.assertFalse((dest / "tandoor.lock").exists())
            # Source checkout stays untouched.
            self.assertTrue((src / "tandoor.lock").is_file())

    def test_checkout_rejects_secrets_and_non_debug_tandoor_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            for idx, extra in enumerate((
                {"keystore.properties": "storeFile=x\n"},
                {"androidApp/google-services.json": "{}\n"},
                {"local.credentials.properties": "test.password=x\n"},
                {"tandoor.xdl": "project {}\n", "tandoor.lock": "[import]\nrelease\nabc\n\n[import scope]\nandroid\n"},
                {"androidApp/tandoor.xdl": "androidApplication {}\n"},
            )):
                src = work / f"src{idx}"
                dest = work / f"dest{idx}"
                self._init_repo(src, {"gradle.properties": "appVersionBase=1.0\n", **extra})
                with self.assertRaises(kp.Blocked):
                    kp.checkout(src, dest, dict(os.environ))

    def test_run_tandoor_fails_closed_on_variant_api_preview_overlay_gap(self):
        report = {
            "ok": False,
            "errors": [
                {"message": "Android-only import differs from Gradle:"},
                {"message": ":androidApp: Gradle adds a source or generated directory that Tandoor does not supply: androidApp/src/preview/res"},
            ],
        }
        proc = subprocess.CompletedProcess(["tandoor"], 1, stdout=json.dumps(report).encode("utf-8"))
        with tempfile.TemporaryDirectory() as tmp, patch.object(subprocess, "run", return_value=proc):
            with self.assertRaises(kp.Blocked) as ctx:
                kp.run_tandoor(Path(tmp), dict(os.environ), "import", "release", "--android-only")
            self.assertIn("variant-source-overlay", str(ctx.exception))
            self.assertIn("unsupported_preview_overlay=androidApp/src/preview/res", str(ctx.exception))

    def test_verify_imported_preview_model_checks_every_preview_field(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            spec = kp.read_preview_spec(REPO_ROOT, version_code=42, release_pr=357)
            model = {
                "modules": [{
                    "path": ":androidApp",
                    "effective": {
                        "applicationId": "com.meticulouscreations.homesafe.preview",
                        "versionCode": 42,
                        "versionName": "1.0.357-preview",
                        "minify": True,
                        "signing": {
                            "alias": "androiddebugkey",
                            "file": str(project / "androidApp/debug-signing.ks"),
                        },
                    },
                    "variantSources": {
                        "res": [str(project / "androidApp/src/preview/res")],
                    },
                }],
            }
            (project / ".tandoor").mkdir()
            (project / ".tandoor/gradle.json").write_text(json.dumps(model), encoding="utf-8")
            (project / "androidApp").mkdir()
            good_xdl = (
                'androidApplication {\n'
                '  debugKeystore "debug-signing.ks"\n'
                '  sources [ release: { res ["src/preview/res"] } ]\n'
                '  versionCode 42\n'
                '  versionName "1.0.357"\n'
                '  buildTypes [ release: {\n'
                '    applicationIdSuffix ".preview"\n'
                '    versionNameSuffix "-preview"\n'
                '    minify true\n'
                '    shrinkResources true\n'
                '    signing :debug\n'
                '  } ]\n'
                '}\n'
            )
            (project / "androidApp/tandoor.xdl").write_text(good_xdl, encoding="utf-8")
            kp.verify_imported_preview_model(project, spec)

            (project / "androidApp/tandoor.xdl").write_text(good_xdl.replace("src/preview/res", "src/main/res"))
            with self.assertRaisesRegex(kp.Blocked, "tandoor.xdl"):
                kp.verify_imported_preview_model(project, spec)
            (project / "androidApp/tandoor.xdl").write_text(good_xdl)

            # Dropping preview overlay from variantSources must fail closed.
            bad_model = json.loads(json.dumps(model))
            bad_model["modules"][0]["variantSources"]["res"] = []
            (project / ".tandoor/gradle.json").write_text(json.dumps(bad_model), encoding="utf-8")
            with self.assertRaisesRegex(kp.Blocked, "src/preview/res"):
                kp.verify_imported_preview_model(project, spec)

            # Wrong versionName in gradle.json must fail closed.
            bad_model = json.loads(json.dumps(model))
            bad_model["modules"][0]["effective"]["versionName"] = "1.0"
            (project / ".tandoor/gradle.json").write_text(json.dumps(bad_model), encoding="utf-8")
            with self.assertRaisesRegex(kp.Blocked, "versionName"):
                kp.verify_imported_preview_model(project, spec)

            # Missing preview suffix in generated XDL must fail closed.
            (project / ".tandoor/gradle.json").write_text(json.dumps(model), encoding="utf-8")
            (project / "androidApp/tandoor.xdl").write_text(good_xdl.replace('applicationIdSuffix ".preview"', ""), encoding="utf-8")
            with self.assertRaisesRegex(kp.Blocked, "tandoor.xdl"):
                kp.verify_imported_preview_model(project, spec)


class ComparePreviewApksTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.env = make_fake_sdk(self.root)
        self.ref_apk = self.root / "gradle/androidApp-release.apk"
        self.cand_apk = self.root / "tandoor/androidApp-release.apk"
        self.ref_r8 = self.root / "gradle/mapping"
        self.cand_r8 = self.root / "tandoor"

    def _build_matching_pair(self):
        make_r8_dir(self.ref_r8, tandoor_layout=False)
        # Candidate uses different obfuscated names for service loader to prove deobfuscated parity.
        cand_map = (
            "# compiler: R8\n"
            "com.meticulouscreations.homesafe.HomeSafeApplication -> com.meticulouscreations.homesafe.HomeSafeApplication:\n"
            "com.meticulouscreations.homesafe.MainActivity -> com.meticulouscreations.homesafe.MainActivity:\n"
            "com.meticulouscreations.homesafe.InternalHelper -> x.y:\n"
            "com.meticulouscreations.homesafe.ServiceApi -> z.a:\n"
            "com.meticulouscreations.homesafe.ServiceImpl -> z.b:\n"
            "ComposeStackTrace -> $$compose:\n"
            "    1:1:void Screen():10:10 -> $m$0\n"
        )
        make_r8_dir(self.cand_r8, tandoor_layout=True, mapping_text=cand_map)
        make_preview_apk(self.ref_apk, res_xml_line=10)
        make_preview_apk(
            self.cand_apk,
            dex_classes=(
                "com.meticulouscreations.homesafe.HomeSafeApplication",
                "com.meticulouscreations.homesafe.MainActivity",
                "x.y",
                "z.b",
            ),
            service_entry=("z.a", "z.b\n"),
            res_xml_line=42,  # Differing binary XML line numbers normalize equal.
        )

    def test_matching_preview_apks_pass_all_static_checks(self):
        self._build_matching_pair()
        responder = make_sdk_tool_responder(ref_apk=self.ref_apk, cand_apk=self.cand_apk)
        with patch.object(kp, "run", side_effect=responder):
            result = kp.compare_preview_apks(
                self.ref_apk,
                self.cand_apk,
                reference_r8=self.ref_r8,
                candidate_r8=self.cand_r8,
                expected_version_code=42,
                expected_version_name="1.0.357-preview",
                expected_cert_sha256=SYNTHETIC_DEBUG_FP,
                expected_abis="arm64-v8a",
                env=self.env,
            )
        self.assertTrue(result["ok"])
        self.assertTrue(result["credential_free"])
        self.assertEqual(result["scope"], "static-preview-apk-parity")
        self.assertTrue(result["checks"]["preview_overlay_verified"])
        self.assertTrue(result["checks"]["baseline_profile_verified"])
        self.assertEqual(result["checks"]["services"], 1)
        self.assertEqual(result["checks"]["abis"], ["arm64-v8a"])
        self.assertGreaterEqual(len(result["unverified_limits"]), 3)

    def test_build_tools_37_and_invalid_signer_reports(self):
        count = b"Number of signers: 1\n"
        v2 = f"V2 Signer: certificate SHA-256 digest: {SYNTHETIC_DEBUG_FP}\n".encode()
        v3 = v2.replace(b"V2", b"V3")
        self.assertEqual(kp.parse_signer(count + v2 + v3, "test"), SYNTHETIC_DEBUG_FP)
        for bad in (count, v2, count + count + v2, count.replace(b"1", b"2") + v2,
                    count + v2 + v3.replace(SYNTHETIC_DEBUG_FP.encode(), OTHER_FP.encode()),
                    count + v2 + b"Signer #2 certificate SHA-256 digest: invalid\n"):
            with self.assertRaises(kp.Blocked):
                kp.parse_signer(bad, "test")

    def test_alias_only_launcher_and_hex_colors(self):
        self._build_matching_pair()
        respond = make_sdk_tool_responder(ref_apk=self.ref_apk, cand_apk=self.cand_apk)

        def alias_only(*args):
            result = respond(*args)
            return b"\n".join(line for line in result.split(b"\n") if not line.startswith(b"launchable-activity:")).replace(
                b"(type 0x1c)0x", b"#"
            )

        with patch.object(kp, "run", side_effect=alias_only):
            result = kp.compare_preview_apks(
                self.ref_apk, self.cand_apk, reference_r8=self.ref_r8, candidate_r8=self.cand_r8,
                expected_cert_sha256=SYNTHETIC_DEBUG_FP, env=self.env,
            )
        self.assertTrue(result["ok"])

    def test_rejects_play_upload_cert_and_signer_mismatch(self):
        self._build_matching_pair()
        with self.assertRaisesRegex(kp.Blocked, "Play upload certificate"):
            kp.compare_preview_apks(
                self.ref_apk,
                self.cand_apk,
                reference_r8=self.ref_r8,
                candidate_r8=self.cand_r8,
                expected_cert_sha256=kp.PLAY_UPLOAD_CERT_SHA256,
                env=self.env,
            )

        responder = make_sdk_tool_responder(
            ref_apk=self.ref_apk,
            cand_apk=self.cand_apk,
            ref_signer=kp.PLAY_UPLOAD_CERT_SHA256,
            cand_signer=kp.PLAY_UPLOAD_CERT_SHA256,
        )
        with patch.object(kp, "run", side_effect=responder), self.assertRaisesRegex(kp.Blocked, "Play upload"):
            kp.compare_preview_apks(
                self.ref_apk, self.cand_apk, reference_r8=self.ref_r8, candidate_r8=self.cand_r8, env=self.env
            )

        responder = make_sdk_tool_responder(
            ref_apk=self.ref_apk, cand_apk=self.cand_apk, ref_signer=SYNTHETIC_DEBUG_FP, cand_signer=OTHER_FP
        )
        with patch.object(kp, "run", side_effect=responder), self.assertRaisesRegex(kp.Blocked, "signing certificate differs"):
            kp.compare_preview_apks(
                self.ref_apk, self.cand_apk, reference_r8=self.ref_r8, candidate_r8=self.cand_r8, env=self.env
            )

    def test_rejects_debuggable_missing_overlay_and_wrong_label(self):
        self._build_matching_pair()
        for label, kwargs, pattern, exp_vn in (
            ("debuggable", {"cand_debuggable": True}, "debuggable=true", "1.0.357-preview"),
            ("testOnly", {"ref_test_only": True}, "testOnly=true", "1.0.357-preview"),
            ("wrong_label", {"cand_label": "HomeSafe"}, "application label", "1.0.357-preview"),
            ("missing_violet_icon", {"cand_icon_colors": ("0xff34322f", "0xff131312")}, "launcher icon overlay", "1.0.357-preview"),
            ("wrong_version_name_expected", {"cand_version_name": "1.0.357"}, "expected versionName", "1.0.357-preview"),
            ("missing_preview_suffix", {"cand_version_name": "1.0.357"}, "-preview", None),
            ("missing_component", {"cand_extra_component": "com.meticulouscreations.homesafe.MissingService"}, "manifest component", "1.0.357-preview"),
        ):
            with self.subTest(label):
                responder = make_sdk_tool_responder(ref_apk=self.ref_apk, cand_apk=self.cand_apk, **kwargs)
                with patch.object(kp, "run", side_effect=responder), self.assertRaisesRegex(kp.Blocked, pattern):
                    kp.compare_preview_apks(
                        self.ref_apk,
                        self.cand_apk,
                        reference_r8=self.ref_r8,
                        candidate_r8=self.cand_r8,
                        expected_version_code=42,
                        expected_version_name=exp_vn,
                        env=self.env,
                    )

    def test_rejects_missing_profile_corrupt_profile_native_diff_and_r8_diff(self):
        cand_dex = (
            "com.meticulouscreations.homesafe.HomeSafeApplication",
            "com.meticulouscreations.homesafe.MainActivity",
            "x.y",
            "z.b",
        )
        responder = make_sdk_tool_responder(ref_apk=self.ref_apk, cand_apk=self.cand_apk)

        # Unminified/unobfuscated candidate DEX (no obfuscated classes matching mapping.txt)
        self._build_matching_pair()
        make_preview_apk(
            self.cand_apk,
            dex_classes=(
                "com.meticulouscreations.homesafe.HomeSafeApplication",
                "com.meticulouscreations.homesafe.MainActivity",
            ),
            service_entry=None,
        )
        with patch.object(kp, "run", side_effect=responder), self.assertRaisesRegex(kp.Blocked, "R8 obfuscated classes"):
            kp.compare_preview_apks(
                self.ref_apk, self.cand_apk, reference_r8=self.ref_r8, candidate_r8=self.cand_r8, env=self.env
            )

        # Missing baseline profile
        self._build_matching_pair()
        make_preview_apk(self.cand_apk, dex_classes=cand_dex, service_entry=("z.a", "z.b\n"), include_profile=False)
        with patch.object(kp, "run", side_effect=responder), self.assertRaisesRegex(kp.Blocked, "missing baseline profile"):
            kp.compare_preview_apks(
                self.ref_apk, self.cand_apk, reference_r8=self.ref_r8, candidate_r8=self.cand_r8, env=self.env
            )

        # Baseline profile bound to wrong DEX CRC
        self._build_matching_pair()
        make_preview_apk(self.cand_apk, dex_classes=cand_dex, service_entry=("z.a", "z.b\n"), corrupt_profile_crc=True)
        with patch.object(kp, "run", side_effect=responder), self.assertRaisesRegex(kp.Blocked, "DEX checksums"):
            kp.compare_preview_apks(
                self.ref_apk, self.cand_apk, reference_r8=self.ref_r8, candidate_r8=self.cand_r8, env=self.env
            )

        # Native library byte diff
        self._build_matching_pair()
        make_preview_apk(
            self.cand_apk,
            dex_classes=cand_dex,
            service_entry=("z.a", "z.b\n"),
            native_bytes=b"\x7fELFdiff",
        )
        with patch.object(kp, "run", side_effect=responder), self.assertRaisesRegex(kp.Blocked, "native library payload"):
            kp.compare_preview_apks(
                self.ref_apk, self.cand_apk, reference_r8=self.ref_r8, candidate_r8=self.cand_r8, env=self.env
            )

        # ZIP compression diff on native library
        self._build_matching_pair()
        make_preview_apk(
            self.cand_apk,
            dex_classes=cand_dex,
            service_entry=("z.a", "z.b\n"),
            native_compress=ZIP_DEFLATED,
        )
        with patch.object(kp, "run", side_effect=responder), self.assertRaisesRegex(kp.Blocked, "compression differs"):
            kp.compare_preview_apks(
                self.ref_apk, self.cand_apk, reference_r8=self.ref_r8, candidate_r8=self.cand_r8, env=self.env
            )

        # R8 configuration rule diff
        self._build_matching_pair()
        (self.cand_r8 / "r8/configuration.txt").write_text("-keep class com.meticulouscreations.homesafe.MainActivity\n", encoding="utf-8")
        with patch.object(kp, "run", side_effect=responder), self.assertRaisesRegex(kp.Blocked, "R8 configuration rules differ"):
            kp.compare_preview_apks(
                self.ref_apk, self.cand_apk, reference_r8=self.ref_r8, candidate_r8=self.cand_r8, env=self.env
            )

        # R8 mapped class diff is redacted (no private class names in error)
        self._build_matching_pair()
        extra_map = (self.cand_r8 / "mapping.txt").read_text(encoding="utf-8") + "com.secret.PrivateClass -> q.r:\n"
        (self.cand_r8 / "mapping.txt").write_text(extra_map, encoding="utf-8")
        with patch.object(kp, "run", side_effect=responder):
            with self.assertRaises(kp.Blocked) as ctx:
                kp.compare_preview_apks(
                    self.ref_apk, self.cand_apk, reference_r8=self.ref_r8, candidate_r8=self.cand_r8, env=self.env
                )
            self.assertIn("R8 mapping classes differ", str(ctx.exception))
            self.assertNotIn("PrivateClass", str(ctx.exception))


class GateOrchestrationTests(unittest.TestCase):
    def _make_source_repo(self, root):
        src = root / "repo"
        src.mkdir()
        files = {
            "gradle.properties": "appVersionBase=1.0\n",
            str(kp.MAIN_STRINGS_REL): '<resources><string name="app_name">HomeSafe</string></resources>\n',
            str(kp.PREVIEW_STRINGS_REL): '<resources><string name="app_name">HomeSafe Preview</string></resources>\n',
            str(kp.MAIN_ICON_BG_REL): '<vector><item color="#34322F"/><item color="#131312"/></vector>\n',
            str(kp.PREVIEW_ICON_BG_REL): '<vector><item color="#7B4FD6"/><item color="#2A1458"/></vector>\n',
            str(kp.DEBUG_KEYSTORE_REL): b"public-debug-ks",
            "gradlew": "#!/bin/sh\nexit 0\n",
            "gradlew.bat": "wrapper",
            "gradle/wrapper/gradle-wrapper.jar": b"wrapper",
            "gradle/wrapper/gradle-wrapper.properties": "fixture",
            "tandoor.lock": "[libraries]\n\n[import]\ndebug\n" + "a" * 32 + "\n\n[import scope]\nandroid\n",
            "tandoor.xdl": 'project { defaultVariant "debug" }\n',
            "androidApp/tandoor.xdl": "androidApplication {}\n",
        }
        for rel, content in files.items():
            p = src / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, bytes):
                p.write_bytes(content)
            else:
                p.write_text(content, encoding="utf-8")
        git = ["git", "-c", "user.name=test", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
        subprocess.run([*git, "init", "-q"], cwd=src, check=True)
        subprocess.run([*git, "add", "-A", "-f"], cwd=src, check=True)
        subprocess.run([*git, "commit", "-qm", "init"], cwd=src, check=True)
        return src

    def test_gate_fails_closed_before_gradle_when_tandoor_import_lacks_preview_overlay(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = self._make_source_repo(root)
            env = make_fake_sdk(root)
            fake_tandoor = root / "tandoor"
            fake_tandoor.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
            fake_tandoor.chmod(0o755)
            work = root / "work"
            work.mkdir()

            seen_import_env = {}
            gradle_called = []

            def fake_run_tandoor(proj, kenv, stage, variant, *args, tandoor_bin="tandoor"):
                seen_import_env.update(kenv)
                raise kp.Blocked(
                    "import: gaps=0 order=0 errors={'variant-source-overlay': 1} "
                    "unsupported_preview_overlay=androidApp/src/preview/res"
                )

            real_run = kp.run

            def spy_run(cwd, renv, args, stage):
                if str(args[0]).endswith("gradlew"):
                    gradle_called.append(args)
                return real_run(cwd, renv, args, stage)

            with (
                patch.object(kp, "export_debug_keystore_sha256", return_value=SYNTHETIC_DEBUG_FP),
                patch.object(kp, "run_tandoor", side_effect=fake_run_tandoor),
                patch.object(kp, "run", side_effect=spy_run),
            ):
                with self.assertRaisesRegex(kp.Blocked, "unsupported_preview_overlay=androidApp/src/preview/res"):
                    kp.gate(src, work, version_code=42, release_pr=357, tandoor_bin=fake_tandoor, base_env=env)

            self.assertEqual(seen_import_env["ORG_GRADLE_PROJECT_previewBuild"], "true")
            self.assertEqual(seen_import_env["ORG_GRADLE_PROJECT_versionCode"], "42")
            self.assertEqual(seen_import_env["ORG_GRADLE_PROJECT_releasePr"], "357")
            self.assertEqual(gradle_called, [])

    @contextmanager
    def preview_gate(self, signer=SYNTHETIC_DEBUG_FP, *, fault=None, after_check=None):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            src = self._make_source_repo(root)
            env = make_fake_sdk(root)
            fake_tandoor = root / "tandoor"
            fake_tandoor.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            fake_tandoor.chmod(0o755)
            work = root / "work"
            work.mkdir()

            recorded = {"tandoor": [], "gradle": None, "compare": None}

            def fake_run_tandoor(proj, kenv, stage, variant, *args, tandoor_bin="tandoor"):
                recorded["tandoor"].append((stage, variant, args, dict(kenv)))
                if stage == "import":
                    recorded["project"] = proj
                    self.assertFalse((proj / "tandoor.lock").exists())
                    (proj / ".tandoor").mkdir(exist_ok=True)
                    (proj / ".gradle").mkdir()
                    (proj / "build").mkdir()
                    (proj / "build/import-only").touch()
                    (Path(kenv["GRADLE_USER_HOME"]) / "import-only").touch()
                    model = {
                        "modules": [{
                            "path": ":androidApp",
                            "effective": {
                                "applicationId": "com.meticulouscreations.homesafe.preview",
                                "versionCode": 42,
                                "versionName": "1.0.357-preview",
                                "minify": True,
                                "signing": {"alias": "androiddebugkey", "file": str(proj / kp.DEBUG_KEYSTORE_REL)},
                            },
                            "variantSources": {"res": [str(proj / kp.PREVIEW_RES_REL)]},
                        }],
                    }
                    (proj / ".tandoor/gradle.json").write_text(json.dumps(model), encoding="utf-8")
                    (proj / "tandoor.xdl").write_text('project {\n  defaultVariant "release"\n}\n', encoding="utf-8")
                    (proj / "tandoor.lock").write_text("[import]\nrelease\n" + "b" * 32 + "\n\n[import scope]\nandroid\n")
                    (proj / "androidApp/tandoor.xdl").write_text(
                        'androidApplication {\n'
                        '  debugKeystore "debug-signing.ks"\n'
                        '  sources [ release: { res ["src/preview/res"] } ]\n'
                        '  versionCode 42\n'
                        '  versionName "1.0.357"\n'
                        '  buildTypes [ release: {\n'
                        '    applicationIdSuffix ".preview"\n'
                        '    versionNameSuffix "-preview"\n'
                        '    minify true\n'
                        '    shrinkResources true\n'
                        '    signing :debug\n'
                        '  } ]\n'
                        '}\n',
                        encoding="utf-8",
                    )
                    return {"ok": True, "variant": "release", "gaps": [], "order": []}
                if stage == "check":
                    return {"ok": True, "variant": "release", "gaps": [], "order": []}
                if stage == "build":
                    recorded["candidate"] = proj
                    recorded["before_build"] = {
                        name: (proj / name).read_bytes() for name in ("tandoor.lock", "tandoor.xdl", "androidApp/tandoor.xdl")
                    }
                    for name in (".tandoor", ".gradle", "build", "androidApp/build", "local.properties",
                                 "gradlew", "gradlew.bat", "gradle/wrapper/gradle-wrapper.jar"):
                        self.assertFalse(os.path.lexists(proj / name), name)
                    self.assertEqual((proj / "gradle/wrapper/gradle-wrapper.properties").read_text(), "fixture")
                    self.assertEqual(list(Path(kenv["GRADLE_USER_HOME"]).iterdir()), [])
                    out_dir = proj / ".tandoor/release/androidApp"
                    make_r8_dir(out_dir, tandoor_layout=True)
                    apk = out_dir / "androidApp-release.apk"
                    make_preview_apk(apk, res_xml_line=42)
                    if fault:
                        fault(proj, kenv)
                    return {"ok": True, "signed": True, "apk": str(apk.relative_to(proj))}
                raise AssertionError(stage)

            real_run = kp.run

            def fake_run(cwd, renv, args, stage):
                if str(args[0]) == "./gradlew":
                    self.assertTrue((cwd / "gradlew").is_file())
                    if after_check:
                        after_check(recorded["project"])
                    recorded["reference"] = cwd
                    recorded["gradle"] = (list(args), dict(renv))
                    out = Path(cwd) / "androidApp/build/outputs"
                    make_r8_dir(out / "mapping/release", tandoor_layout=False)
                    make_preview_apk(out / "apk/release/androidApp-release.apk")
                    return b""
                return real_run(cwd, renv, args, stage)

            compare = kp.compare_preview_apks

            def fake_compare(ref, cand, **kwargs):
                recorded["compare"] = (ref, cand, kwargs)
                tools = make_sdk_tool_responder(ref_apk=ref, cand_apk=cand, ref_signer=signer, cand_signer=signer)
                with patch.object(kp, "run", side_effect=tools):
                    return compare(ref, cand, **kwargs)

            with (
                patch.object(kp, "export_debug_keystore_sha256", return_value=signer),
                patch.object(kp, "run_tandoor", side_effect=fake_run_tandoor),
                patch.object(kp, "run", side_effect=fake_run),
                patch.object(kp, "compare_preview_apks", side_effect=fake_compare),
                patch.object(kp, "check_container") as container,
                patch.object(kp, "check_first_frame", wraps=kp.check_first_frame) as launch,
            ):
                options = dict(version_code=42, release_pr=357, tandoor_bin=fake_tandoor, base_env=env, expected_abis="arm64-v8a")
                yield root, src, options, recorded, container, launch

    def test_candidate_uses_a_fresh_checkout_and_only_the_checked_model(self):
        with self.preview_gate() as (root, src, options, recorded, _, _):
            (src / "untracked").touch()
            kp.gate(src, root / "work", **options)
            project, reference, candidate = (recorded[k] for k in ("project", "reference", "candidate"))
            self.assertEqual(len({project, reference, candidate, src}), 4)
            self.assertTrue((candidate / ".git").is_dir())
            revisions = {subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=folder)
                         for folder in (src, project, reference, candidate)}
            self.assertEqual(len(revisions), 1)
            self.assertFalse((candidate / "untracked").exists())
            self.assertTrue((project / ".tandoor/gradle.json").is_file())
            self.assertTrue((project / "build/import-only").is_file())
            self.assertTrue((reference / "androidApp/build/outputs").is_dir())
            self.assertTrue(recorded["compare"][1].is_relative_to(candidate))
            self.assertIn(b"\ndebug\n", (src / "tandoor.lock").read_bytes())
            self.assertIn(b"\nrelease\n", recorded["before_build"]["tandoor.lock"])
            for name, data in recorded["before_build"].items():
                self.assertEqual((project / name).read_bytes(), data)
                self.assertFalse((candidate / name).samefile(project / name))
            imported, checked, built = [step[3] for step in recorded["tandoor"]]
            self.assertIn("--offline", recorded["tandoor"][1][2])
            for key in ("HOME", "TMPDIR", "ANDROID_USER_HOME", "GRADLE_USER_HOME"):
                self.assertNotIn(built[key], (imported[key], checked[key], recorded["gradle"][1][key]))
            self.assertEqual(built["TANDOOR_STORE"], imported["TANDOOR_STORE"])
            self.assertEqual(built["TANDOOR_STRICT_IMPORT"], "1")

    def reject_candidate(self, **faults):
        with self.preview_gate(kp.PUBLIC_DEBUG_CERT_SHA256, **faults) as (root, src, options, seen, container, _):
            dest = root / "output.apk"
            with self.assertRaises(kp.Blocked):
                kp.gate(src, root / "work", offline_notifications=True, export_apk=dest, **options)
            self.assertFalse(dest.exists())
            self.assertIsNotNone(seen["gradle"])
            self.assertIsNone(seen["compare"])
            container.assert_not_called()
            self.assertEqual("candidate" in seen, "fault" in faults)

    def test_gradle_attempts_are_blocked_even_if_exit_is_ignored(self):
        for name in ("gradle", "gradle.bat", "gradlew", "gradlew.bat"):
            def invoke(project, env):
                # Never run a real tool, even if the guard was not staged.
                guard = project.parent / "no-gradle" / name
                self.assertEqual(shutil.which(name, path=env["PATH"]), str(guard))
                result = subprocess.run([name], cwd=project, env=env, capture_output=True, timeout=5)
                self.assertNotEqual(result.returncode, 0)
                self.assertTrue((guard.parent / "invoked").is_file())

            with self.subTest(command=name):
                self.reject_candidate(fault=invoke)

    def test_gradle_cache_and_candidate_model_changes_prevent_export(self):
        self.reject_candidate(fault=lambda project, env: (Path(env["GRADLE_USER_HOME"]) / "cache").touch())
        for name in ("tandoor.lock", "androidApp/tandoor.xdl", "tandoor.xdl", "extra.xdl",
                     ".tandoor/gradle.json", ".gradle", "gradlew"):
            with self.subTest(file=name):
                self.reject_candidate(fault=lambda project, env: (project / name).write_bytes(b"changed"))

    def test_model_edits_after_offline_check_block_candidate_before_build(self):
        for name in ("androidApp/tandoor.xdl", "tandoor.lock"):
            def rewrite(project):
                path = project / name
                path.write_bytes(path.read_bytes() + b" ")

            with self.subTest(file=name):
                self.reject_candidate(after_check=rewrite)

    def test_gate_passes_exact_preview_properties_and_runs_apk_parity(self):
        with self.preview_gate() as (root, src, options, recorded, container, launch):
            work = root / "work"
            static = kp.gate(src, work, **options)
            launch.assert_not_called()
            self.assertNotIn("apksim_first_frame", static["checks"])
            self.assertNotIn("exported_sha256", static["checks"])
            with patch.object(kp, "compare_preview_apks", side_effect=kp.Blocked("static mismatch")):
                with self.assertRaisesRegex(kp.Blocked, "static mismatch"):
                    kp.gate(src, root / "mismatch", first_frame=True, **options)
            launch.assert_not_called()
            with patch.object(kp, "check_first_frame", side_effect=[None, kp.Blocked("no frame")]):
                with self.assertRaisesRegex(kp.Blocked, "no frame"):
                    kp.gate(src, root / "failed-frame", offline_notifications=True, **options)
            container.assert_not_called()
            recorded["tandoor"].clear()
            res = kp.gate(src, root / "launch", offline_notifications=True, **options)
            ref, cand, _ = recorded["compare"]
            self.assertEqual([c.args[:2] for c in launch.call_args_list], [(ref, "Gradle"), (cand, "Tandoor")])
            self.assertTrue(res["checks"]["apksim_first_frame"])
            self.assertTrue(res["checks"]["apksim_offline_notifications"])
            self.assertEqual(res["scope"], "preview-apk-parity-first-frame-and-offline-notifications")
            self.assertEqual([(c.args[0], c.kwargs["notifications"]) for c in container.call_args_list],
                             [(ref, False), (cand, False), (ref, True), (cand, True)])
            for c in launch.call_args_list:
                self.assertNotIn("ANDROID_KEYSTORE_PASSWORD", c.args[2])

            self.assertTrue(res["ok"])
            self.assertEqual([c[0] for c in recorded["tandoor"]], ["import", "check", "build"])
            # Tandoor build builds an APK (never --bundle) and is locked.
            build_args = recorded["tandoor"][2][2]
            self.assertIn("--locked", build_args)
            self.assertNotIn("--bundle", build_args)
            # Gradle receives exact preview properties and never requireReleaseSigning.
            gradle_args, gradle_env = recorded["gradle"]
            self.assertIn("-PpreviewBuild=true", gradle_args)
            self.assertIn("-PversionCode=42", gradle_args)
            self.assertIn("-PreleasePr=357", gradle_args)
            self.assertIn(":androidApp:assembleRelease", gradle_args)
            self.assertFalse(any("requireReleaseSigning" in a for a in gradle_args))
            self.assertNotIn("ANDROID_KEYSTORE_PASSWORD", gradle_env)
            # Compare receives derived preview identity & pinned public debug cert.
            _, _, cmp_kwargs = recorded["compare"]
            self.assertEqual(cmp_kwargs["expected_package"], "com.meticulouscreations.homesafe.preview")
            self.assertEqual(cmp_kwargs["expected_version_code"], 42)
            self.assertEqual(cmp_kwargs["expected_version_name"], "1.0.357-preview")
            self.assertEqual(cmp_kwargs["expected_label"], "HomeSafe Preview")
            self.assertEqual(cmp_kwargs["expected_cert_sha256"], SYNTHETIC_DEBUG_FP)

    def test_export_delivers_exact_candidate_only_after_both_runtime_checks(self):
        with self.preview_gate(kp.PUBLIC_DEBUG_CERT_SHA256) as (root, src, options, recorded, container, _):
            dest = root / "preview.apk"

            def observe(apk, side, env, *, notifications):
                ref, candidate, _ = recorded["compare"]
                self.assertEqual(apk, ref if side == "Gradle" else candidate)
                self.assertFalse(dest.exists())

            container.side_effect = observe
            report = kp.gate(src, root / "work", export_apk=dest, offline_notifications=True, **options)
            ref, candidate, _ = recorded["compare"]
            self.assertEqual([(c.args[1], c.kwargs["notifications"]) for c in container.call_args_list],
                             [("Gradle", False), ("Tandoor", False), ("Gradle", True), ("Tandoor", True)])
            self.assertNotEqual(candidate.read_bytes(), ref.read_bytes())
            self.assertEqual(dest.read_bytes(), candidate.read_bytes())
            self.assertFalse(dest.is_symlink() or dest.samefile(candidate))
            self.assertEqual(report["checks"]["exported_sha256"], hashlib.sha256(dest.read_bytes()).hexdigest())
            self.assertNotIn(str(dest), json.dumps(report))

    def test_export_requires_pr_identity_and_complete_runtime_checks(self):
        with self.preview_gate(kp.PUBLIC_DEBUG_CERT_SHA256) as (root, src, options, _, container, _):
            dest = root / "preview.apk"
            options.update(offline_notifications=True, export_apk=dest)
            for change in (dict(release_pr=None), dict(release_pr=0), dict(release_pr=True),
                           dict(version_code=0), dict(offline_notifications=False),
                           dict(offline_notifications=False, first_frame=True)):
                with self.subTest(change=change), self.assertRaises(kp.Blocked):
                    kp.gate(src, root / "work", **{**options, **change})
                self.assertFalse(dest.exists())
            container.assert_not_called()

    def test_export_rejects_unpinned_debug_signer_and_incomplete_parity(self):
        with self.preview_gate() as (root, src, options, _, container, _):
            dest = root / "preview.apk"
            with self.assertRaises(kp.Blocked):
                kp.gate(src, root / "work", export_apk=dest, offline_notifications=True, **options)
            self.assertFalse(dest.exists())
            container.assert_not_called()
        with self.preview_gate(kp.PUBLIC_DEBUG_CERT_SHA256) as (root, src, options, _, container, _):
            dest = root / "preview.apk"
            for i, result in enumerate((dict(ok=False, checks={"debug_signing_verified_and_matched": True}),
                                        dict(ok=True, checks={}), dict(ok=True))):
                with patch.object(kp, "compare_preview_apks", return_value=result), self.assertRaises(kp.Blocked):
                    kp.gate(src, root / f"incomplete-{i}", export_apk=dest, offline_notifications=True, **options)
                self.assertFalse(dest.exists())
            container.assert_not_called()

    def test_export_rejects_static_mismatch_and_each_runtime_failure(self):
        with self.preview_gate(kp.PUBLIC_DEBUG_CERT_SHA256) as (root, src, options, _, container, _):
            dest = root / "preview.apk"
            options.update(offline_notifications=True, export_apk=dest)
            with patch.object(kp, "compare_preview_apks", side_effect=kp.Blocked("static mismatch")):
                with self.assertRaisesRegex(kp.Blocked, "static mismatch"):
                    kp.gate(src, root / "static", **options)
            container.assert_not_called()
            self.assertFalse(dest.exists())
            for i in range(4):
                container.side_effect = [None] * i + [kp.Blocked("runtime failure")]
                with self.subTest(step=i), self.assertRaisesRegex(kp.Blocked, "runtime failure"):
                    kp.gate(src, root / f"failed-{i}", **options)
                self.assertFalse(dest.exists())

    def test_export_rejects_candidate_changed_during_verification(self):
        with self.preview_gate(kp.PUBLIC_DEBUG_CERT_SHA256) as (root, src, options, recorded, container, _):
            dest = root / "preview.apk"

            def changed_after_static(ref, candidate, **options):
                candidate.write_bytes(b"changed after static verification")
                return dict(ok=True, checks={"debug_signing_verified_and_matched": True})

            with patch.object(kp, "compare_preview_apks", side_effect=changed_after_static):
                with self.assertRaises(kp.Blocked):
                    kp.gate(src, root / "static", export_apk=dest, offline_notifications=True, **options)
            container.assert_not_called()
            self.assertFalse(dest.exists())

            def replace_candidate(apk, side, env, *, notifications):
                if side == "Tandoor" and notifications:
                    recorded["compare"][1].write_bytes(b"unverified")

            container.side_effect = replace_candidate
            with self.assertRaises(kp.Blocked):
                kp.gate(src, root / "work", export_apk=dest, offline_notifications=True, **options)
            self.assertEqual(container.call_count, 4)
            self.assertFalse(dest.exists())

    def test_export_rejects_unsafe_destinations(self):
        with self.preview_gate(kp.PUBLIC_DEBUG_CERT_SHA256) as (root, src, options, _, container, _):
            work = root / "work"
            existing = root / "existing.apk"
            existing.write_bytes(b"previous")
            link = root / "linked.apk"
            link.symlink_to(existing)
            dangling = root / "dangling.apk"
            dangling.symlink_to(root / "absent.apk")
            alias = root / "alias"
            alias.symlink_to(work, target_is_directory=True)
            for dest in (existing, link, dangling, alias / "unsafe.apk", root / "missing/preview.apk",
                         root / "preview.aab", work / "preview.apk", Path("relative.apk")):
                with self.subTest(dest=dest), self.assertRaises(kp.Blocked):
                    kp.gate(src, work, export_apk=dest, offline_notifications=True, **options)
            self.assertEqual(existing.read_bytes(), b"previous")
            self.assertTrue(link.is_symlink() and dangling.is_symlink())
            self.assertFalse((root / "absent.apk").exists())
            self.assertEqual(list(work.iterdir()), [])
            container.assert_not_called()

    def test_export_snapshot_rejects_links_and_replaced_identical_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            candidate = root / "candidate.apk"
            candidate.write_bytes(b"candidate")
            alias = root / "alias.apk"
            alias.symlink_to(candidate)
            with self.assertRaises(kp.Blocked):
                kp._apk_snapshot(alias)
            alias.unlink()
            alias.hardlink_to(candidate)
            with self.assertRaises(kp.Blocked):
                kp._apk_snapshot(candidate)
            alias.unlink()
            snapshot = kp._apk_snapshot(candidate)
            alias.write_bytes(candidate.read_bytes())
            alias.replace(candidate)
            with self.assertRaises(kp.Blocked):
                kp._export_candidate(candidate, root / "preview.apk", snapshot)
            self.assertEqual(set(root.iterdir()), {candidate})

    def test_export_interruption_or_late_destination_never_publishes_partial_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            dest = root / "preview.apk"
            candidate = root / "candidate.apk"
            candidate.write_bytes(b"candidate")
            snapshot = kp._apk_snapshot(candidate)

            def interrupt(source, target, *args, **kwargs):
                target.write(source.read(2))
                self.assertFalse(dest.exists())
                raise KeyboardInterrupt

            with patch.object(kp.shutil, "copyfileobj", side_effect=interrupt), self.assertRaises(KeyboardInterrupt):
                kp._export_candidate(candidate, dest, snapshot)
            self.assertEqual(set(root.iterdir()), {candidate})

            publish = os.link

            def interrupted_publish(*args, **kwargs):
                publish(*args, **kwargs)
                self.assertEqual(dest.read_bytes(), candidate.read_bytes())
                raise KeyboardInterrupt

            with patch.object(kp.os, "link", side_effect=interrupted_publish), self.assertRaises(KeyboardInterrupt):
                kp._export_candidate(candidate, dest, snapshot)
            self.assertEqual(set(root.iterdir()), {candidate})

            def race(fd):
                dest.write_bytes(b"concurrent")

            with patch.object(kp.os, "fsync", side_effect=race), self.assertRaises(kp.Blocked):
                kp._export_candidate(candidate, dest, snapshot)
            self.assertEqual(dest.read_bytes(), b"concurrent")
            self.assertEqual(set(root.iterdir()), {candidate, dest})

    def test_cli_forwards_export_path_and_pr(self):
        dest = REPO_ROOT / "preview.apk"
        with patch.object(kp, "gate", return_value={"ok": True}) as gate, redirect_stdout(io.StringIO()):
            kp.main(["gate", str(REPO_ROOT), "--export-apk", str(dest), "--release-pr", "357",
                     "--version-code", "42", "--offline-notifications", "--json"])
        self.assertEqual(gate.call_args.kwargs["export_apk"], dest)
        self.assertEqual(gate.call_args.kwargs["release_pr"], 357)
        self.assertEqual(gate.call_args.kwargs["version_code"], 42)
        self.assertTrue(gate.call_args.kwargs["offline_notifications"])

    def test_cli_json_error_reports_redacted_block_and_exits_nonzero(self):
        buf = io.StringIO()
        with patch.object(kp, "gate", side_effect=kp.Blocked("import: gaps=1 order=0 errors={'variant-source-overlay': 1}")):
            with redirect_stdout(buf), self.assertRaises(SystemExit) as ctx:
                kp.main(["gate", str(REPO_ROOT), "--json"])
        self.assertEqual(ctx.exception.code, 1)
        payload = json.loads(buf.getvalue())
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["credential_free"])
        self.assertIn("variant-source-overlay", payload["error"])


class NotificationTests(unittest.TestCase):
    def simulate(self, fault=None):
        alerts = {}
        sent = {}
        messages = []

        def command(line):
            if line == "permission grant POST_NOTIFICATIONS":
                return "ok"
            if line == "permission":
                return "waiting: none; granted: " + ("none" if fault == "permission" else "POST_NOTIFICATIONS")
            if line == "notifications shell":
                rows = list(alerts.values())
                if rows or fault == "baseline":
                    rows.append({"title": "group", "text": "", "key": "group"})
                return base64.b64encode(json.dumps(rows).encode()).decode()
            self.assertTrue(line.startswith("push "))
            message = json.loads(line[5:])
            self.assertEqual(set(message), {"data"})
            data = message["data"]
            self.assertEqual(data["summary"], "1")
            messages.append(data)
            key, when = data["notif_id"], int(data["sent_at"])
            if fault != "no post" and (fault == "stale" or when > sent.get(key, 0)):
                sent[key] = when
                alerts[key] = {"title": data["title"], "text": "" if fault == "body" else data["body"],
                               "key": data["title"] if fault == "replacement" else key}
            return "pushed through receiver"

        with patch.object(notifications.time, "sleep"), patch.object(
                notifications.time, "monotonic", side_effect=range(0, 1000, 5)):
            notifications.exercise(command)
        return messages

    def test_linux_launch_requires_isolation_and_reaps_on_failure(self):
        with (
            patch.object(notifications.sys, "platform", "linux"),
            patch.object(notifications.os, "listdir", return_value=["lo", "eth0"]) as interfaces,
            patch.object(notifications.subprocess, "Popen") as launch,
        ):
            with self.assertRaises(RuntimeError):
                notifications.run("/work/preview.apk")
            launch.assert_not_called()
            interfaces.return_value = ["lo"]
            proc = launch.return_value
            proc.poll.return_value = None
            proc.wait.side_effect = [subprocess.TimeoutExpired("private", 5), 0]
            with patch.object(notifications.time, "monotonic", side_effect=[0, 91]):
                with self.assertRaises(RuntimeError):
                    notifications.run("/work/preview.apk")
            args = launch.call_args.args[0]
            env = launch.call_args.kwargs["env"]
            self.assertEqual(args[:8], ["apksim", "--headless", "--fresh", "--no-autofill",
                                       "--control", "auto", "--control-bind", "127.0.0.1"])
            self.assertIn("--control-token-file", args)
            self.assertNotIn("--no-network", args)
            self.assertEqual(env["APKSIM_HOME"], "/opt/apksim/work")
            self.assertEqual(env["EGL_PLATFORM"], "surfaceless")
            self.assertEqual(env["APKSIM_CANVAS_PREVIEW"], "0")
            proc.terminate.assert_called_once()
            proc.kill.assert_called_once()

    def test_permission_visible_data_only_alerts(self):
        first, update, stale, other = self.simulate()
        self.assertEqual(first["notif_id"], update["notif_id"])
        self.assertEqual(stale["notif_id"], update["notif_id"])
        self.assertLess(int(stale["sent_at"]), int(update["sent_at"]))
        self.assertNotEqual(other["notif_id"], update["notif_id"])

    def test_push_ack_alone_cannot_pass(self):
        for fault in ("permission", "baseline", "no post", "stale", "body", "replacement"):
            with self.subTest(fault=fault), self.assertRaises((RuntimeError, TimeoutError)):
                self.simulate(fault)


class FirstFrameTests(unittest.TestCase):
    container = "a" * 64
    frame = b"[apksim] first-frame            4720 ms\n"

    def simulate(self, start, cleanup=0, *, push=False):
        calls = []
        created = subprocess.CompletedProcess([], 0, stdout=(self.container + "\n").encode())
        removed = subprocess.CompletedProcess([], cleanup)
        responses = iter((created, start, removed))

        def stub(args, **kwargs):
            calls.append(args)
            self.assertEqual(kwargs["env"], {"TMPDIR": tempfile.gettempdir()})
            self.assertGreater(kwargs["timeout"], 0)
            reply = next(responses)
            if isinstance(reply, Exception):
                raise reply
            if args[1] == "start" and not push:
                kwargs["stderr"].write(reply.stderr)
            return reply

        with patch.object(kp.subprocess, "run", side_effect=stub):
            try:
                kp.check_container(Path("/private/app.apk"), "Tandoor", {"TMPDIR": tempfile.gettempdir()}, notifications=push)
            finally:
                self.assertEqual(calls[1:], [
                    ["docker", "start", "--attach", self.container],
                    ["docker", "rm", "--force", self.container],
                ])
        return calls[0]

    def test_pinned_offline_launch_with_only_one_readonly_apk(self):
        create = self.simulate(subprocess.CompletedProcess([], 0, stderr=b"private" * 12000 + b"\n" + self.frame))
        self.assertNotIn("--no-network", create)  # macOS only
        self.assertEqual(create, [
            "docker", "create", "--network", "none", "--log-driver", "none",
            "--mount", "type=bind,src=/private/app.apk,dst=/work/preview.apk,readonly",
            "ghcr.io/aglose/apksim:0.104.0", "--headless", "--fresh",
            "--exit-after-first-frame", "/work/preview.apk",
        ])
        workflow = (REPO_ROOT / ".github/workflows/tandoor-preview.yml").read_text()
        self.assertIn('gate "$PWD" --first-frame', workflow)

    def test_offline_container_runs_only_apk_and_trusted_driver(self):
        create = self.simulate(subprocess.CompletedProcess([], 0, stdout=b"offline notifications passed\n"), push=True)
        self.assertEqual(create, [
            "docker", "create", "--network", "none", "--log-driver", "none",
            "--mount", "type=bind,src=/private/app.apk,dst=/work/preview.apk,readonly",
            "--mount", f"type=bind,src={Path(notifications.__file__).resolve()},dst=/work/check.py,readonly",
            "--entrypoint", "python3", "ghcr.io/aglose/apksim:0.104.0", "-I", "-B", "/work/check.py",
        ])
        workflow = (REPO_ROOT / ".github/workflows/tandoor-preview.yml").read_text()
        self.assertIn('gate "$PWD" --first-frame --offline-notifications', workflow)
        for start in (subprocess.CompletedProcess([], 0, stdout=b"private"),
                      subprocess.CompletedProcess([], 1, stdout=b"offline notifications passed"),
                      subprocess.TimeoutExpired("private", 180)):
            with self.assertRaises(kp.Blocked) as error:
                self.simulate(start, push=True)
            self.assertNotIn("private", str(error.exception))

    def test_launch_errors_are_redacted_and_always_removed(self):
        for start, message in (
            (subprocess.CompletedProcess([], 1, stderr=self.frame + b"private"), "container start failed"),
            (subprocess.CompletedProcess([], 0, stderr=b"private"), "first frame missing"),
            (subprocess.CompletedProcess([], 0, stderr=b"private " + self.frame), "first frame missing"),
            (subprocess.CompletedProcess([], 0, stderr=b"[apksim] first-frame unknown ms"), "first frame missing"),
            (subprocess.TimeoutExpired("private", 180, stderr=self.frame), "container start timed out"),
            (OSError("private"), "container start unavailable"),
        ):
            with self.subTest(message=message), self.assertRaises(kp.Blocked) as error:
                self.simulate(start)
            self.assertEqual(str(error.exception), f"Tandoor preview {message}")

    def test_cleanup_failure_blocks_even_on_first_frame(self):
        with self.assertRaisesRegex(kp.Blocked, "container rm failed"):
            self.simulate(subprocess.CompletedProcess([], 0, stderr=self.frame), cleanup=1)

    def test_launch_failure_has_its_own_cli_scope(self):
        buf = io.StringIO()
        with patch.object(kp, "gate", side_effect=kp.Blocked("Gradle preview first frame missing")) as gate:
            with redirect_stdout(buf), self.assertRaises(SystemExit) as ctx:
                kp.main(["gate", str(REPO_ROOT), "--first-frame", "--json"])
        self.assertTrue(gate.call_args.kwargs["first_frame"])
        self.assertEqual(ctx.exception.code, 1)
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["scope"], "preview-apk-parity-and-first-frame")
        self.assertEqual(payload["error"], "Gradle preview first frame missing")


if __name__ == "__main__":
    unittest.main()
