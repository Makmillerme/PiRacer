#!/usr/bin/env python3
"""Scan I2C bus 1 via smbus2 on the Pi."""
from __future__ import annotations

import pathlib
import sys

import paramiko

ROOT = pathlib.Path(__file__).resolve().parents[1]
SECRETS = ROOT / "secrets" / "piracer-login.txt"
HOST = "192.168.137.150"

REMOTE = r"""
python3 - <<'PY'
from smbus2 import SMBus
print("scanning /dev/i2c-1 ...")
found = []
with SMBus(1) as bus:
    for addr in range(0x03, 0x78):
        try:
            bus.write_quick(addr)
            found.append(addr)
            print(f"  0x{addr:02x}")
        except OSError:
            pass
if not found:
    print("NO_DEVICES")
else:
    print("FOUND", ",".join(f"0x{a:02x}" for a in found))
PY
sudo apt-get install -y i2c-tools >/tmp/i2c-tools-install.log 2>&1 || true
command -v i2cdetect && i2cdetect -y 1 || true
"""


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
        stdin, stdout, stderr = client.exec_command(REMOTE, timeout=180)
        sys.stdout.write(stdout.read().decode("utf-8", errors="replace"))
        err = stderr.read().decode("utf-8", errors="replace")
        if err:
            sys.stderr.write(err)
        return stdout.channel.recv_exit_status()
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
