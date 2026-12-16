#!/usr/bin/env python3
"""Stop camera stream and probe I2C / PCA9685 on PiRacer."""
from __future__ import annotations

import pathlib
import sys

import paramiko

ROOT = pathlib.Path(__file__).resolve().parents[1]
SECRETS = ROOT / "secrets" / "piracer-login.txt"
HOST = "192.168.137.150"

CMD = r"""
set -e
echo "== stop stream =="
kill $(pidof -x mjpeg_stream.py) 2>/dev/null || true
# only kill our mjpeg if still bound
if ss -lntp 2>/dev/null | grep -q ':8080'; then
  fuser -k 8080/tcp 2>/dev/null || true
fi
sleep 1
ss -lntp 2>/dev/null | grep 8080 || echo STREAM_STOPPED

echo "== i2c detect bus 1 =="
i2cdetect -y 1 || true

echo "== packages =="
python3 - <<'PY'
mods = [
    "board",
    "busio",
    "adafruit_pca9685",
    "adafruit_motor",
    "adafruit_servokit",
    "smbus2",
]
for m in mods:
    try:
        __import__(m)
        print(m, "OK")
    except Exception as e:
        print(m, "FAIL", type(e).__name__, e)
PY

echo "== groups/user =="
id
ls -l /dev/i2c-1 2>/dev/null || echo NO_I2C_DEV
"""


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


def main() -> int:
    user, password = load_login()
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(hostname=HOST, username=user, password=password, timeout=20)
    try:
        stdin, stdout, stderr = client.exec_command(CMD, timeout=90)
        sys.stdout.write(stdout.read().decode("utf-8", errors="replace"))
        err = stderr.read().decode("utf-8", errors="replace")
        if err:
            sys.stderr.write(err)
        return stdout.channel.recv_exit_status()
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
