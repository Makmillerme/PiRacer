#!/usr/bin/env python3
"""Diagnose PiRacer Standard motor path on the Pi."""
from __future__ import annotations

import pathlib
import sys

import paramiko

ROOT = pathlib.Path(__file__).resolve().parents[1]
SECRETS = ROOT / "secrets" / "piracer-login.txt"
HOST = "192.168.137.150"

REMOTE = r"""
python3 - <<'PY'
import time
from smbus2 import SMBus

print('=== I2C scan ===')
with SMBus(1) as bus:
    found=[]
    for a in range(0x03,0x78):
        try:
            bus.write_quick(a); found.append(a)
        except OSError:
            pass
    print(' '.join(f'0x{a:02x}' for a in found) or 'NONE')

from board import SCL, SDA
import busio
from adafruit_pca9685 import PCA9685
from adafruit_ina219 import INA219

i2c = busio.I2C(SCL, SDA)
bat = INA219(i2c, addr=0x41)
v = bat.bus_voltage + bat.shunt_voltage
i = bat.current
p = bat.power
print(f'=== INA219 === V={v:.3f}V I={i:.1f}mA P={p:.3f}W')

steer = PCA9685(i2c, address=0x40)
motor = PCA9685(i2c, address=0x60)
print(f'steer freq was {steer.frequency}, motor freq was {motor.frequency}')

# Channel map from piracer_py PiRacerStandard
LEFT_IN1, LEFT_IN2, LEFT_PWM = 5, 6, 7
RIGHT_IN1, RIGHT_IN2, RIGHT_PWM = 1, 2, 0
MAX = 0xFFFF

def dump(tag):
    chans = [LEFT_IN1, LEFT_IN2, LEFT_PWM, RIGHT_IN1, RIGHT_IN2, RIGHT_PWM]
    vals = {c: motor.channels[c].duty_cycle for c in chans}
    print(tag, vals)

def set_fwd(duty_frac=0.4, freq=50):
    motor.frequency = freq
    raw = int(MAX * duty_frac)
    motor.channels[LEFT_IN1].duty_cycle = MAX
    motor.channels[LEFT_IN2].duty_cycle = 0
    motor.channels[RIGHT_IN1].duty_cycle = 0
    motor.channels[RIGHT_IN2].duty_cycle = MAX
    motor.channels[LEFT_PWM].duty_cycle = raw
    motor.channels[RIGHT_PWM].duty_cycle = raw
    dump(f'FWD freq={freq} duty={duty_frac}')

def stop():
    for c in range(16):
        motor.channels[c].duty_cycle = 0
    dump('STOP')

print('=== piracer map @50Hz ===')
set_fwd(0.5, 50)
time.sleep(1.5)
stop()
time.sleep(0.3)

print('=== piracer map @1600Hz (Adafruit motor style) ===')
set_fwd(0.5, 1600)
time.sleep(1.5)
stop()
time.sleep(0.3)

# Alternate FeatherWing-like mapping sometimes seen on clones
print('=== alt map Mot1=8/9/10 Mot2=13/11/12 @1600Hz ===')
motor.frequency = 1600
for c in range(16):
    motor.channels[c].duty_cycle = 0
motor.channels[8].duty_cycle = MAX   # PWMA hold high variant: actually PWM
# Try classic: PWM=8 IN2=9 IN1=10 and PWM=13 IN1=11 IN2=12 with IN toggles + PWM duty
motor.channels[10].duty_cycle = MAX  # IN1
motor.channels[9].duty_cycle = 0     # IN2
motor.channels[8].duty_cycle = int(MAX*0.5)
motor.channels[11].duty_cycle = 0
motor.channels[12].duty_cycle = MAX
motor.channels[13].duty_cycle = int(MAX*0.5)
print('alt applied')
time.sleep(1.5)
stop()

print('=== DONE ===')
print('Listen/feel: did wheels spin on any of the three attempts?')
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
        # free PCA9685 from drive_server
        stdin, stdout, stderr = client.exec_command(
            "fuser -k 9090/tcp 2>/dev/null || true; sleep 1; echo server_stopped",
            timeout=30,
        )
        sys.stdout.write(stdout.read().decode())
        stdin, stdout, stderr = client.exec_command(REMOTE, timeout=120)
        sys.stdout.write(stdout.read().decode("utf-8", errors="replace"))
        err = stderr.read().decode("utf-8", errors="replace")
        if err:
            sys.stderr.write(err)
        return stdout.channel.recv_exit_status()
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
