#!/usr/bin/env python3
"""Install actuator Python deps on Pi and deploy drive_server."""
from __future__ import annotations

import pathlib
import sys

import paramiko

ROOT = pathlib.Path(__file__).resolve().parents[1]
SECRETS = ROOT / "secrets" / "piracer-login.txt"
HOST = "192.168.137.150"
REMOTE_DIR = "/home/piracer/piracer_app"


def load_login() -> tuple[str, str]:
    user = "piracer"
    password = ""
    for line in SECRETS.read_text(encoding="utf-8").splitlines():
        if line.startswith("Username:"):
            user = line.split(":", 1)[1].strip()
        elif line.startswith("Password:"):
            password = line.split(":", 1)[1].strip()
    return user, password


def main() -> int:
    user, password = load_login()
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(hostname=HOST, username=user, password=password, timeout=20)
    try:
        install = (
            "sudo apt-get install -y i2c-tools python3-pip >/tmp/apt-drive.log 2>&1; "
            "python3 -m pip install --user --break-system-packages "
            "adafruit-blinka adafruit-circuitpython-pca9685 "
            "adafruit-circuitpython-ina219 adafruit-circuitpython-ssd1306 "
            "piracer-py >/tmp/pip-drive.log 2>&1; "
            "echo PIP_EXIT:$?; "
            "python3 -c 'from piracer.vehicles import PiRacerStandard; print(PiRacerStandard)'"
        )
        stdin, stdout, stderr = client.exec_command(install, timeout=600)
        sys.stdout.write(stdout.read().decode("utf-8", errors="replace"))
        sys.stderr.write(stderr.read().decode("utf-8", errors="replace"))

        sftp = client.open_sftp()
        try:
            sftp.mkdir(REMOTE_DIR)
        except OSError:
            pass
        sftp.put(str(ROOT / "scripts" / "drive_server.py"), f"{REMOTE_DIR}/drive_server.py")
        sftp.close()

        # stop old server if any
        stop = (
            "fuser -k 9090/tcp 2>/dev/null || true; "
            "pkill -f '/home/piracer/piracer_app/drive_server.py' 2>/dev/null || true; "
            "sleep 1; echo STOPPED"
        )
        # NOTE: avoid putting 'drive_server.py' alone with pkill -f self-match issues;
        # use fuser on port primarily.
        stdin, stdout, stderr = client.exec_command(
            "fuser -k 9090/tcp 2>/dev/null || true; sleep 1; echo STOPPED", timeout=30
        )
        sys.stdout.write(stdout.read().decode("utf-8", errors="replace"))

        start = (
            f"setsid python3 {REMOTE_DIR}/drive_server.py "
            f">/tmp/drive_server.log 2>&1 < /dev/null & "
            "sleep 3; "
            "ss -lntp | grep 9090 || echo NO_PORT; "
            "tail -n 40 /tmp/drive_server.log"
        )
        stdin, stdout, stderr = client.exec_command(start, timeout=60)
        sys.stdout.write(stdout.read().decode("utf-8", errors="replace"))
        sys.stderr.write(stderr.read().decode("utf-8", errors="replace"))
        return 0
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
