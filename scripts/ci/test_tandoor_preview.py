"""Offline synthetic tests for scripts/ci/tandoor_preview.py.

Runs completely offline with no real Gradle build, Tandoor binary, Android SDK,
JDK keytool, keystore access, device launch, or network.
"""

import base64
from contextlib import contextmanager, redirect_stderr, redirect_stdout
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
from scripts.ci import release_manifest, tandoor_preview as kp  # noqa: E402

SYNTHETIC_DEBUG_FP = "1122334455667788" * 4
OTHER_FP = "8877665544332211" * 4
MAP_ID = "ab" * 32


def make_dex(class_names, *, version=b"039", method_ids_size=12, map_id=MAP_ID):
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
    string_blob.extend(b"r8-map-id-" + map_id.encode())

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


def make_baseline_profile(dex_entries, *, prof_version=b"010\0", profm_version=b"002\0", classes=1):
    """Build valid baseline.prof (P/010 or S/015) and baseline.profm (002) bound to DEX entries."""
    body = bytearray()
    for name, dex_bytes in dex_entries.items():
        crc = zlib.crc32(dex_bytes) & 0xFFFFFFFF
        method_ids_size, = struct.unpack_from("<I", dex_bytes, 88)
        name_bytes = name.encode("utf-8")
        body.extend(struct.pack("<HHIII", len(name_bytes), classes, 0, crc, method_ids_size))
        body.extend(name_bytes)
    comp = zlib.compress(bytes(body))
    prof = b"pro\0" + prof_version + struct.pack("<BII", len(dex_entries), len(body), len(comp)) + comp
    meta_body = b"\x00" * 8
    meta_comp = zlib.compress(meta_body)
    profm = b"prm\0" + profm_version + struct.pack("<HII", len(dex_entries), len(meta_body), len(meta_comp)) + meta_comp
    return prof, profm


