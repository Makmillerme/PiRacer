#!/usr/bin/env python3
"""Configure Pi for OnePlus/POCO autoconnect + signal roam; revive floor_app."""
from __future__ import annotations

import pathlib
import sys
import time

import paramiko

ROOT = pathlib.Path(__file__).resolve().parents[1]
SECRETS = ROOT / "secrets" / "piracer-login.txt"
WIFI = ROOT / "secrets" / "wifi-networks.txt"
HOST = "10.234.185.73"
REMOTE = "/home/piracer/piracer_app"


def load_login() -> tuple[str, str]:
    user, password = "piracer", ""
    for line in SECRETS.read_text(encoding="utf-8").splitlines():
        if line.startswith("Username:"):
            user = line.split(":", 1)[1].strip()
        elif line.startswith("Password:"):
            password = line.split(":", 1)[1].strip()
    return user, password


def poco_psk() -> str:
    text = WIFI.read_text(encoding="utf-8")
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.strip() == "SSID: POCO X6 5G":
            for j in range(i + 1, min(i + 5, len(lines))):
                if lines[j].startswith("Password:"):
                    return lines[j].split(":", 1)[1].strip()
    raise SystemExit("POCO password missing")


def main() -> int:
    user, password = load_login()
    psk = poco_psk()
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    # try known hosts
    last_err = None
    for host in (HOST, "10.23.85.73"):
        try:
            c.connect(host, username=user, password=password, timeout=12)
            print("CONNECTED", host)
            HOST_USED = host
            break
        except Exception as e:
            last_err = e
            print("fail", host, e)
    else:
        raise SystemExit(f"SSH failed: {last_err}")

    def run(cmd: str, timeout: int = 120) -> str:
        stdin, stdout, stderr = c.exec_command(cmd, timeout=timeout)
        out = stdout.read().decode("utf-8", errors="replace")
        err = stderr.read().decode("utf-8", errors="replace")
        sys.stdout.write(out)
        if err.strip():
            sys.stderr.write(err)
        return out

    print("== status ==")
    run("hostname; ip -4 -o addr; nmcli -t -f ACTIVE,SSID,DEVICE dev wifi")

    print("== wifi profiles ==")
    # ensure POCO profile exists
    run(
        "nmcli -t -f NAME connection show | grep -Fx 'POCO X6 5G' >/dev/null || "
        f"sudo nmcli connection add type wifi ifname wlan0 con-name 'POCO X6 5G' ssid 'POCO X6 5G' "
        f"wifi-sec.key-mgmt wpa-psk wifi-sec.psk '{psk}' connection.autoconnect yes"
    )
    run(
        """
sudo nmcli connection modify 'netplan-wlan0-OnePlus 15' connection.autoconnect yes connection.autoconnect-priority 120 2>/dev/null || true
sudo nmcli connection modify 'OnePlus 15' connection.autoconnect yes connection.autoconnect-priority 120 2>/dev/null || true
sudo nmcli connection modify 'POCO X6 5G' connection.autoconnect yes connection.autoconnect-priority 110 wifi-sec.key-mgmt wpa-psk 2>/dev/null || true
sudo nmcli connection modify 'TP-Link_9352' connection.autoconnect no 2>/dev/null || true
sudo nmcli connection modify 'TP-Link_9352_5G' connection.autoconnect no 2>/dev/null || true
nmcli -t -f NAME,AUTOCONNECT,AUTOCONNECT-PRIORITY connection show | grep -Ei 'OnePlus|POCO|TP-Link|netplan' || true
"""
    )

    sftp = c.open_sftp()
    try:
        sftp.mkdir(REMOTE)
    except OSError:
        pass
    for name in ("wifi_signal_roam.py", "piracer_drv8870.py", "floor_app.py"):
        local = ROOT / "scripts" / name
        if local.exists():
            sftp.put(str(local), f"{REMOTE}/{name}")
            print("uploaded", name)
    sftp.close()

    print("== start roam + floor ==")
    run(
        f"""
pkill -f {REMOTE}/wifi_signal_roam.py 2>/dev/null || true
fuser -k 8088/tcp 2>/dev/null || true
sleep 1
setsid python3 {REMOTE}/wifi_signal_roam.py >/tmp/wifi_roam.log 2>&1 </dev/null &
setsid python3 {REMOTE}/floor_app.py >/tmp/floor_app.log 2>&1 </dev/null &
sleep 4
pgrep -af wifi_signal_roam || echo NO_ROAM
ss -lntp | grep 8088 || echo NO_FLOOR
tail -n 8 /tmp/wifi_roam.log || true
tail -n 8 /tmp/floor_app.log || true
ip -4 -o addr show wlan0
"""
    )

    out = run("hostname -I")
    ip = out.split()[0] if out.strip() else HOST_USED
    (ROOT / "secrets" / "current-host.txt").write_text(
        f"host={ip}\nssid=OnePlus/POCO roam\nport=8088\n"
        f"updated={time.strftime('%Y-%m-%d %H:%M:%S')}\n",
        encoding="utf-8",
    )
    print(f"BROWSER http://{ip}:8088/")
    c.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
