#!/usr/bin/env python3
"""Connect OnePlus Wi-Fi (if possible), deploy and start floor_app."""
from __future__ import annotations

import pathlib
import re
import sys
import time

import paramiko

ROOT = pathlib.Path(__file__).resolve().parents[1]
SECRETS = ROOT / "secrets" / "piracer-login.txt"
ETH = "192.168.137.150"
REMOTE = "/home/piracer/piracer_app"
SSID = "OnePlus 15"


def load_login() -> tuple[str, str]:
    user, password = "piracer", ""
    for line in SECRETS.read_text(encoding="utf-8").splitlines():
        if line.startswith("Username:"):
            user = line.split(":", 1)[1].strip()
        elif line.startswith("Password:"):
            password = line.split(":", 1)[1].strip()
    return user, password


def connect(host: str, user: str, password: str) -> paramiko.SSHClient:
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(hostname=host, username=user, password=password, timeout=20)
    return c


def run(c: paramiko.SSHClient, cmd: str, timeout: int = 120) -> tuple[int, str, str]:
    stdin, stdout, stderr = c.exec_command(cmd, timeout=timeout)
    out = stdout.read().decode("utf-8", errors="replace")
    err = stderr.read().decode("utf-8", errors="replace")
    return stdout.channel.recv_exit_status(), out, err


def main() -> int:
    user, password = load_login()
    c = connect(ETH, user, password)
    try:
        print("== preflight ==")
        _, out, err = run(
            c,
            "ip -4 -o addr; nmcli -t -f NAME,TYPE,DEVICE connection show --active; "
            "nmcli -t -f SSID,SIGNAL dev wifi list | head -25",
        )
        print(out)

        print("== prefer OnePlus ==")
        wifi = (
            f"sudo nmcli connection modify 'netplan-wlan0-{SSID}' "
            f"connection.autoconnect yes connection.autoconnect-priority 200 || true; "
            f"sudo nmcli connection modify '{SSID}' "
            f"connection.autoconnect yes connection.autoconnect-priority 200 || true; "
            f"sudo nmcli connection up 'netplan-wlan0-{SSID}' "
            f"|| sudo nmcli connection up '{SSID}' "
            f"|| sudo nmcli device wifi connect '{SSID}' ifname wlan0; "
            "sleep 4; "
            "nmcli -t -f ACTIVE,SSID,DEVICE dev wifi; "
            "ip -4 -o addr show wlan0"
        )
        _, out, err = run(c, wifi, timeout=90)
        print(out)
        if err:
            print(err, file=sys.stderr)

        m = re.search(r"inet (\d+\.\d+\.\d+\.\d+)", out)
        wlan_ip = m.group(1) if m else None
        print("WLAN_IP", wlan_ip)

        print("== ensure pillow (OLED) ==")
        pil_cmd = (
            "python3 - <<'PY'\n"
            "from PIL import Image, ImageDraw, ImageFont\n"
            "print('PIL_OK')\n"
            "PY\n"
            "|| python3 -m pip install --user --break-system-packages pillow"
        )
        _, out, err = run(c, pil_cmd, timeout=180)
        print(out)

        sftp = c.open_sftp()
        try:
            sftp.mkdir(REMOTE)
        except OSError:
            pass
        for name in ("piracer_drv8870.py", "floor_app.py"):
            sftp.put(str(ROOT / "scripts" / name), f"{REMOTE}/{name}")
        sftp.close()

        print("== restart floor_app ==")
        boot = f"""
fuser -k 8088/tcp 2>/dev/null || true
fuser -k 8080/tcp 2>/dev/null || true
fuser -k 9090/tcp 2>/dev/null || true
sleep 1
setsid python3 {REMOTE}/floor_app.py >/tmp/floor_app.log 2>&1 < /dev/null &
sleep 5
ss -lntp | grep 8088 || echo NO_PORT
tail -n 60 /tmp/floor_app.log
ip -4 -o addr show wlan0 eth0
"""
        _, out, err = run(c, boot, timeout=90)
        print(out)
        if err:
            print(err, file=sys.stderr)

        host_for_browser = wlan_ip or ETH
        (ROOT / "secrets" / "current-host.txt").write_text(
            f"host={host_for_browser}\nssid={SSID}\nport=8088\n"
            f"updated={time.strftime('%Y-%m-%d %H:%M:%S')}\n",
            encoding="utf-8",
        )

        print("OPEN", f"http://{host_for_browser}:8088/")
        return 0
    finally:
        c.close()


if __name__ == "__main__":
    raise SystemExit(main())
