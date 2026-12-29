"""Exercise the startup FFmpeg selector with an offline wheel and fake executables."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/ci/startup-ffmpeg.sh"
SHA = "c7e46fcec401dd990405049d2e2f475e2b397779df2519b544b8aab515195282"
URL = ("https://files.pythonhosted.org/packages/a0/2d/"
       "43c8522a2038e9d0e7dbdf3a61195ecc31ca576fb1527a528c877e87d973/"
       "imageio_ffmpeg-0.6.0-py3-none-manylinux2014_x86_64.whl")
MEMBER = "imageio_ffmpeg/binaries/ffmpeg-linux-x86_64-v7.0.2"
FFMPEG = r"""#!/bin/sh
echo "$0 $*" >> "$TRACE"
case "$*" in
    *-muxers*)
        echo "  E  rtspx           Wrong muxer"
        [ "$FAULT" = muxer ] || echo "  E  rtsp            RTSP output"
        ;;
    *testsrc2*)
        [ "$FAULT" = empty ] || printf 'fake-video'
        [ "$FAULT" != encoder ] || exit 1
        ;;
    *) exit 1 ;;
esac
"""


class StartupFFmpeg(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.work = self.root / "runner temp"
        self.work.mkdir()
        self.tools = self.root / "tools"
        self.tools.mkdir()
        self.trace = self.root / "probes"
        self.download = self.root / "download"
        self.wheel = self.root / "fixture.whl"
        self.script = self.root / SCRIPT.name
        self.env = dict(PATH=str(self.tools), RUNNER_TEMP=str(self.work), HOME=str(self.root),
                        TRACE=str(self.trace), DOWNLOAD=str(self.download), WHEEL=str(self.wheel),
                        FAULT="", MACHINE="x86_64")
        # Exclude host ffmpeg and network clients even when they are installed.
        for name in ("bash", "chmod", "cp", "dirname", "mkdir", "mktemp", "rm"):
            (self.tools / name).symlink_to(shutil.which(name))
        (self.tools / "python3").symlink_to(sys.executable)
        self.executable("uname", 'case "$1" in -s) echo Linux ;; -m) echo "$MACHINE" ;; esac')
        self.executable("curl", """
echo "$@" >> "$DOWNLOAD"
while [ "$#" -gt 1 ]; do
  if [ "$1" = -o ]; then cp "$WHEEL" "$2"; exit 0; fi
  shift
done
exit 1
""")
        self.fixture()

    def executable(self, name, body):
        tool = self.tools / name
        tool.write_text("#!/bin/sh\n" + body)
        tool.chmod(0o700)

    def fixture(self, member=MEMBER):
        with ZipFile(self.wheel, "w") as wheel:
            wheel.writestr(member, FFMPEG)
            wheel.writestr("unrelated.py", "should not be extracted")
        source = SCRIPT.read_text()
        self.assertIn(URL, source)
        self.assertEqual(source.count(SHA), 1)
        self.script.write_text(source.replace(SHA, hashlib.sha256(self.wheel.read_bytes()).hexdigest()))

    def select(self, *, success=True, **options):
        result = subprocess.run(["bash", self.script], env=dict(self.env, **options), cwd=self.root,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode == 0, success, result)
        if not success:
            self.assertEqual(result.stdout, "")
            self.assertEqual(list(self.work.iterdir()), [])
            return
        directory = Path(result.stdout.strip())
        self.assertTrue(directory.is_absolute())
        self.assertEqual(result.stdout, str(directory) + "\n")
        self.assertTrue((directory / "ffmpeg").is_file())
        return directory

    def test_selector_does_not_mutate_system_packages_or_kill_processes(self):
        self.assertNotRegex(SCRIPT.read_text(), r"\b(?:apt-get|dpkg|sudo|killall|pkill)\b")

    def test_existing_codec_is_probed_without_network(self):
        self.executable("ffmpeg", FFMPEG)
        self.assertEqual(self.select(), self.tools)
        self.assertFalse(self.download.exists())
        trace = self.trace.read_text()
        for flag in ("-muxers", "testsrc2=size=640x360:rate=15", "-c:v libx264", "-profile:v baseline",
                     "-pix_fmt yuv420p", "-g 1", "-frames:v 1"):
            self.assertIn(flag, trace)

    def test_broken_system_encoder_uses_private_verified_wheel(self):
        self.executable("ffmpeg", FFMPEG.replace('echo "$0', 'FAULT=encoder\necho "$0'))
        selected = self.select()
        self.assertTrue(selected.is_relative_to(self.work))
        self.assertEqual((selected / "ffmpeg").read_text(), FFMPEG)
        self.assertEqual({p.name for p in selected.iterdir()}, {"ffmpeg"})
        self.assertEqual(selected.stat().st_mode & 0o077, 0)
        self.assertEqual((selected / "ffmpeg").stat().st_mode & 0o777, 0o700)
        args = self.download.read_text().split()
        for arg in (URL, "--max-time", "--connect-timeout", "--retry-max-time", "--max-filesize", "=https"):
            self.assertIn(arg, args)
        for arg, cap in (("--connect-timeout", 10), ("--max-time", 60), ("--retry-max-time", 120),
                         ("--max-filesize", 33554432)):
            limit = int(args[args.index(arg) + 1])
            self.assertTrue(0 < limit <= cap)
        self.assertIn(str(self.tools / "ffmpeg"), self.trace.read_text())
        self.assertIn(str(selected / "ffmpeg"), self.trace.read_text())

    def test_changed_wheel_must_not_execute_even_if_still_a_valid_zip(self):
        with self.wheel.open("ab") as out:
            out.write(b"tamper")
        self.select(success=False)
        self.assertTrue(self.download.exists())
        self.assertFalse(self.trace.exists())

    def test_unsupported_platform_never_downloads(self):
        self.select(success=False, MACHINE="aarch64")
        self.assertFalse(self.download.exists())

    def test_download_error_is_terminal_even_if_bytes_are_complete(self):
        curl = self.tools / "curl"
        curl.write_text(curl.read_text().replace("exit 0", "exit 28"))
        self.select(success=False)
        self.assertTrue(self.download.exists())
        self.assertFalse(self.trace.exists())

    def test_unsafe_temporary_paths_never_download(self):
        for path in ("", "relative", str(self.work) + ":extra", str(self.work) + "\nextra"):
            with self.subTest(path=path):
                self.select(success=False, RUNNER_TEMP=path)
                self.assertFalse(self.download.exists())

    def test_wrong_member_rejected(self):
        self.fixture("unexpected/ffmpeg")
        self.select(success=False)
        self.assertFalse(self.trace.exists())

    def test_downloaded_binary_must_mux_and_encode_nonempty_frame(self):
        for fault in ("muxer", "encoder", "empty"):
            with self.subTest(fault=fault):
                self.trace.unlink(missing_ok=True)
                self.select(success=False, FAULT=fault)
                self.assertTrue(self.trace.exists())
