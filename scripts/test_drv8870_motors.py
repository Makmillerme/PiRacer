#!/usr/bin/env python3
"""Upload DRV8870 driver, pulse motors, report INA219 current."""
from __future__ import annotations

import pathlib
import sys

import paramiko

ROOT = pathlib.Path(__file__).resolve().parents[1]
SECRETS = ROOT / "secrets" / "piracer-login.txt"
HOST = "192.168.137.150"
REMOTE = "/home/piracer/piracer_app"


def load_login() -> tuple[str, str]:
    user, password = "piracer", ""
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
        stdin, stdout, stderr = client.exec_command(
            "fuser -k 9090/tcp 2>/dev/null || true; sleep 1; echo freed", timeout=30
        )
        print(stdout.read().decode())

        sftp = client.open_sftp()
        try:
            sftp.mkdir(REMOTE)
        except OSError:
            pass
        for name in ("piracer_drv8870.py", "drive_server.py"):
            sftp.put(str(ROOT / "scripts" / name), f"{REMOTE}/{name}")
        sftp.close()

        cmd = rf"""
python3 - <<'PY'
import sys, time
sys.path.insert(0, '{REMOTE}')
from adafruit_ina219 import INA219
from board import SCL, SDA
import busio
from piracer_drv8870 import PiRacerDRV8870

i2c = busio.I2C(SCL, SDA)
bat = INA219(i2c, addr=0x41)

def sample(tag):
    time.sleep(0.25)
    v = bat.bus_voltage + bat.shunt_voltage
    i = bat.current
    print(f'{{tag}}: V={{v:.3f}} I={{i:.1f}}mA')

car = PiRacerDRV8870()
sample('idle')
print('FWD 0.5 for 1.5s')
car.set_throttle_percent(0.5)
sample('fwd')
time.sleep(1.2)
sample('fwd2')
car.set_throttle_percent(0.0)
sample('stop')
print('REV 0.5 for 1.5s')
car.set_throttle_percent(-0.5)
sample('rev')
time.sleep(1.2)
car.stop()
sample('done')
print('OK')
PY
"""
        stdin, stdout, stderr = client.exec_command(cmd, timeout=60)
        print(stdout.read().decode())
        err = stderr.read().decode()
        if err:
            print(err, file=sys.stderr)

        # restart drive server
        start = (
            f"setsid python3 {REMOTE}/drive_server.py >/tmp/drive_server.log 2>&1 < /dev/null & "
            "sleep 2; ss -lntp | grep 9090 || echo NO_PORT; tail -n 15 /tmp/drive_server.log"
        )
        stdin, stdout, stderr = client.exec_command(start, timeout=30)
        print(stdout.read().decode())
        print(stderr.read().decode())
        return 0
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
