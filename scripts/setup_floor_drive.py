#!/usr/bin/env python3
"""OLED + WiFi OnePlus + camera MJPEG + drive server for floor WASD."""
from __future__ import annotations

import pathlib
import sys
import time

import paramiko

ROOT = pathlib.Path(__file__).resolve().parents[1]
SECRETS = ROOT / "secrets" / "piracer-login.txt"
WIFI = ROOT / "secrets" / "wifi-networks.txt"
ETH_HOST = "192.168.137.150"
REMOTE = "/home/piracer/piracer_app"
ONEPLUS_SSID = "OnePlus 15"


def load_login() -> tuple[str, str]:
    user, password = "piracer", ""
    for line in SECRETS.read_text(encoding="utf-8").splitlines():
        if line.startswith("Username:"):
            user = line.split(":", 1)[1].strip()
        elif line.startswith("Password:"):
            password = line.split(":", 1)[1].strip()
    return user, password


def oneplus_psk() -> str | None:
    # optional password line under OnePlus block
    text = WIFI.read_text(encoding="utf-8") if WIFI.exists() else ""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.strip() == f"SSID: {ONEPLUS_SSID}":
            for j in range(i + 1, min(i + 6, len(lines))):
                if lines[j].startswith("Password:"):
                    return lines[j].split(":", 1)[1].strip()
                if lines[j].startswith("SSID:"):
                    break
    return None


def ssh(host: str, user: str, password: str, cmd: str, timeout: int = 120) -> tuple[int, str, str]:
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(hostname=host, username=user, password=password, timeout=20)
    try:
        stdin, stdout, stderr = client.exec_command(cmd, timeout=timeout)
        out = stdout.read().decode("utf-8", errors="replace")
        err = stderr.read().decode("utf-8", errors="replace")
        code = stdout.channel.recv_exit_status()
        return code, out, err
    finally:
        client.close()


def sftp_put(host: str, user: str, password: str, mapping: dict[str, str]) -> None:
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(hostname=host, username=user, password=password, timeout=20)
    try:
        sftp = client.open_sftp()
        try:
            sftp.mkdir(REMOTE)
        except OSError:
            pass
        for local, remote in mapping.items():
            sftp.put(local, remote)
        sftp.close()
    finally:
        client.close()


