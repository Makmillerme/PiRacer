#!/usr/bin/env python3
from __future__ import annotations

import pathlib
import sys

import paramiko

ROOT = pathlib.Path(__file__).resolve().parents[1]
SECRETS = ROOT / "secrets" / "piracer-login.txt"
HOST = "10.234.185.73"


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

    cmd = (
        "sudo -S -p '' nmcli connection modify 'POCO X6 5G' "
        "connection.autoconnect yes connection.autoconnect-priority 200; "
        "sudo -S -p '' nmcli connection modify 'netplan-wlan0-OnePlus 15' "
        "connection.autoconnect yes connection.autoconnect-priority 80; "
        "sudo -S -p '' nmcli connection modify 'OnePlus 15' "
        "connection.autoconnect yes connection.autoconnect-priority 80 2>/dev/null || true; "
        "nmcli -t -f NAME,AUTOCONNECT,AUTOCONNECT-PRIORITY connection show "
        "| grep -Ei 'POCO|OnePlus|TP-Link|netplan' || true"
    )
    stdin, stdout, stderr = c.exec_command(cmd, timeout=60, get_pty=True)
    stdin.write(password + "\n" + password + "\n" + password + "\n")
    stdin.flush()
    sys.stdout.write(stdout.read().decode("utf-8", errors="replace"))
    sys.stderr.write(stderr.read().decode("utf-8", errors="replace"))
    c.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
