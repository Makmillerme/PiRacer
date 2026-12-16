#!/usr/bin/env python3
"""Non-interactive SSH helper for PiRacer. Reads secrets/piracer-login.txt."""
from __future__ import annotations

import argparse
import pathlib
import sys

import paramiko

ROOT = pathlib.Path(__file__).resolve().parents[1]
SECRETS = ROOT / "secrets" / "piracer-login.txt"
DEFAULT_HOST = "10.234.185.73"


def load_login() -> tuple[str, str, str]:
    host = DEFAULT_HOST
    user = "piracer"
    password = ""
    for line in SECRETS.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("Username:"):
            user = line.split(":", 1)[1].strip()
        elif line.startswith("Password:"):
            password = line.split(":", 1)[1].strip()
        elif line.startswith("ssh ") and "@" in line:
            # ignore examples
            pass
    if not password:
        raise SystemExit(f"Password not found in {SECRETS}")
    return host, user, password


def run(cmd: str, host: str | None = None, timeout: int = 120) -> int:
    default_host, user, password = load_login()
    host = host or default_host
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(hostname=host, username=user, password=password, timeout=20)
    try:
        stdin, stdout, stderr = client.exec_command(cmd, timeout=timeout)
        out = stdout.read().decode("utf-8", errors="replace")
        err = stderr.read().decode("utf-8", errors="replace")
        code = stdout.channel.recv_exit_status()
        if out:
            sys.stdout.write(out)
            if not out.endswith("\n"):
                sys.stdout.write("\n")
        if err:
            sys.stderr.write(err)
            if not err.endswith("\n"):
                sys.stderr.write("\n")
        return code
    finally:
        client.close()


def install_key(pubkey_path: pathlib.Path, host: str | None = None) -> int:
    default_host, user, password = load_login()
    host = host or default_host
    pub = pubkey_path.read_text(encoding="utf-8").strip()
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(hostname=host, username=user, password=password, timeout=20)
    try:
        cmd = (
            "mkdir -p ~/.ssh && chmod 700 ~/.ssh && "
            f"touch ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys && "
            f"grep -qxF '{pub}' ~/.ssh/authorized_keys || echo '{pub}' >> ~/.ssh/authorized_keys && "
            "echo KEY_OK"
        )
        stdin, stdout, stderr = client.exec_command(cmd, timeout=60)
        out = stdout.read().decode("utf-8", errors="replace")
        err = stderr.read().decode("utf-8", errors="replace")
        code = stdout.channel.recv_exit_status()
        sys.stdout.write(out)
        if err:
            sys.stderr.write(err)
        return code
    finally:
        client.close()


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--host", default=None)
    p.add_argument("--install-key", type=pathlib.Path, default=None)
    p.add_argument("cmd", nargs="?", default=None)
    args = p.parse_args()
    if args.install_key:
        return install_key(args.install_key, args.host)
    if not args.cmd:
        p.error("cmd required unless --install-key")
    return run(args.cmd, args.host)


if __name__ == "__main__":
    raise SystemExit(main())
