#!/usr/bin/env python3
"""Wi-Fi connect chirp — motors as speaker (no wheel roll).

Prefer asking running floor_app via HTTP so we never open a second PCA/I2C
bus (that caused servo glitches + stream lag). Fallback: motors_only driver.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from pathlib import Path

APP = Path(__file__).resolve().parent
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))

PATTERN_MTRUCK = "1-1-1,2"
HOLD_LOCK = "/tmp/piracer-actuator-hold.lock"
CFG_PATH = APP / "sound_chirp.json"
FLOOR_SOUND_URL = "http://127.0.0.1:8088/sound/test"

DUTY_MAX = 0.20
DUTY_MIN = 0.05
HZ_MIN = 80.0
HZ_MAX = 320.0

# Best known settings: audible, wheels stay still.
DEFAULTS = {
    "duty": 0.17,
    "dither_hz": 250.0,
    "tuk_s": 0.14,
    "mode": "dither",
}


def load_cfg() -> dict:
    cfg = dict(DEFAULTS)
    try:
        raw = json.loads(CFG_PATH.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            cfg.update(raw)
    except Exception:
        pass
    cfg["duty"] = max(DUTY_MIN, min(DUTY_MAX, float(cfg.get("duty", DEFAULTS["duty"]))))
    cfg["dither_hz"] = max(
        HZ_MIN, min(HZ_MAX, float(cfg.get("dither_hz", DEFAULTS["dither_hz"])))
    )
    cfg["tuk_s"] = max(0.06, min(0.25, float(cfg.get("tuk_s", DEFAULTS["tuk_s"]))))
    cfg["mode"] = "dither"
    return cfg


def save_cfg(cfg: dict) -> dict:
    cleaned = {
        "duty": max(DUTY_MIN, min(DUTY_MAX, float(cfg.get("duty", DEFAULTS["duty"])))),
        "dither_hz": max(
            HZ_MIN, min(HZ_MAX, float(cfg.get("dither_hz", DEFAULTS["dither_hz"])))
        ),
        "tuk_s": max(0.06, min(0.25, float(cfg.get("tuk_s", DEFAULTS["tuk_s"])))),
        "mode": "dither",
    }
    CFG_PATH.write_text(json.dumps(cleaned, indent=2) + "\n", encoding="utf-8")
    return cleaned


def current_ssid() -> str:
    try:
        p = subprocess.run(
            ["nmcli", "-t", "-f", "ACTIVE,SSID", "dev", "wifi"],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        for line in (p.stdout or "").splitlines():
            if line.startswith("yes:"):
                return line.split(":", 1)[1]
    except Exception:
        pass
    return ""


@contextmanager
def actuator_hold() -> None:
    try:
        with open(HOLD_LOCK, "w", encoding="utf-8") as f:
            f.write(f"chirp {os.getpid()}\n")
        time.sleep(0.05)
        yield
    finally:
        try:
            os.remove(HOLD_LOCK)
        except FileNotFoundError:
            pass


def _speaker_tuk(car, *, duty: float, duration_s: float, dither_hz: float) -> None:
    half = 0.5 / max(dither_hz, 1.0)
    t_end = time.monotonic() + duration_s
    sign = 1.0
    while time.monotonic() < t_end:
        # raw=True bypasses FWD↔REV hard-brake interlock (otherwise only twitches)
        car.set_throttle_percent(sign * duty, raw=True)
        time.sleep(half)
        sign = -sign
    car.coast()


def chirp_pattern(
    pattern: str = PATTERN_MTRUCK,
    duty: float | None = None,
    dither_hz: float | None = None,
    tuk_s: float | None = None,
    car=None,
    single_gap: float = 0.15,
    group_gap: float = 0.38,
    double_gap: float = 0.05,
) -> dict:
    """Play pattern. If car is provided (floor_app), reuse it — no second I2C."""
    from piracer_drv8870 import PiRacerDRV8870

    cfg = load_cfg()
    duty = max(DUTY_MIN, min(DUTY_MAX, float(duty if duty is not None else cfg["duty"])))
    dither_hz = max(
        HZ_MIN,
        min(HZ_MAX, float(dither_hz if dither_hz is not None else cfg["dither_hz"])),
    )
    tuk_s = float(tuk_s if tuk_s is not None else cfg["tuk_s"])

    groups: list[tuple[int, str]] = []
    for raw in pattern.replace(" ", "").split(","):
        if not raw:
            continue
        if "-" in raw:
            n = len([p for p in raw.split("-") if p])
            groups.append((n, "single"))
        else:
            groups.append((int(raw), "burst"))

    def _play(active_car) -> None:
        active_car.coast()
        for gi, (count, kind) in enumerate(groups):
            gap = single_gap if kind == "single" else double_gap
            for ti in range(count):
                _speaker_tuk(
                    active_car, duty=duty, duration_s=tuk_s, dither_hz=dither_hz
                )
                if ti < count - 1:
                    time.sleep(gap)
            if gi < len(groups) - 1:
                time.sleep(group_gap)
        active_car.coast()

    if car is not None:
        # Shared floor_app car — caller owns hold lock + car_lock.
        _play(car)
    else:
        with actuator_hold():
            # Fallback: motors PCA only, never open steering chip.
            local = PiRacerDRV8870(init_steering=False, motors_only=True)
            try:
                _play(local)
            finally:
                local.coast()
    return {"duty": duty, "dither_hz": dither_hz, "tuk_s": tuk_s, "mode": "dither"}


def chirp_via_floor() -> dict | None:
    try:
        req = urllib.request.Request(
            FLOOR_SOUND_URL,
            data=b"{}",
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        data = json.loads(raw)
        if isinstance(data, dict) and data.get("ok"):
            return data
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
        return None
    return None


def main() -> int:
    ssid = current_ssid()
    cfg = load_cfg()
    # Persist best defaults if file missing/corrupt
    save_cfg(cfg)
    print(
        f"wifi_connect_chirp: ssid={ssid!r} pattern={PATTERN_MTRUCK!r} "
        f"mode=dither duty={cfg['duty']} dither_hz={cfg['dither_hz']}",
        flush=True,
    )
    try:
        via = chirp_via_floor()
        if via:
            print(f"wifi_connect_chirp: OK via floor {via}", flush=True)
            return 0
        chirp_pattern()
        print("wifi_connect_chirp: OK (motors_only fallback)", flush=True)
        return 0
    except Exception as exc:
        print(f"wifi_connect_chirp: FAIL {exc}", flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