def make_mapping(directory, *, map_id=MAP_ID, helper="a.b"):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "mapping.txt").write_text(
        "# compiler: R8\n"
        f"# pg_map_id: {map_id}\n"
        "com.meticulouscreations.homesafe.HomeSafeApplication -> com.meticulouscreations.homesafe.HomeSafeApplication:\n"
        "com.meticulouscreations.homesafe.MainActivity -> com.meticulouscreations.homesafe.MainActivity:\n"
        f"com.meticulouscreations.homesafe.InternalHelper -> {helper}:\n"
        "    1:1:void run():10:10 -> a\n"
        "com.meticulouscreations.homesafe.ServiceApi -> c.d:\n"
        "com.meticulouscreations.homesafe.ServiceImpl -> c.e:\n",
        encoding="utf-8",
    )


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
    libraries=tuple(f"lib/{abi}/libdemo.so" for abi in sorted(kp.ABIS)),
    include_profile=True,
    corrupt_profile_crc=False,
    map_id=MAP_ID,
    extra_entries=None,
):
    dex = make_dex(dex_classes, map_id=map_id)
    dex_for_profile = dex if not corrupt_profile_crc else make_dex(["x.y"])
    prof, profm = make_baseline_profile({"classes.dex": dex_for_profile})
    path.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(path, "w") as zf:
        zf.writestr("AndroidManifest.xml", b"manifest", compress_type=ZIP_DEFLATED)
        zf.writestr("resources.arsc", b"arsc", compress_type=ZIP_STORED)
        zf.writestr("classes.dex", dex, compress_type=ZIP_STORED)
        for name in libraries:
            zf.writestr(name, b"\x7fELFdemo", compress_type=ZIP_STORED)
        if include_profile:
            zf.writestr(kp.PROFILE_ENTRY, prof, compress_type=ZIP_STORED)
            zf.writestr(kp.PROFILE_META_ENTRY, profm, compress_type=ZIP_STORED)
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
    signer=SYNTHETIC_DEBUG_FP,
    package=kp.DEFAULT_PREVIEW_PACKAGE,
    version_code=42,
    version_name="1.0.357-preview",
    label="HomeSafe Preview",
    debuggable=False,
    test_only=False,
    icon_colors=("0xff7b4fd6", "0xff2a1458"),
    extra_component=None,
    linked_resources=("raw/unused",),
):
    def fake_run(cwd, env, args, stage):
        tool = Path(args[0]).name
        if tool == "zipalign":
            return b""
        if tool == "apksigner":
            return f"Number of signers: 1\nSigner #1 certificate SHA-256 digest: {signer}\n".encode("ascii")
        if tool == "aapt2":
            sub = args[2]
            linked = Path(args[3]).name == "linked.ap_"
            if sub == "badging":
                return (
                    f"package: name='{package}' versionCode='{version_code}' versionName='{version_name}'\n"
                    "sdkVersion:'33'\n"
                    "targetSdkVersion:'37'\n"
                    f"application-label:'{label}'\n"
                    "launchable-activity: name='com.meticulouscreations.homesafe.AppIconClassic' label='' icon=''\n"
                ).encode("utf-8")
            if sub == "resources":
                return (
                    f"Package name={package} id=7f\n"
                    "  type drawable id=07\n"
                    "    resource 0x7f070001 drawable/ic_launcher_background\n"
                    "      () (file) res/ab.xml type=XML\n"
                    "    resource 0x7f070002 drawable/$ic_launcher_background__0\n"
                    "      () (file) res/cd.xml type=XML\n"
                    "  type string id=0e\n"
                    "    resource 0x7f0e0001 string/app_name\n"
                    f'      () "{label}"\n'
                    + "".join(f"    resource 0x7f0f000{i} {name}\n" for i, name in enumerate(linked_resources) if linked)
                ).encode("utf-8")
            if sub == "xmltree":
                target = args[5]
                if target == "AndroidManifest.xml":
                    dbg_line = "      A: android:debuggable(0x0101000f)=(type 0x12)0xffffffff\n" if debuggable else ""
                    test_line = "      A: android:testOnly(0x01010272)=true\n" if test_only else ""
                    extra_lines = (
                        "      E: service (line=99)\n"
                        f'        A: android:name(0x01010003)="{extra_component}" (Raw: "{extra_component}")\n'
                        if extra_component
                        else ""
                    )
                    return (
                        "N: android=http://schemas.android.com/apk/res/android (line=1)\n"
                        "  E: manifest (line=2)\n"
                        f'    A: package="{package}" (Raw: "{package}")\n'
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
                        for i, color in enumerate(icon_colors)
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
            spec["tandoor_env"],
            {"ORG_GRADLE_PROJECT_versionCode": "42", "ORG_GRADLE_PROJECT_appVersionBase": "1.0.357"},
        )

        default_spec = kp.read_preview_spec(REPO_ROOT)
        self.assertEqual(default_spec["version_code"], 1)
        self.assertEqual(default_spec["version_name"], "1.0-preview")
        self.assertEqual(default_spec["tandoor_env"],
                         {"ORG_GRADLE_PROJECT_versionCode": "1", "ORG_GRADLE_PROJECT_appVersionBase": "1.0"})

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

            with self.assertRaisesRegex(kp.Blocked, "unsupported preview property"):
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

    MODEL = {
        "tandoor.xdl": 'project { name "HomeSafe" }\n',
        "androidApp/tandoor.xdl": "androidApplication {}\n",
        "tandoor.lock": "[libraries]\n\n[import scope]\nandroid\n",
    }

    def test_checkout_keeps_the_committed_model_and_requires_the_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            src = work / "src"
            env = dict(os.environ)
            self._init_repo(src, self.MODEL)
            commit = kp.head_commit(src, env)
            (src / "tandoor.lock").write_text("uncommitted")
            kp.checkout(src, work / "dest", env, commit)
            self.assertEqual(kp._tracked_model(work / "dest", env),
                             {name: text.encode() for name, text in self.MODEL.items()})
            with self.assertRaisesRegex(kp.Blocked, "requested commit"):
                kp.checkout(src, work / "other", env, b"0" * 40 + b"\n")

    def test_checkout_rejects_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            for idx, name in enumerate(("keystore.properties", "androidApp/google-services.json",
                                        "local.credentials.properties", "local.properties")):
                src = work / f"src{idx}"
                self._init_repo(src, {**self.MODEL, name: "{}\n"})
                with self.assertRaisesRegex(kp.Blocked, "credential"):
                    kp.checkout(src, work / f"dest{idx}", dict(os.environ), kp.head_commit(src, dict(os.environ)))

    def test_model_must_be_hand_owned_and_complete(self):
        lock = self.MODEL["tandoor.lock"]
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            for idx, change in enumerate((
                {"tandoor.lock": "[import]\nrelease\n" + "b" * 32 + "\n\n" + lock},
                {"tandoor.lock": lock + "\n[gaps]\nx\n"},
                {"tandoor.lock": "[libraries]\n"},
                {"tandoor.lock": None},
                {"tandoor.xdl": None},
                {"androidApp/tandoor.xdl": None},
            )):
                with self.subTest(change=change):
                    src = work / f"src{idx}"
                    files = {**self.MODEL, **change}
                    self._init_repo(src, {name: text for name, text in files.items() if text is not None})
                    with self.assertRaises(kp.Blocked):
                        kp._tracked_model(src, dict(os.environ))
            src = work / "redirected"
            self._init_repo(src, self.MODEL)
            (src / "tandoor.lock").rename(src / "moved")
            (src / "tandoor.lock").symlink_to("moved")
            with self.assertRaisesRegex(kp.Blocked, "unexpected"):
                kp._tracked_model(src, dict(os.environ))

    def test_build_failures_and_gaps_block_with_redacted_labels(self):
        message = {"message": "/private/secret: tandoor.lock is out of date"}
        for code, report in (
            (1, {"ok": False, "errors": [message]}),
            (0, {"ok": False, "errors": [message]}),
            (0, {"ok": True, "gaps": ["private"], "errors": [message]}),
            (0, {"ok": True, "order": ["private"], "errors": [message]}),
            (1, {"ok": False, "failed": [{"step": "r8 private", "errors": [message]}]}),
        ):
            proc = subprocess.CompletedProcess(["tandoor"], code, stdout=json.dumps(report).encode("utf-8"))
            with self.subTest(report=report), patch.object(subprocess, "run", return_value=proc) as run:
                with self.assertRaisesRegex(kp.Blocked, "'lock': 1") as ctx:
                    kp.build_preview(Path("/"), {}, "tandoor")
                self.assertNotIn("private", str(ctx.exception))
                for flag in ("--locked", "--once", "preview"):
                    self.assertIn(flag, run.call_args.args[0])
        for output in (b"", b"[]", b"private"):
            proc = subprocess.CompletedProcess(["tandoor"], 0, stdout=output)
            with patch.object(subprocess, "run", return_value=proc), self.assertRaisesRegex(kp.Blocked, "no valid JSON"):
                kp.build_preview(Path("/"), {}, "tandoor")


class CheckPreviewApkTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.env = make_fake_sdk(self.root)
        self.apk = self.root / "tandoor/androidApp-preview.apk"
        pinned = patch.object(release_manifest, "differences", return_value=[])
        self.differences = pinned.start()
        self.addCleanup(pinned.stop)

    def check(self, blocked=None, *, tools=None, mapping=None, version_name="1.0.357-preview", **apk):
        make_mapping(self.apk.parent, **(mapping or {}))
        make_preview_apk(self.apk, **apk)
        with patch.object(kp, "run", side_effect=make_sdk_tool_responder(**(tools or {}))):
            return self.verify(blocked, version_name)

    def verify(self, blocked=None, version_name="1.0.357-preview"):
        def check():
            return kp.check_preview_apk(
                self.apk, package=kp.DEFAULT_PREVIEW_PACKAGE, version_code=42, version_name=version_name,
                label="HomeSafe Preview", colors=("ff7b4fd6", "ff2a1458"), cert_sha256=SYNTHETIC_DEBUG_FP, env=self.env)

        if blocked is None:
            return check()
        with self.assertRaisesRegex(kp.Blocked, blocked):
            check()

    def test_a_complete_preview_passes(self):
        result = self.check()
        self.assertTrue(result["ok"])
        self.assertTrue(result["credential_free"])
        self.assertEqual(result["checks"]["services"], 1)
        self.assertEqual(result["checks"]["abis"], sorted(kp.ABIS))
        self.assertEqual(result["checks"]["r8_renamed_classes"], 2)
        manifest, = self.differences.call_args.args
        self.assertEqual((manifest.tag, manifest.get("package")), ("manifest", kp.DEFAULT_PREVIEW_PACKAGE))
        self.assertEqual(manifest.find("application/activity-alias").get("exported"), "true")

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
        self.check()
        respond = make_sdk_tool_responder()

        def alias_only(*args):
            result = respond(*args)
            return b"\n".join(line for line in result.split(b"\n") if not line.startswith(b"launchable-activity:")).replace(
                b"(type 0x1c)0x", b"#"
            )

        with patch.object(kp, "run", side_effect=alias_only):
            self.assertTrue(self.verify()["ok"])

    def test_rejects_wrong_identity_signer_manifest_and_resources(self):
        for blocked, tools in (
            ("Play upload certificate", {"signer": kp.PLAY_UPLOAD_CERT_SHA256}),
            ("expected debug certificate", {"signer": OTHER_FP}),
            ("debuggable=true", {"debuggable": True}),
            ("testOnly=true", {"test_only": True}),
            ("label does not match", {"label": "HomeSafe"}),
            ("launcher icon overlay", {"icon_colors": ("0xff34322f", "0xff131312")}),
            ("package does not match", {"package": "com.meticulouscreations.homesafe"}),
            ("version_code does not match", {"version_code": 43}),
            ("version_name does not match", {"version_name": "1.0.357"}),
            ("manifest component", {"extra_component": "com.meticulouscreations.homesafe.MissingService"}),
            ("resources are not shrunk", {"linked_resources": ()}),
        ):
            with self.subTest(blocked):
                self.check(blocked, tools=tools)

    def test_names_unexpected_manifest_entries(self):
        self.differences.return_value = ["+ uses-permission android.permission.CAMERA"]
        with redirect_stderr(io.StringIO()) as err:
            self.check("release-manifest.txt")
        self.assertIn(self.differences.return_value[0], err.getvalue())

    def test_rejects_wrong_code_profile_libraries_and_services(self):
        app = ("com.meticulouscreations.homesafe.HomeSafeApplication", "com.meticulouscreations.homesafe.MainActivity")
        for blocked, apk in (
            ("R8 obfuscated classes", {"dex_classes": app, "service_entry": None}),
            ("does not belong to the DEX", {"map_id": "cd" * 32}),
            ("does not belong to the DEX", {"mapping": {"map_id": "cd" * 32}}),
            ("invalid R8 mapping.txt", {"mapping": {"map_id": "private"}}),
            ("missing baseline profile", {"include_profile": False}),
            ("DEX checksums", {"corrupt_profile_crc": True}),
            ("ABIs do not match", {"libraries": ("lib/arm64-v8a/libdemo.so",)}),
            ("ABIs do not match", {"libraries": ()}),
            ("malformed native library", {"extra_entries": {"lib/x86/nested/libdemo.so": b""}}),
            ("service loader provider", {"service_entry": ("c.d", "c.missing\n")}),
            ("service loader provider", {"service_entry": ("c.d", "# none\n")}),
            ("unexpected DEX", {"extra_entries": {"other.dex": b""}}),
        ):
            with self.subTest(blocked, apk=apk):
                self.check(blocked, **apk)
        self.apk.write_bytes(b"not a ZIP")
        with patch.object(kp, "run", side_effect=make_sdk_tool_responder()):
            self.verify("unreadable preview APK")

    def test_an_empty_profile_is_not_enough(self):
        dex = make_dex(["a.b"])
        metadata = {"classes.dex": kp.parse_dex_bytes(dex, "test")}
        kp.validate_baseline_profile(*make_baseline_profile({"classes.dex": dex}), metadata, "test")
        with self.assertRaisesRegex(kp.Blocked, "empty baseline profile"):
            kp.validate_baseline_profile(*make_baseline_profile({"classes.dex": dex}, classes=0), metadata, "test")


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
            "tandoor.lock": "[libraries]\n\n[import scope]\nandroid\n",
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

    @contextmanager
    def preview_gate(self, signer=SYNTHETIC_DEBUG_FP, *, fault=None):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            src = self._make_source_repo(root)
            env = make_fake_sdk(root)
            fake_tandoor = root / "tandoor"
            fake_tandoor.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            fake_tandoor.chmod(0o755)
            work = root / "work"
            work.mkdir()

            recorded = {"steps": [], "checked": None}

            def fake_build(proj, kenv, tandoor_bin):
                recorded["steps"].append("tandoor")
                recorded["candidate"], recorded["build_env"] = proj, dict(kenv)
                for name in (".tandoor", ".gradle", "build", "androidApp/build", "local.properties",
                             "gradlew", "gradlew.bat", "gradle/wrapper/gradle-wrapper.jar"):
                    self.assertFalse(os.path.lexists(proj / name), name)
                self.assertEqual(list(Path(kenv["GRADLE_USER_HOME"]).iterdir()), [])
                out_dir = proj / ".tandoor/preview/androidApp"
                make_mapping(out_dir)
                apk = out_dir / "androidApp-preview.apk"
                make_preview_apk(apk)
                report = {"ok": True, "signed": True, "apk": str(apk)}
                changed = fault(proj, kenv, report) if fault else None
                return changed if isinstance(changed, dict) else report

            check = kp.check_preview_apk

            def fake_check(apk, **kwargs):
                recorded["steps"].append("check")
                recorded["checked"] = (apk, kwargs)
                with patch.object(kp, "run", side_effect=make_sdk_tool_responder(signer=signer)), \
                        patch.object(release_manifest, "differences", return_value=[]):
                    return check(apk, **kwargs)

            with (
                patch.object(kp, "export_debug_keystore_sha256", return_value=signer),
                patch.object(kp, "build_preview", side_effect=fake_build),
                patch.object(kp, "check_preview_apk", side_effect=fake_check),
                patch.object(kp, "check_container") as container,
                patch.object(kp, "check_first_frame", wraps=kp.check_first_frame) as launch,
            ):
                options = dict(version_code=42, release_pr=357, tandoor_bin=fake_tandoor, base_env=env)
                yield root, src, options, recorded, container, launch

    def test_candidate_builds_the_committed_model_in_its_own_checkout(self):
        with self.preview_gate() as (root, src, options, recorded, _, _):
            (src / "untracked").touch()
            tracked = (src / "androidApp/tandoor.xdl").read_bytes()
            (src / "androidApp/tandoor.xdl").write_text("uncommitted")
            kp.gate(src, root / "work", **options)
            candidate = recorded["candidate"]
            self.assertNotEqual(candidate, src)
            revisions = {subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=folder)
                         for folder in (src, candidate)}
            self.assertEqual(len(revisions), 1)
            self.assertFalse((candidate / "untracked").exists())
            self.assertTrue(recorded["checked"][0].is_relative_to(candidate))
            self.assertEqual((candidate / "androidApp/tandoor.xdl").read_bytes(), tracked)
            built = recorded["build_env"]
            for key in ("HOME", "TMPDIR", "ANDROID_USER_HOME", "GRADLE_USER_HOME", "TANDOOR_STORE"):
                self.assertTrue(Path(built[key]).is_relative_to(root / "work"))
            self.assertEqual(built["TANDOOR_STRICT_IMPORT"], "1")

    def reject_candidate(self, **faults):
        with self.preview_gate(kp.PUBLIC_DEBUG_CERT_SHA256, **faults) as (root, src, options, seen, container, _):
            dest = root / "output.apk"
            with self.assertRaises(kp.Blocked):
                kp.gate(src, root / "work", offline_notifications=True, export_apk=dest, **options)
            self.assertFalse(dest.exists())
            self.assertIn("candidate", seen)
            self.assertIsNone(seen["checked"])
            container.assert_not_called()

    def test_gradle_attempts_are_blocked_even_if_exit_is_ignored(self):
        for name in ("gradle", "gradle.bat", "gradlew", "gradlew.bat"):
            def invoke(project, env, report):
                # Never run a real tool, even if the guard was not staged.
                guard = project.parent / "no-gradle" / name
                self.assertEqual(shutil.which(name, path=env["PATH"]), str(guard))
                result = subprocess.run([name], cwd=project, env=env, capture_output=True, timeout=5)
                self.assertNotEqual(result.returncode, 0)
                self.assertTrue((guard.parent / "invoked").is_file())

            with self.subTest(command=name):
                self.reject_candidate(fault=invoke)

    def test_gradle_cache_and_candidate_model_changes_prevent_export(self):
        self.reject_candidate(fault=lambda project, env, report: (Path(env["GRADLE_USER_HOME"]) / "cache").touch())
        for name in ("tandoor.lock", "androidApp/tandoor.xdl", "tandoor.xdl", "extra.xdl",
                     ".tandoor/gradle.json", ".gradle", "gradlew"):
            with self.subTest(file=name):
                self.reject_candidate(fault=lambda project, env, report: (project / name).write_text("changed"))

    def test_unsigned_redirected_or_misplaced_output_blocks(self):
        def redirect(project, env, report):
            apk = project / report["apk"]
            apk.rename(project / "elsewhere.apk")
            apk.symlink_to(project / "elsewhere.apk")

        for fault in (lambda project, env, report: {**report, "signed": False},
                      lambda project, env, report: {**report, "apk": str(project / ".tandoor/release/androidApp/androidApp-release.apk")},
                      lambda project, env, report: {"ok": True, "signed": True},
                      lambda project, env, report: (project / report["apk"]).unlink(),
                      redirect):
            self.reject_candidate(fault=fault)

    def test_commit_change_blocks(self):
        def commit(project, env, report):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
                            "commit", "-q", "--allow-empty", "-m", "other"], cwd=project, check=True)

        self.reject_candidate(fault=commit)

    def test_gate_checks_the_expected_preview_before_launching_it(self):
        with self.preview_gate() as (root, src, options, recorded, container, launch):
            static = kp.gate(src, root / "work", **options)
            launch.assert_not_called()
            self.assertNotIn("apksim_first_frame", static["checks"])
            self.assertNotIn("exported_sha256", static["checks"])
            with patch.object(kp, "check_preview_apk", side_effect=kp.Blocked("static mismatch")):
                with self.assertRaisesRegex(kp.Blocked, "static mismatch"):
                    kp.gate(src, root / "mismatch", first_frame=True, **options)
            launch.assert_not_called()
            with patch.object(kp, "check_first_frame", side_effect=kp.Blocked("no frame")):
                with self.assertRaisesRegex(kp.Blocked, "no frame"):
                    kp.gate(src, root / "failed-frame", offline_notifications=True, **options)
            container.assert_not_called()
            recorded["steps"].clear()
            res = kp.gate(src, root / "launch", offline_notifications=True, **options)
            apk, expected = recorded["checked"]
            self.assertTrue(res["ok"])
            self.assertTrue(res["checks"]["apksim_first_frame"])
            self.assertTrue(res["checks"]["apksim_offline_notifications"])
            self.assertEqual(res["scope"], "preview-apk-first-frame-and-offline-notifications")
            self.assertEqual([(c.args[:2], c.kwargs["notifications"]) for c in container.call_args_list],
                             [((apk, "Tandoor"), False), ((apk, "Tandoor"), True)])
            self.assertNotIn("ANDROID_KEYSTORE_PASSWORD", launch.call_args.args[2])
            self.assertEqual(recorded["steps"], ["tandoor", "check"])
            self.assertEqual({k: v for k, v in recorded["build_env"].items() if k.startswith("ORG_GRADLE_PROJECT_")},
                             {"ORG_GRADLE_PROJECT_versionCode": "42", "ORG_GRADLE_PROJECT_appVersionBase": "1.0.357"})
            del expected["env"], expected["build_tools_version"]
            self.assertEqual(expected, {
                "package": "com.meticulouscreations.homesafe.preview", "version_code": 42,
                "version_name": "1.0.357-preview", "label": "HomeSafe Preview",
                "colors": ("ff7b4fd6", "ff2a1458"), "cert_sha256": SYNTHETIC_DEBUG_FP})

    def test_export_delivers_the_checked_apk_only_after_both_runtime_checks(self):
        with self.preview_gate(kp.PUBLIC_DEBUG_CERT_SHA256) as (root, src, options, recorded, container, _):
            dest = root / "preview.apk"

            def observe(apk, side, env, *, notifications):
                self.assertEqual(apk, recorded["checked"][0])
                self.assertFalse(dest.exists())

            container.side_effect = observe
            report = kp.gate(src, root / "work", export_apk=dest, offline_notifications=True, **options)
            candidate = recorded["checked"][0]
            self.assertEqual([c.kwargs["notifications"] for c in container.call_args_list], [False, True])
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

    def test_export_rejects_unpinned_debug_signer_and_incomplete_checks(self):
        with self.preview_gate() as (root, src, options, _, container, _):
            dest = root / "preview.apk"
            with self.assertRaises(kp.Blocked):
                kp.gate(src, root / "work", export_apk=dest, offline_notifications=True, **options)
            self.assertFalse(dest.exists())
            container.assert_not_called()
        with self.preview_gate(kp.PUBLIC_DEBUG_CERT_SHA256) as (root, src, options, _, container, _):
            dest = root / "preview.apk"
            for i, result in enumerate((dict(ok=False, checks={"debug_signing_verified": True}),
                                        dict(ok=True, checks={}), dict(ok=True))):
                with patch.object(kp, "check_preview_apk", return_value=result), self.assertRaises(kp.Blocked):
                    kp.gate(src, root / f"incomplete-{i}", export_apk=dest, offline_notifications=True, **options)
                self.assertFalse(dest.exists())
            container.assert_not_called()

    def test_export_rejects_static_mismatch_and_each_runtime_failure(self):
        with self.preview_gate(kp.PUBLIC_DEBUG_CERT_SHA256) as (root, src, options, _, container, _):
            dest = root / "preview.apk"
            options.update(offline_notifications=True, export_apk=dest)
            with patch.object(kp, "check_preview_apk", side_effect=kp.Blocked("static mismatch")):
                with self.assertRaisesRegex(kp.Blocked, "static mismatch"):
                    kp.gate(src, root / "static", **options)
            container.assert_not_called()
            self.assertFalse(dest.exists())
            for i in range(2):
                container.side_effect = [None] * i + [kp.Blocked("runtime failure")]
                with self.subTest(step=i), self.assertRaisesRegex(kp.Blocked, "runtime failure"):
                    kp.gate(src, root / f"failed-{i}", **options)
                self.assertFalse(dest.exists())

    def test_export_rejects_candidate_changed_during_verification(self):
        with self.preview_gate(kp.PUBLIC_DEBUG_CERT_SHA256) as (root, src, options, recorded, container, _):
            dest = root / "preview.apk"

            def changed_after_static(candidate, **options):
                candidate.write_bytes(b"changed after static verification")
                return dict(ok=True, checks={"debug_signing_verified": True})

            with patch.object(kp, "check_preview_apk", side_effect=changed_after_static):
                with self.assertRaises(kp.Blocked):
                    kp.gate(src, root / "static", export_apk=dest, offline_notifications=True, **options)
            container.assert_not_called()
            self.assertFalse(dest.exists())

            def replace_candidate(apk, side, env, *, notifications):
                if notifications:
                    recorded["checked"][0].write_bytes(b"unverified")

            container.side_effect = replace_candidate
            with self.assertRaises(kp.Blocked):
                kp.gate(src, root / "work", export_apk=dest, offline_notifications=True, **options)
            self.assertEqual(container.call_count, 2)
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
        with patch.object(kp, "gate", side_effect=kp.Blocked("build: errors={'lock': 1}")):
            with redirect_stdout(buf), self.assertRaises(SystemExit) as ctx:
                kp.main(["gate", str(REPO_ROOT), "--json"])
        self.assertEqual(ctx.exception.code, 1)
        payload = json.loads(buf.getvalue())
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["credential_free"])
        self.assertIn("lock", payload["error"])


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
        with patch.object(kp, "gate", side_effect=kp.Blocked("Tandoor preview first frame missing")) as gate:
            with redirect_stdout(buf), self.assertRaises(SystemExit) as ctx:
                kp.main(["gate", str(REPO_ROOT), "--first-frame", "--json"])
        self.assertTrue(gate.call_args.kwargs["first_frame"])
        self.assertEqual(ctx.exception.code, 1)
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["scope"], "preview-apk-and-first-frame")
        self.assertEqual(payload["error"], "Tandoor preview first frame missing")


if __name__ == "__main__":
    unittest.main()
