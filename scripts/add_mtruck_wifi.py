"""Add MTruck Wi-Fi profile on Pi via SSH (Ethernet or any reachable IP).

Does NOT change the Windows laptop Wi-Fi.
Reads secrets/wifi-networks.txt + secrets/piracer-login.txt.
"""
from __future__ import annotations

import pathlib
import sys
import time

import paramiko

ROOT = pathlib.Path(__file__).resolve().parents[1]
SECRETS_LOGIN = ROOT / "secrets" / "piracer-login.txt"
SECRETS_WIFI = ROOT / "secrets" / "wifi-networks.txt"
DEFAULT_HOSTS = (
    "192.168.137.2",
    "192.168.137.3",
    "192.168.137.10",
    "192.168.137.100",
    "192.168.137.150",
)


def login() -> tuple[str, str]:
    user, password = "piracer", ""
    for line in SECRETS_LOGIN.read_text(encoding="utf-8").splitlines():
        if line.startswith("Username:"):
            user = line.split(":", 1)[1].strip()
        elif line.startswith("Password:"):
            password = line.split(":", 1)[1].strip()
    return user, password


def wifi_cred(ssid: str) -> str:
    cur = None
    pw = ""
    for line in SECRETS_WIFI.read_text(encoding="utf-8").splitlines():
        if line.startswith("SSID:"):
            cur = line.split(":", 1)[1].strip()
        elif line.startswith("Password:") and cur == ssid:
            pw = line.split(":", 1)[1].strip()
    if not pw:
        raise SystemExit(f"password for {ssid!r} not found in secrets/wifi-networks.txt")
    return pw


def find_host(user: str, password: str, hosts: list[str]) -> str:
    for h in hosts:
        c = paramiko.SSHClient()
        c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        try:
            c.connect(h, username=user, password=password, timeout=4, auth_timeout=4)
            c.close()
            return h
        except Exception:
            continue
    raise SystemExit("Pi SSH not reachable on: " + ", ".join(hosts))


def sudo_bash(c: paramiko.SSHClient, password: str, script: str, timeout: int = 90) -> str:
    sftp = c.open_sftp()
    with sftp.file("/tmp/piracer_wifi_setup.sh", "w") as f:
        f.write(script)
    sftp.chmod("/tmp/piracer_wifi_setup.sh", 0o755)
    sftp.close()
    chan = c.get_transport().open_session()
    chan.get_pty()
    chan.exec_command("sudo -S bash /tmp/piracer_wifi_setup.sh")
    time.sleep(0.3)
    chan.send(password + "\n")
    buf = b""
    end = time.time() + timeout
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
        time.sleep(0.15)
    code = chan.recv_exit_status()
    out = buf.decode("utf-8", errors="replace")
    if code != 0:
        raise SystemExit(f"remote failed rc={code}\n{out}")
    return out


def main() -> int:
    hosts = sys.argv[1:] or list(DEFAULT_HOSTS)
    user, password = login()
    mtruck_pw = wifi_cred("MTruck")
    poco_pw = wifi_cred("POCO X6 5G")
    host = find_host(user, password, hosts)
    print(f"connected {user}@{host}")

    # nmcli quoting: password may contain +
    script = f"""
set -e
export LANG=C
# Keep eth0 up; only add/modify Wi-Fi profiles
nmcli -t -f NAME connection show | grep -Fx 'MTruck' >/dev/null 2>&1 && nmcli connection delete 'MTruck' || true
nmcli connection add type wifi ifname wlan0 con-name 'MTruck' ssid 'MTruck' \
  wifi-sec.key-mgmt wpa-psk wifi-sec.psk '{mtruck_pw}' \
  connection.autoconnect yes connection.autoconnect-priority 120 ipv4.method auto
# Ensure POCO remains as fallback (lower priority than MTruck)
if nmcli -t -f NAME connection show | grep -Fx 'POCO X6 5G' >/dev/null 2>&1; then
  nmcli connection modify 'POCO X6 5G' connection.autoconnect yes connection.autoconnect-priority 80 || true
else
  nmcli connection add type wifi ifname wlan0 con-name 'POCO X6 5G' ssid 'POCO X6 5G' \
    wifi-sec.key-mgmt wpa-psk wifi-sec.psk '{poco_pw}' \
    connection.autoconnect yes connection.autoconnect-priority 80 ipv4.method auto || true
fi
# Prefer MTruck now if visible (do not fail if out of range)
nmcli device wifi rescan || true
sleep 2
nmcli -t -f SSID,SIGNAL device wifi list | head -n 20 || true
nmcli connection up 'MTruck' ifname wlan0 || echo 'MTruck connect deferred (may be out of range)'
echo '--- profiles ---'
nmcli -t -f NAME,UUID,AUTOCONNECT,AUTOCONNECT-PRIORITY connection show
echo '--- active ---'
nmcli -t -f DEVICE,TYPE,STATE,CONNECTION device status
hostname -I || true
iwgetid -r || true
"""
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(host, username=user, password=password, timeout=15)
    print(sudo_bash(c, password, script))
    c.close()
    print("OK: MTruck profile installed (laptop Wi-Fi unchanged)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
