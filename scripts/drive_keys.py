#!/usr/bin/env python3
"""WASD keyboard client for PiRacer drive_server (Windows)."""
from __future__ import annotations

import socket
import sys

HOST = "192.168.137.150"
PORT = 9090

HELP = """
PiRacer keys — клікни в це вікно, далі тисни літери:
  W / S  — вперед / назад
  A / D  — кермо вліво / вправо
  C      — кермо по центру
  Space  — стоп
  Q      — вихід
"""


def send(sock: socket.socket, msg: str) -> str:
    sock.sendall((msg + "\n").encode("utf-8"))
    sock.settimeout(2.0)
    try:
        return sock.recv(256).decode("utf-8", errors="replace").strip()
    except socket.timeout:
        return "(no ack)"


def read_key_msvcrt() -> str | None:
    import msvcrt

    ch = msvcrt.getch()
    # arrow / function keys
    if ch in (b"\x00", b"\xe0"):
        msvcrt.getch()
        return None
    if ch in (b"\r", b"\n"):
        return None
    try:
        return ch.decode("utf-8").lower()
    except UnicodeDecodeError:
        return ch.decode("latin-1", errors="ignore").lower()


def main() -> int:
    # unbuffered feedback in PowerShell
    try:
        sys.stdout.reconfigure(line_buffering=True)  # type: ignore[attr-defined]
    except Exception:
        pass

    print(HELP, flush=True)
    print(f"Connecting {HOST}:{PORT} ...", flush=True)
    sock = socket.create_connection((HOST, PORT), timeout=5)
    print("Connected. Чекаю клавішу (блокуючий режим)...", flush=True)

    try:
        import msvcrt  # noqa: F401

        use_msvcrt = True
    except ImportError:
        use_msvcrt = False
        print("msvcrt немає — пиши w/a/s/d/c/space/q і Enter", flush=True)

    try:
        while True:
            if use_msvcrt:
                key = read_key_msvcrt()
                if key is None:
                    continue
                print(f"[key] {key!r}", flush=True)
            else:
                line = sys.stdin.readline()
                if not line:
                    break
                key = (line.strip().lower() or " ")[0]
                print(f"[key] {key!r}", flush=True)

            if key == "q":
                print(send(sock, "q"), flush=True)
                break
            if key == " ":
                print(send(sock, "x"), flush=True)
                continue
            if key in "wasdc":
                print(send(sock, key), flush=True)
                continue
            print("(ігнор)", flush=True)
    except KeyboardInterrupt:
        print("\nCtrl+C", flush=True)
    finally:
        try:
            send(sock, "x")
        except OSError:
            pass
        sock.close()
        print("Disconnected, stop sent.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