def main() -> int:
    user, password = load_login()
    host = ETH_HOST
    print(f"== using {host} ==")

    # 1) status / OLED probe / wifi list
    code, out, err = ssh(
        host,
        user,
        password,
        "hostname; ip -4 addr show wlan0 eth0 | sed -n '1,40p'; "
        "nmcli -t -f NAME,TYPE,DEVICE connection show --active; "
        "nmcli -t -f SSID,SIGNAL,SECURITY dev wifi list 2>/dev/null | head -40; "
        "nmcli -t -f NAME connection show | head -40",
        timeout=60,
    )
    print(out)
    if err:
        print(err, file=sys.stderr)

    psk = oneplus_psk()
    # ensure OnePlus connection exists / preferred
    if psk:
        wifi_cmd = (
            f"nmcli connection modify '{ONEPLUS_SSID}' connection.autoconnect yes "
            f"connection.autoconnect-priority 100 2>/dev/null || "
            f"nmcli device wifi connect '{ONEPLUS_SSID}' password '{psk}' ifname wlan0; "
            f"nmcli connection up '{ONEPLUS_SSID}' || "
            f"nmcli device wifi connect '{ONEPLUS_SSID}' password '{psk}' ifname wlan0; "
            "sleep 3; nmcli -t -f ACTIVE,SSID,DEVICE dev wifi; "
            "ip -4 -o addr show wlan0"
        )
    else:
        # profile should already exist from Imager
        wifi_cmd = (
            f"nmcli connection modify '{ONEPLUS_SSID}' connection.autoconnect yes "
            f"connection.autoconnect-priority 100 2>/dev/null || true; "
            f"nmcli connection up '{ONEPLUS_SSID}' || nmcli device wifi connect '{ONEPLUS_SSID}' ifname wlan0; "
            "sleep 3; nmcli -t -f ACTIVE,SSID,DEVICE dev wifi; "
            "ip -4 -o addr show wlan0"
        )

    print("== connect OnePlus WiFi ==")
    code, out, err = ssh(host, user, password, wifi_cmd, timeout=90)
    print(out)
    if err:
        print(err, file=sys.stderr)

    # parse wlan IP
    wlan_ip = None
    for line in out.splitlines():
        if "inet " in line and "wlan0" in line:
            # ip -4 -o addr: N: wlan0    inet x.x.x.x/yy
            parts = line.split()
            for i, p in enumerate(parts):
                if p == "inet" and i + 1 < len(parts):
                    wlan_ip = parts[i + 1].split("/")[0]
                    break
        if line.startswith("yes:") and ONEPLUS_SSID in line:
            pass
    print(f"WLAN_IP={wlan_ip}")

    # deploy app files
    mapping = {
        str(ROOT / "scripts" / "piracer_drv8870.py"): f"{REMOTE}/piracer_drv8870.py",
        str(ROOT / "scripts" / "drive_server.py"): f"{REMOTE}/drive_server.py",
        str(ROOT / "scripts" / "mjpeg_stream.py"): f"{REMOTE}/mjpeg_stream.py",
        str(ROOT / "scripts" / "oled_status.py"): f"{REMOTE}/oled_status.py",
        str(ROOT / "scripts" / "web_drive.py"): f"{REMOTE}/web_drive.py",
    }
    # only existing
    mapping = {k: v for k, v in mapping.items() if pathlib.Path(k).exists()}
    print("== upload ==", list(mapping))
    sftp_put(host, user, password, mapping)

    # stop old services, start oled + mjpeg + web_drive (includes motors)
    boot = f"""
set -e
mkdir -p {REMOTE}
fuser -k 8080/tcp 2>/dev/null || true
fuser -k 9090/tcp 2>/dev/null || true
fuser -k 8088/tcp 2>/dev/null || true
pkill -f '{REMOTE}/oled_status.py' 2>/dev/null || true
sleep 1
# OLED once + refresh loop
setsid python3 {REMOTE}/oled_status.py >/tmp/oled_status.log 2>&1 < /dev/null &
# camera MJPEG
setsid python3 {REMOTE}/mjpeg_stream.py >/tmp/mjpeg_stream.log 2>&1 < /dev/null &
# combined web UI with WASD + proxy note; motors via drive_server
setsid python3 {REMOTE}/drive_server.py >/tmp/drive_server.log 2>&1 < /dev/null &
setsid python3 {REMOTE}/web_drive.py >/tmp/web_drive.log 2>&1 < /dev/null &
sleep 3
echo '--- ports ---'
ss -lntp | grep -E ':8080|:8088|:9090' || true
echo '--- oled ---'
tail -n 20 /tmp/oled_status.log || true
echo '--- mjpeg ---'
tail -n 15 /tmp/mjpeg_stream.log || true
echo '--- web ---'
tail -n 20 /tmp/web_drive.log || true
echo '--- drive ---'
tail -n 10 /tmp/drive_server.log || true
ip -4 -o addr show wlan0 eth0
"""
    code, out, err = ssh(host, user, password, boot, timeout=60)
    print(out)
    if err:
        print(err, file=sys.stderr)

    if wlan_ip:
        (ROOT / "secrets" / "current-host.txt").write_text(
            f"host={wlan_ip}\nssid={ONEPLUS_SSID}\nupdated={time.strftime('%Y-%m-%d %H:%M:%S')}\n",
            encoding="utf-8",
        )
        print(f"BROWSER http://{wlan_ip}:8088/")
        print(f"CAMERA http://{wlan_ip}:8080/")
        print(f"DRIVE  {wlan_ip}:9090")
    else:
        print("WARN: no wlan IP parsed; stay on ethernet for now")
        print(f"BROWSER http://{ETH_HOST}:8088/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
