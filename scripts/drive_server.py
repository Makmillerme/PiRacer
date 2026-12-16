#!/usr/bin/env python3
"""TCP drive server for PiRacer (DRV8870 motors + servo)."""
from __future__ import annotations

import socket
import sys
import threading
from pathlib import Path

# allow import when deployed next to this file
sys.path.insert(0, str(Path(__file__).resolve().parent))

from piracer_drv8870 import PiRacerDRV8870

HOST = "0.0.0.0"
PORT = 9090
MAX_THROTTLE = 0.45


def clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def main() -> None:
    car = PiRacerDRV8870()
    lock = threading.Lock()
    state = {"steer": 0.0, "throttle": 0.0}

    def apply() -> None:
        with lock:
            car.set_steering_percent(state["steer"])
            car.set_throttle_percent(state["throttle"])

    def stop() -> None:
        with lock:
            state["steer"] = 0.0
            state["throttle"] = 0.0
        apply()

    def handle(conn: socket.socket, addr) -> None:
        print(f"client {addr}", flush=True)
        buf = b""
        try:
            with conn:
                while True:
                    chunk = conn.recv(256)
                    if not chunk:
                        break
                    buf += chunk
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        cmd = line.decode("utf-8", errors="ignore").strip().lower()
                        if not cmd:
                            continue
                        if cmd in ("q", "quit", "exit"):
                            stop()
                            conn.sendall(b"bye\n")
                            return
                        if cmd in ("x", "stop", " "):
                            stop()
                            conn.sendall(b"ok stop\n")
                            continue
                        if cmd.startswith("s "):
                            try:
                                state["steer"] = clamp(float(cmd.split()[1]), -1.0, 1.0)
                                apply()
                                conn.sendall(f"ok steer {state['steer']:.2f}\n".encode())
                            except (ValueError, IndexError):
                                conn.sendall(b"err steer\n")
                            continue
                        if cmd.startswith("t "):
                            try:
                                state["throttle"] = clamp(
                                    float(cmd.split()[1]), -MAX_THROTTLE, MAX_THROTTLE
                                )
                                apply()
                                conn.sendall(
                                    f"ok throttle {state['throttle']:.2f}\n".encode()
                                )
                            except (ValueError, IndexError):
                                conn.sendall(b"err throttle\n")
                            continue
                        if cmd == "w":
                            state["throttle"] = MAX_THROTTLE
                        elif cmd == "s":
                            state["throttle"] = -MAX_THROTTLE
                        elif cmd == "a":
                            state["steer"] = 1.0
                        elif cmd == "d":
                            state["steer"] = -1.0
                        elif cmd == "c":
                            state["steer"] = 0.0
                        else:
                            conn.sendall(b"err unknown\n")
                            continue
                        apply()
                        conn.sendall(
                            f"ok s={state['steer']:.2f} t={state['throttle']:.2f}\n".encode()
                        )
        finally:
            print(f"client gone {addr} -> stop", flush=True)
            stop()

    stop()
    print(
        f"drive server DRV8870 on {HOST}:{PORT} (max throttle {MAX_THROTTLE})",
        flush=True,
    )
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((HOST, PORT))
        srv.listen(1)
        while True:
            conn, addr = srv.accept()
            threading.Thread(target=handle, args=(conn, addr), daemon=True).start()


if __name__ == "__main__":
    main()
