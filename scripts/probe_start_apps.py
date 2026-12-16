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

    def run(cmd: str, timeout: int = 60) -> str:
        stdin, stdout, stderr = c.exec_command(cmd, timeout=timeout)
        out = stdout.read().decode("utf-8", errors="replace")
        err = stderr.read().decode("utf-8", errors="replace")
        sys.stdout.write(out)
        if err.strip():
            sys.stderr.write(err)
        return out

    print("== ls ==")
    run(f"ls -la {REMOTE}")
    print("== import ==")
    run(
        "python3 - <<'PY'\n"
        "import sys\n"
        f"sys.path.insert(0, '{REMOTE}')\n"
        "import piracer_drv8870\n"
        "print('drv_ok')\n"
        "PY"
    )
    print("== floor dry ==")
    run(f"timeout 10 python3 {REMOTE}/floor_app.py; echo EXIT:$?", timeout=30)
    print("== roam dry ==")
    run(f"timeout 6 python3 {REMOTE}/wifi_signal_roam.py; echo EXIT:$?", timeout=20)

    # start with explicit bash script file to avoid shell quirks
    start_sh = f"""#!/bin/bash
cd {REMOTE}
pkill -f '{REMOTE}/floor_app.py' || true
pkill -f '{REMOTE}/wifi_signal_roam.py' || true
fuser -k 8088/tcp || true
sleep 1
nohup python3 {REMOTE}/wifi_signal_roam.py >/tmp/wifi_roam.log 2>&1 &
echo roam_pid=$!
nohup python3 {REMOTE}/floor_app.py >/tmp/floor_app.log 2>&1 &
echo floor_pid=$!
sleep 4
ss -lntp | grep 8088 || echo NO_FLOOR
pgrep -a python3 | head -n 20
tail -n 30 /tmp/floor_app.log || true
tail -n 20 /tmp/wifi_roam.log || true
"""
    sftp = c.open_sftp()
    with sftp.file(f"{REMOTE}/start_apps.sh", "w") as f:
        f.write(start_sh)
    sftp.close()
    print("== start ==")
    run(f"chmod +x {REMOTE}/start_apps.sh; bash {REMOTE}/start_apps.sh", timeout=40)
    c.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
