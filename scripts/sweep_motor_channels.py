#!/usr/bin/env python3
"""Sweep possible S3/S4 channel pairs; report INA219 current."""
from __future__ import annotations

import pathlib
import sys

import paramiko

ROOT = pathlib.Path(__file__).resolve().parents[1]
SECRETS = ROOT / "secrets" / "piracer-login.txt"
HOST = "192.168.137.150"

REMOTE = r"""
fuser -k 9090/tcp 2>/dev/null || true
sleep 1
python3 - <<'PY'
import time
from board import SCL, SDA
import busio
from adafruit_pca9685 import PCA9685
from adafruit_ina219 import INA219

i2c = busio.I2C(SCL, SDA)
bat = INA219(i2c, addr=0x41)
motor = PCA9685(i2c, address=0x60)
motor.frequency = 1000
MAX=0xFFFF

def sample(tag):
    time.sleep(0.3)
    v=bat.bus_voltage+bat.shunt_voltage
    i=bat.current
    print(f'{tag}: V={v:.3f} I={i:.1f}mA', flush=True)
    return i

def clear():
    for c in range(16):
        motor.channels[c].duty_cycle = 0

pairs=[(2,3),(3,4),(0,1),(1,2),(4,5),(5,6),(6,7),(7,8)]
sample('idle')
for a,b in pairs:
    clear()
    motor.channels[a].duty_cycle = int(MAX*0.7)
    motor.channels[b].duty_cycle = 0
    i1=sample(f'pair {a}/{b} A=pwm B=0')
    clear()
    motor.channels[a].duty_cycle = 0
    motor.channels[b].duty_cycle = int(MAX*0.7)
    i2=sample(f'pair {a}/{b} A=0 B=pwm')
    clear()
    if abs(i1)>20 or abs(i2)>20:
        print(f'CURRENT HIT on {a}/{b}')
clear()
sample('done')
print('If all near 0mA: check board switch S1 ON + motor plugs H1/H2')
PY
"""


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
        stdin, stdout, stderr = client.exec_command(REMOTE, timeout=120)
        sys.stdout.write(stdout.read().decode())
        err = stderr.read().decode()
        if err:
            sys.stderr.write(err)
        return stdout.channel.recv_exit_status()
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
