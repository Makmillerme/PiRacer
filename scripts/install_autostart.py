"""Install systemd units so floor_app + wifi roam start on power-on."""
from __future__ import annotations

import pathlib
import sys
import time

import paramiko

ROOT = pathlib.Path(__file__).resolve().parents[1]
SECRETS = ROOT / "secrets" / "piracer-login.txt"
REMOTE = "/home/piracer/piracer_app"
HOST = "10.234.185.73"


def creds() -> tuple[str, str]:
    user, password = "piracer", ""
    for line in SECRETS.read_text(encoding="utf-8").splitlines():
        if line.startswith("Username:"):
            user = line.split(":", 1)[1].strip()
        elif line.startswith("Password:"):
            password = line.split(":", 1)[1].strip()
    return user, password


def main() -> int:
    user, password = creds()
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(HOST, username=user, password=password, timeout=25)
    sftp = c.open_sftp()
    for name in ("floor_app.py", "piracer_drv8870.py", "wifi_signal_roam.py"):
        sftp.put(str(ROOT / "scripts" / name), f"{REMOTE}/{name}")
    for unit in ("piracer-wifi-roam.service", "piracer-floor.service"):
        sftp.put(str(ROOT / "scripts" / "systemd" / unit), f"/tmp/{unit}")
    helper = f"""#!/bin/bash
set -e
cp /tmp/piracer-wifi-roam.service /etc/systemd/system/
cp /tmp/piracer-floor.service /etc/systemd/system/
systemctl daemon-reload
pkill -f '{REMOTE}/floor_app.py' || true
pkill -f '{REMOTE}/wifi_signal_roam.py' || true
fuser -k 8088/tcp >/dev/null 2>&1 || true
sleep 1
systemctl enable piracer-wifi-roam.service piracer-floor.service
systemctl restart piracer-wifi-roam.service
systemctl restart piracer-floor.service
sleep 14
systemctl is-enabled piracer-floor.service
systemctl is-active piracer-floor.service || true
ss -lntp | grep 8088 || echo NO_PORT
curl -fsS http://127.0.0.1:8088/status || true
echo
journalctl -u piracer-floor -n 40 --no-pager || true
"""
    with sftp.file("/tmp/piracer_install_units.sh", "w") as f:
        f.write(helper)
    sftp.chmod("/tmp/piracer_install_units.sh", 0o755)
    sftp.close()

    chan = c.get_transport().open_session()
    chan.get_pty()
    chan.exec_command("sudo -S bash /tmp/piracer_install_units.sh")
    time.sleep(0.4)
    chan.send(password + "\n")
    buf = b""
    end = time.time() + 120
    while time.time() < end:
        if chan.recv_ready():
            chunk = chan.recv(8192)
            if not chunk:
                break
            buf += chunk
        if chan.recv_stderr_ready():
            buf += chan.recv_stderr(8192)
        if chan.exit_status_ready():
            while chan.recv_ready():
                buf += chan.recv(8192)
            break
        time.sleep(0.2)
    print(buf.decode("utf-8", errors="replace"))
    code = chan.recv_exit_status()
    c.close()
    return code


if __name__ == "__main__":
    sys.exit(main())
