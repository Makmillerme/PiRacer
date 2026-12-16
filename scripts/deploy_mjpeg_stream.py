#!/usr/bin/env python3
"""Stop H.264 preview and start browser MJPEG stream on the Pi."""
from __future__ import annotations

import pathlib
import sys
import time

import paramiko

ROOT = pathlib.Path(__file__).resolve().parents[1]
SECRETS = ROOT / "secrets" / "piracer-login.txt"
LOCAL_SCRIPT = ROOT / "scripts" / "mjpeg_stream.py"
REMOTE_SCRIPT = "/home/piracer/mjpeg_stream.py"
HOST = "192.168.137.150"


def load_login() -> tuple[str, str]:
    user = "piracer"
    password = ""
    for line in SECRETS.read_text(encoding="utf-8").splitlines():
        if line.startswith("Username:"):
            user = line.split(":", 1)[1].strip()
        elif line.startswith("Password:"):
            password = line.split(":", 1)[1].strip()
    if not password:
        raise SystemExit(f"Password not found in {SECRETS}")
    return user, password


def run(client: paramiko.SSHClient, cmd: str, timeout: int = 60) -> tuple[int, str, str]:
    stdin, stdout, stderr = client.exec_command(cmd, timeout=timeout)
    out = stdout.read().decode("utf-8", errors="replace")
    err = stderr.read().decode("utf-8", errors="replace")
    code = stdout.channel.recv_exit_status()
    return code, out, err


def main() -> int:
    user, password = load_login()
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(hostname=HOST, username=user, password=password, timeout=20)
    try:
        # Stop previous streams without matching this SSH command line incorrectly.
        code, out, err = run(
            client,
            "pidof rpicam-vid >/dev/null && kill $(pidof rpicam-vid) || true; "
            "pidof -x mjpeg_stream.py >/dev/null && kill $(pidof -x mjpeg_stream.py) || true; "
            "sleep 1; "
            "pidof rpicam-vid || echo no-rpicam; "
            "pidof -x mjpeg_stream.py || echo no-mjpeg",
        )
        sys.stdout.write(out)
        if err:
            sys.stderr.write(err)

        sftp = client.open_sftp()
        sftp.put(str(LOCAL_SCRIPT), REMOTE_SCRIPT)
        sftp.close()

        code, out, err = run(
            client,
            f"chmod +x {REMOTE_SCRIPT}; "
            f"setsid python3 {REMOTE_SCRIPT} >/tmp/mjpeg_stream.log 2>&1 < /dev/null & "
            "echo STARTED; sleep 3; "
            "pidof -x mjpeg_stream.py || echo NOT_RUNNING; "
            "ss -lntp | grep ':8080' || echo NO_PORT; "
            "tail -n 50 /tmp/mjpeg_stream.log",
            timeout=30,
        )
        sys.stdout.write(out)
        if err:
            sys.stderr.write(err)
        return 0 if "STARTED" in out and "NOT_RUNNING" not in out else 1
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
