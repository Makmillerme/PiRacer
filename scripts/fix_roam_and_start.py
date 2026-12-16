#!/usr/bin/env python3
from __future__ import annotations

import pathlib
import sys

import paramiko

ROOT = pathlib.Path(__file__).resolve().parents[1]
SECRETS = ROOT / "secrets" / "piracer-login.txt"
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


def main() -> int:
    user, password = load_login()
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(HOST, username=user, password=password, timeout=20)

    def run(cmd: str, timeout: int = 120) -> str:
        use_sudo = "sudo " in cmd
        if use_sudo and "sudo -S" not in cmd:
            cmd = cmd.replace("sudo ", "sudo -S -p '' ")
        stdin, stdout, stderr = c.exec_command(cmd, timeout=timeout, get_pty=True)
        if use_sudo:
            stdin.write(password + "\n")
            stdin.flush()
        out = stdout.read().decode("utf-8", errors="replace")
        err = stderr.read().decode("utf-8", errors="replace")
        sys.stdout.write(out)
        if err.strip():
            sys.stderr.write(err)
        return out

    sftp = c.open_sftp()
    for name in ("wifi_signal_roam.py", "floor_app.py", "piracer_drv8870.py"):
        sftp.put(str(ROOT / "scripts" / name), f"{REMOTE}/{name}")
        print("uploaded", name)
    sftp.close()

    run(
        "sudo nmcli connection modify 'POCO X6 5G' "
        "connection.autoconnect yes connection.autoconnect-priority 200; "
        "sudo nmcli connection modify 'netplan-wlan0-OnePlus 15' "
        "connection.autoconnect yes connection.autoconnect-priority 80; "
        "sudo nmcli connection modify 'TP-Link_9352' connection.autoconnect no; "
        "sudo nmcli connection modify 'TP-Link_9352_5G' connection.autoconnect no; "
        "nmcli -t -f NAME,AUTOCONNECT,AUTOCONNECT-PRIORITY connection show "
        "| grep -Ei 'OnePlus|POCO|TP-Link|netplan' || true"
    )

    run(
        f"pkill -f {REMOTE}/wifi_signal_roam.py || true; "
        f"fuser -k 8088/tcp || true; sleep 1; "
        f"setsid python3 {REMOTE}/wifi_signal_roam.py >/tmp/wifi_roam.log 2>&1 </dev/null & "
        f"setsid python3 {REMOTE}/floor_app.py >/tmp/floor_app.log 2>&1 </dev/null & "
        "sleep 5; "
        "pgrep -af wifi_signal_roam || echo NO_ROAM; "
        "ss -lntp | grep 8088 || echo NO_FLOOR; "
        "tail -n 20 /tmp/wifi_roam.log || true; "
        "tail -n 25 /tmp/floor_app.log || true; "
        "ip -4 -o addr show wlan0"
    )
    c.close()
    print("BROWSER http://10.234.185.73:8088/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
