#!/usr/bin/env python3
"""Add Wi-Fi networks and run Stage B baseline on PiRacer over SSH."""
from __future__ import annotations

import pathlib
import sys

import paramiko

ROOT = pathlib.Path(__file__).resolve().parents[1]
SECRETS = ROOT / "secrets" / "piracer-login.txt"
WIFI = ROOT / "secrets" / "wifi-networks.txt"
HOST = "10.234.185.73"

NETWORKS = [
    ("POCO X6 5G", "13333331", 50),
    ("Tplink_9352", "47952669", 80),  # home router preferred when in range
]


def load_user_pass() -> tuple[str, str]:
    user, password = "piracer", ""
    for line in SECRETS.read_text(encoding="utf-8").splitlines():
        if line.startswith("Username:"):
            user = line.split(":", 1)[1].strip()
        elif line.startswith("Password:"):
            password = line.split(":", 1)[1].strip()
    if not password:
        raise SystemExit("missing password")
    return user, password


def connect() -> tuple[paramiko.SSHClient, str]:
    user, password = load_user_pass()
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(hostname=HOST, username=user, password=password, timeout=25)
    return client, password


def run(client: paramiko.SSHClient, cmd: str, password: str | None = None, timeout: int = 600) -> tuple[int, str, str]:
    if password is not None and cmd.strip().startswith("sudo "):
        # feed sudo password once
        full = f"sudo -S -p '' {cmd[5:]}"
        stdin, stdout, stderr = client.exec_command(full, timeout=timeout, get_pty=True)
        stdin.write(password + "\n")
        stdin.flush()
    else:
        stdin, stdout, stderr = client.exec_command(cmd, timeout=timeout, get_pty=True)
    out = stdout.read().decode("utf-8", errors="replace")
    err = stderr.read().decode("utf-8", errors="replace")
    code = stdout.channel.recv_exit_status()
    return code, out, err


def ensure_wifi(client: paramiko.SSHClient, password: str) -> None:
    print("== Wi-Fi profiles ==")
    for ssid, psk, prio in NETWORKS:
        # delete existing same-name connection if present (ignore errors)
        run(client, f"sudo nmcli -t -f NAME connection show | grep -Fx '{ssid}' && sudo nmcli connection delete '{ssid}' || true", password)
        add = (
            f"sudo nmcli connection add type wifi ifname wlan0 con-name '{ssid}' ssid '{ssid}' "
            f"wifi-sec.key-mgmt wpa-psk wifi-sec.psk '{psk}' "
            f"connection.autoconnect yes connection.autoconnect-priority {prio}"
        )
        code, out, err = run(client, add, password)
        print(f"[{ssid}] code={code}")
        if out.strip():
            print(out.strip())
        if err.strip():
            print(err.strip())
        # bump OnePlus priority lower so home/tplink preferred when available
    run(
        client,
        "sudo nmcli connection modify 'netplan-wlan0-OnePlus 15' connection.autoconnect-priority 40 || true",
        password,
    )
    code, out, err = run(client, "nmcli -t -f NAME,AUTOCONNECT,AUTOCONNECT-PRIORITY,TYPE connection show", password)
    print(out)


def stage_b(client: paramiko.SSHClient, password: str) -> None:
    print("== Stage B baseline ==")
    steps = [
        ("enable i2c", "sudo raspi-config nonint do_i2c 0"),
        ("apt update", "sudo apt-get update"),
        (
            "apt packages",
            "sudo DEBIAN_FRONTEND=noninteractive apt-get install -y "
            "git python3-pip python3-venv i2c-tools python3-libcamera python3-picamera2 "
            "python3-numpy python3-opencv libatlas3-base libopenjp2-7 libtiff6 "
            "libcamera-apps",
        ),
        ("i2c detect", "sudo i2cdetect -y 1 || sudo i2cdetect -y 0 || true"),
        ("camera list", "rpicam-hello --list-cameras || true"),
        ("groups", "groups"),
    ]
    for name, cmd in steps:
        print(f"-- {name} --")
        code, out, err = run(client, cmd, password, timeout=1800)
        print(f"exit={code}")
        text = (out or "") + (err or "")
        # trim huge apt noise a bit
        lines = text.splitlines()
        if len(lines) > 80:
            text = "\n".join(lines[:20] + ["...", f"({len(lines)} lines)"] + lines[-40:])
        print(text)


def main() -> int:
    client, password = connect()
    try:
        ensure_wifi(client, password)
        stage_b(client, password)
    finally:
        client.close()
    print("DONE")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
