#!/usr/bin/env python3
"""Pi Wi-Fi policy: prefer POCO, else any open (no-password) network by signal."""
from __future__ import annotations

import subprocess
import time

POCO = "POCO X6 5G"
MTRUCK = "MTruck"
# Optional known hotspots with PSK still allowed if already configured in NM
KNOWN_SECURE = {MTRUCK, POCO, "OnePlus 15"}
# Prefer staying on MTruck when already associated (home LAN).
STICKY = {MTRUCK}

WEAK_PCT = 40
SWITCH_MARGIN = 12
COOLDOWN_S = 40
POLL_S = 10


def run(cmd: list[str]) -> tuple[int, str]:
    p = subprocess.run(cmd, capture_output=True, text=True, check=False)
    return p.returncode, ((p.stdout or "") + (p.stderr or "")).strip()


def current_ssid() -> str | None:
    _, out = run(["nmcli", "-t", "-f", "ACTIVE,SSID", "dev", "wifi"])
    for line in out.splitlines():
        if line.startswith("yes:"):
            ssid = line.split(":", 1)[1]
            return ssid or None
    return None


def scan_rows() -> list[dict]:
    run(["nmcli", "dev", "wifi", "rescan"])
    time.sleep(2)
    # SECURITY: open networks show as -- or empty or "--" for WPA
    _, out = run(
        [
            "nmcli",
            "-t",
            "-f",
            "SSID,SIGNAL,SECURITY,IN-USE",
            "dev",
            "wifi",
            "list",
        ]
    )
    rows: list[dict] = []
    for line in out.splitlines():
        parts = line.split(":")
        if len(parts) < 4:
            continue
        # SSID may contain ':' rarely; security is last-but fields — nmcli -t uses \\: escapes
        # Practical parse from the right: IN-USE, SECURITY..., SIGNAL, SSID
        in_use = parts[-1]
        # SECURITY can be "WPA2", "WPA1 WPA2", "--", ""
        # Format: SSID:SIGNAL:SECURITY:IN-USE with SECURITY possibly having spaces not colons
        ssid = parts[0]
        try:
            signal = int(parts[1])
        except ValueError:
            continue
        security = ":".join(parts[2:-1]).strip()
        rows.append(
            {
                "ssid": ssid,
                "signal": signal,
                "security": security,
                "in_use": in_use == "*",
            }
        )
    return rows


def is_open(security: str) -> bool:
    s = (security or "").strip()
    return s in ("", "--", "-")


def best_open(rows: list[dict]) -> dict | None:
    opens = [r for r in rows if r["ssid"] and is_open(r["security"])]
    if not opens:
        return None
    return max(opens, key=lambda r: r["signal"])


def poco_row(rows: list[dict]) -> dict | None:
    cands = [r for r in rows if r["ssid"] == POCO]
    if not cands:
        return None
    return max(cands, key=lambda r: r["signal"])


def connect_ssid(ssid: str) -> None:
    for name in (ssid, f"netplan-wlan0-{ssid}"):
        rc, out = run(["nmcli", "connection", "up", name])
        if rc == 0:
            print(f"up connection {name}", flush=True)
            return
    # open networks: connect without asking password
    rc, out = run(
        ["nmcli", "device", "wifi", "connect", ssid, "ifname", "wlan0"]
    )
    print(f"wifi connect {ssid!r}: rc={rc} {out}", flush=True)


def mtruck_row(rows: list[dict]) -> dict | None:
    cands = [r for r in rows if r["ssid"] == MTRUCK]
    if not cands:
        return None
    return max(cands, key=lambda r: r["signal"])


def choose_target(rows: list[dict], cur: str | None) -> str | None:
    """MTruck first (home), then POCO, else strongest open AP."""
    if cur in STICKY:
        # Stay on MTruck unless it disappeared from scan.
        if any(r["ssid"] == cur for r in rows) or mtruck_row(rows):
            return cur
    mt = mtruck_row(rows)
    if mt and mt["signal"] >= WEAK_PCT:
        return MTRUCK
    poco = poco_row(rows)
    if poco and poco["signal"] >= WEAK_PCT:
        return POCO
    opn = best_open(rows)
    if opn:
        return opn["ssid"]
    if mt:
        return MTRUCK
    if poco:
        return POCO
    for name in KNOWN_SECURE:
        cands = [r for r in rows if r["ssid"] == name]
        if cands:
            return max(cands, key=lambda r: r["signal"])["ssid"]
    return None


def should_switch(cur: str | None, target: str | None, rows: list[dict]) -> bool:
    if not target:
        return False
    if cur in STICKY and target != cur:
        # Never leave MTruck for POCO/open while it is still visible.
        if any(r["ssid"] == cur for r in rows):
            return False
    if cur != target:
        # if current is strong enough and is POCO, don't leave for open
        if cur == POCO:
            prow = poco_row(rows)
            if prow and prow["signal"] >= WEAK_PCT:
                return False
        # if on open and target is POCO/MTruck with better/ok signal — switch
        if target in {POCO, MTRUCK}:
            return True
        # switching open->open only if much stronger
        cur_row = next((r for r in rows if r["ssid"] == cur), None)
        tgt_row = next((r for r in rows if r["ssid"] == target), None)
        if cur_row and tgt_row:
            return tgt_row["signal"] >= cur_row["signal"] + SWITCH_MARGIN
        return cur is None or cur not in {r["ssid"] for r in rows}
    return False


def main() -> None:
    last_switch = 0.0
    print("wifi_signal_roam: POCO-first + open APs", flush=True)
    while True:
        try:
            cur = current_ssid()
            rows = scan_rows()
            target = choose_target(rows, cur)
            now = time.time()
            print(
                f"cur={cur!r} target={target!r} "
                f"rows={[(r['ssid'], r['signal'], r['security']) for r in rows[:8]]}",
                flush=True,
            )
            if (
                target
                and should_switch(cur, target, rows)
                and now - last_switch >= COOLDOWN_S
            ):
                print(f"roam {cur!r} -> {target!r}", flush=True)
                connect_ssid(target)
                last_switch = now
            elif cur is None and target:
                print(f"offline; connect {target!r}", flush=True)
                connect_ssid(target)
                last_switch = now
        except Exception as e:
            print(f"roam error: {e}", flush=True)
        time.sleep(POLL_S)


if __name__ == "__main__":
    main()
