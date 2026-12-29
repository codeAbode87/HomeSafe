"""Drive one verified preview APK inside the offline apksim container.

No Firebase connection. A data-only message must reach HomeSafe's own service
to post the alert. Never forward simulator output, payloads or control replies.
"""
import base64
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time


def require(ok):
    if not ok:
        raise RuntimeError("preview notification check failed")


def exercise(command):
    require(command("permission grant POST_NOTIFICATIONS") == "ok")
    require("POST_NOTIFICATIONS" in command("permission").partition("granted: ")[2].split(", "))

    def notifications():
        # The shell, unlike the debug list, shows only permission-visible posts.
        return json.loads(base64.b64decode(command("notifications shell"), validate=True))

    require(notifications() == [])
    nonce = secrets.token_hex(12)

    def push(index, sent_at, other=False):
        title, body = f"title-{nonce}-{index}", f"body-{nonce}-{index}"
        # Summaries have no media jobs. No notification block for FCM to display.
        data = dict(title=title, body=body, notif_id=nonce + ("-other" if other else ""),
                    sent_at=str(sent_at), summary="1")
        reply = command("push " + json.dumps({"data": data}, separators=(",", ":")))
        require(reply.startswith("pushed through "))
        return title, body

    def observe(*expected):
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            rows = notifications()
            alerts = {(row["title"], row["text"]): row["key"] for row in rows if row["text"]}
            # HomeSafe also posts a silent group heading with no body.
            headings = [row for row in rows if row["title"] and not row["text"]]
            if (len(rows) == len(expected) + 1 and len(headings) == 1
                    and set(alerts) == set(expected)):
                return alerts
            time.sleep(0.2)
        raise TimeoutError("notification state missing")

    first = push(1, 1000)
    key = observe(first)[first]
    newer = push(2, 3000)
    require(observe(newer)[newer] == key)
    push(3, 2000)
    # A subsequent independent alert proves delivery is still progressing.
    other = push(4, 4000, other=True)
    observed = observe(newer, other)
    require(observed[newer] == key and observed[other] != key)
    time.sleep(0.5)
    require(observe(newer, other) == observed)


def run(apk):
    with tempfile.TemporaryDirectory() as work:
        token = secrets.token_hex(32)
        auth = Path(work) / "auth"
        auth.write_text(token)
        env = dict(PATH=os.environ["PATH"], HOME=str(Path.home()), TMPDIR=work + "/", LANG="C.UTF-8",
                   APKSIM_CANVAS_PREVIEW="0", APKSIM_STANDBY="0",
                   APKSIM_APK_AOT="0", APKSIM_NO_TRAIN="1")
        args = ["apksim", "--headless", "--fresh", "--no-autofill", "--control", "auto",
                "--control-bind", "127.0.0.1", "--control-token-file", str(auth),
                "--jvm", "-Xmx2g", "--jvm", "-XX:ActiveProcessorCount=2"]
        if sys.platform == "darwin":
            env["APKSIM_HOME"] = str(Path(work) / "state")
            args.extend(["--no-network", "--jvm", f"-Duser.home={work}"])
        else:
            # Linux apksim rejects --no-network. Require Docker's loopback-only namespace.
            require(os.listdir("/sys/class/net") == ["lo"])
            env.update(APKSIM_HOME="/opt/apksim/work", EGL_PLATFORM="surfaceless")
        with tempfile.TemporaryFile(dir=work) as log:
            proc = subprocess.Popen([*args, apk], env=env, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=log)
            try:
                deadline = time.monotonic() + 90
                while True:
                    require(proc.poll() is None and time.monotonic() < deadline)
                    # Read from a separate offset so the child can keep writing.
                    match = re.search(rb"^\[apksim\] control port (\d+)\n",
                                      os.pread(log.fileno(), 2**20, 0), re.MULTILINE)
                    if match:
                        break
                    time.sleep(0.2)
                with socket.create_connection(("127.0.0.1", int(match[1])), timeout=10) as conn:
                    with conn.makefile("rb") as stream:
                        def command(line):
                            conn.sendall((line + "\n").encode())
                            reply = stream.readline(2**20)
                            require(reply.endswith(b"\n") and not reply.startswith(b"error:"))
                            return reply.decode().strip()

                        require(command("auth " + token) == "ok")
                        exercise(command)
                        require(proc.poll() is None)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=5)


if __name__ == "__main__":
    try:
        run("/work/preview.apk")
    except Exception:
        sys.exit(1)
    print("offline notifications passed")
