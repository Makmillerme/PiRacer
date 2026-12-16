#!/usr/bin/env python3
"""Come-to-me via Wi-Fi RSSI gradient (no screen beacon, no person ID).

Homes toward the current AP signal:
- Phone hotspot → RSSI is the phone → real «come to me»
- Home router (e.g. MTruck) → RSSI is the router, not the handset

Obstacle avoidance stays in floor_app vision; this module only suggests motion.
"""
from __future__ import annotations

import re
import subprocess
import time
from dataclasses import dataclass


# Strong enough to treat as «arrived» near the AP/phone.
ARRIVE_DBM = -42.0
# Ignore tiny RSSI noise.
RSSI_EPS = 1.5
FORWARD_THROTTLE = 0.42
TURN_THROTTLE = 0.28
TURN_STEER = 0.7
# Hold a command at least this long to stop servo chatter.
CMD_HOLD_S = 0.45


@dataclass
class RssiSample:
    dbm: float | None
    ssid: str
    ok: bool
    note: str = ""


def read_wifi_rssi() -> RssiSample:
    ssid = ""
    try:
        out = subprocess.check_output(
            ["iwgetid", "-r"], text=True, timeout=1.5
        ).strip()
        ssid = out or ""
    except Exception:
        ssid = ""

    # Prefer iw link (signal + SSID)
    try:
        out = subprocess.check_output(
            ["iw", "dev", "wlan0", "link"], text=True, timeout=1.5
        )
        sm = re.search(r"ssid:\s*(.+)", out, re.I)
        if sm and sm.group(1).strip():
            ssid = sm.group(1).strip()
        m = re.search(r"signal:\s*(-?\d+)\s*dBm", out, re.I)
        if m:
            return RssiSample(float(m.group(1)), ssid, True)
    except Exception:
        pass

    # Fallback: /proc/net/wireless level
    try:
        with open("/proc/net/wireless", encoding="utf-8") as f:
            for line in f:
                if "wlan0" not in line:
                    continue
                parts = line.replace(":", " ").split()
                # face status link level noise ...
                if len(parts) >= 4:
                    level = float(parts[3])
                    # Already dBm-ish negative on many kernels
                    if level > 0:
                        level = level - 100.0
                    return RssiSample(level, ssid, True)
    except Exception:
        pass

    return RssiSample(None, ssid, False, note="no-rssi")


def is_likely_phone_hotspot(ssid: str) -> bool:
    s = (ssid or "").lower()
    if not s:
        return False
    # Common home SSIDs we know are NOT the handset.
    if s in ("mtruck", "mtruck_5g", "mtruck-5g"):
        return False
    # Heuristic: Android defaults / personal hotspot names often contain
    # phone brand or "hotspot" — still allow any non-home SSID.
    return True


@dataclass
class ComeCommand:
    throttle: float
    steer: float
    phase: str
    rssi: float | None
    note: str = ""


class RssiHomer:
    """Gradient-ascent toward stronger Wi-Fi signal with low servo chatter."""

    def __init__(self) -> None:
        self.prev_dbm: float | None = None
        self.turn_dir = 1.0
        self.phase = "idle"
        self._hold_until = 0.0
        self._held: ComeCommand | None = None
        self.samples = 0
        self.improve_streak = 0
        self.worsen_streak = 0

    def reset(self) -> None:
        self.prev_dbm = None
        self.phase = "search"
        self._hold_until = 0.0
        self._held = None
        self.samples = 0
        self.improve_streak = 0
        self.worsen_streak = 0

    def step(self, *, obstacle: bool, now: float | None = None) -> ComeCommand:
        now = time.monotonic() if now is None else now
        if self._held is not None and now < self._hold_until:
            # Keep same command (prevents servo buzz).
            cmd = self._held
            if obstacle and cmd.throttle > 0:
                return ComeCommand(
                    0.0, self.turn_dir * TURN_STEER, "avoid", cmd.rssi, cmd.note
                )
            return cmd

        sample = read_wifi_rssi()
        dbm = sample.dbm
        note = sample.ssid or sample.note
        if not sample.ok or dbm is None:
            cmd = ComeCommand(0.0, self.turn_dir * TURN_STEER, "no-signal", None, note)
            return self._latch(cmd, now)

        if dbm >= ARRIVE_DBM:
            cmd = ComeCommand(0.0, 0.0, "arrived", dbm, note)
            return self._latch(cmd, now, hold=0.8)

        if obstacle:
            self.turn_dir *= -1.0
            cmd = ComeCommand(
                0.0, self.turn_dir * TURN_STEER, "avoid", dbm, note
            )
            return self._latch(cmd, now, hold=0.7)

        self.samples += 1
        if self.prev_dbm is None:
            self.prev_dbm = dbm
            cmd = ComeCommand(FORWARD_THROTTLE, 0.0, "seek", dbm, note)
            return self._latch(cmd, now)

        delta = dbm - self.prev_dbm
        self.prev_dbm = dbm

        if delta >= RSSI_EPS:
            self.improve_streak += 1
            self.worsen_streak = 0
            cmd = ComeCommand(FORWARD_THROTTLE, 0.0, "seek", dbm, note)
            return self._latch(cmd, now)

        if delta <= -RSSI_EPS:
            self.worsen_streak += 1
            self.improve_streak = 0
            if self.worsen_streak >= 2:
                self.turn_dir *= -1.0
                self.worsen_streak = 0
            cmd = ComeCommand(
                TURN_THROTTLE, self.turn_dir * TURN_STEER, "turn", dbm, note
            )
            return self._latch(cmd, now, hold=0.65)

        # Flat: keep rolling forward gently
        cmd = ComeCommand(FORWARD_THROTTLE * 0.85, 0.0, "seek", dbm, note)
        return self._latch(cmd, now)

    def _latch(
        self, cmd: ComeCommand, now: float, hold: float = CMD_HOLD_S
    ) -> ComeCommand:
        self.phase = cmd.phase
        self._held = cmd
        self._hold_until = now + hold
        return cmd


def public_status(come: dict) -> dict:
    return {
        "active": bool(come.get("active")),
        "session_id": come.get("session_id"),
        "phase": come.get("phase") or "idle",
        "rssi": come.get("rssi"),
        "ssid": come.get("ssid"),
        "toward_phone": bool(come.get("toward_phone")),
        "note": come.get("note") or "",
    }
