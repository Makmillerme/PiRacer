"""HSV color-marker follower with Ackermann LOST search (3-point arcs).

Full-frame (no ROI). Steer from blob X offset; throttle from blob area.
When lost: timed forward/reverse arcs toward last-seen side (Ackermann — not tank spin).
"""
from __future__ import annotations

import random
import time
from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np

STEER_MAX = 0.90
# Intent −1..+1; floor_app scales AI modes to fixed 80% motor power
THR_APPROACH = 1.0
THR_HOLD = 0.0
THR_BACK = -0.70
SEARCH_STEER = 0.90
SEARCH_THR = 1.0
# Pause between FWD↔REV so reverse-interlock can finish (else motors only "beep")
SEARCH_PAUSE_S = 0.80

# OpenCV HSV presets (H 0..180). Dual range used when hue wraps (red).
# Slightly lower S/V floors so distant (desaturated) markers still match.
COLOR_PRESETS: dict[str, tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]]] = {
    "red": ((0, 70, 50), (12, 255, 255), (168, 70, 50), (180, 255, 255)),
    "blue": ((98, 60, 40), (132, 255, 255), (98, 60, 40), (132, 255, 255)),
    "green": ((38, 45, 35), (88, 255, 255), (38, 45, 35), (88, 255, 255)),
    "yellow": ((16, 60, 60), (40, 255, 255), (16, 60, 60), (40, 255, 255)),
    "white": ((0, 0, 160), (180, 60, 255), (0, 0, 160), (180, 60, 255)),
}
PRESET_NAMES = tuple(COLOR_PRESETS.keys())

DEFAULT_HSV_LO1 = COLOR_PRESETS["red"][0]
DEFAULT_HSV_HI1 = COLOR_PRESETS["red"][1]
DEFAULT_HSV_LO2 = COLOR_PRESETS["red"][2]
DEFAULT_HSV_HI2 = COLOR_PRESETS["red"][3]

# Far detection: ~0.0001 ≈ 30px @640×480; morph must stay small or it eats distant blobs.
MIN_AREA_FRAC = 0.0001  # of full frame (was 0.0008 — much shorter range)
TARGET_AREA_FRAC = 0.045  # "close enough" stop/hold
TOO_CLOSE_FRAC = 0.09
LOST_FRAMES = 10
SEARCH_FWD_S = 1.15  # ~90° arc at 80% + max steer (carpet; tune via turn test)
SEARCH_REV_S = 1.15
SEARCH_MAX_CYCLES = 12
UP_CY_FRAC = 0.28  # cy/h below this → "disappeared upward" → random side


@dataclass
class ColorCfg:
    hsv_lo1: tuple[int, int, int] = DEFAULT_HSV_LO1
    hsv_hi1: tuple[int, int, int] = DEFAULT_HSV_HI1
    hsv_lo2: tuple[int, int, int] = DEFAULT_HSV_LO2
    hsv_hi2: tuple[int, int, int] = DEFAULT_HSV_HI2
    min_area: float = MIN_AREA_FRAC
    target_area: float = TARGET_AREA_FRAC
    too_close: float = TOO_CLOSE_FRAC
    thr_approach: float = THR_APPROACH
    thr_back: float = THR_BACK
    search_fwd_s: float = SEARCH_FWD_S
    search_rev_s: float = SEARCH_REV_S
    search_max_cycles: int = SEARCH_MAX_CYCLES
    preset: str = "red"


def default_color_cfg() -> dict[str, Any]:
    c = ColorCfg()
    return {
        "preset": c.preset,
        "hsv_lo1": list(c.hsv_lo1),
        "hsv_hi1": list(c.hsv_hi1),
        "hsv_lo2": list(c.hsv_lo2),
        "hsv_hi2": list(c.hsv_hi2),
        "min_area": c.min_area,
        "target_area": c.target_area,
        "too_close": c.too_close,
        "thr_approach": c.thr_approach,
        "thr_back": c.thr_back,
        "search_fwd_s": c.search_fwd_s,
        "search_rev_s": c.search_rev_s,
        "search_max_cycles": c.search_max_cycles,
    }


def clamp_color_cfg(raw: dict | None) -> dict[str, Any]:
    base = default_color_cfg()
    if not isinstance(raw, dict):
        return base
    out = dict(base)
    out["preset"] = str(raw.get("preset", base["preset"]))[:16]

    def _hsv3(key: str, fallback: list) -> list[int]:
        v = raw.get(key, fallback)
        if not isinstance(v, (list, tuple)) or len(v) < 3:
            v = fallback
        h = max(0, min(180, int(v[0])))
        s = max(0, min(255, int(v[1])))
        vv = max(0, min(255, int(v[2])))
        return [h, s, vv]

    out["hsv_lo1"] = _hsv3("hsv_lo1", base["hsv_lo1"])
    out["hsv_hi1"] = _hsv3("hsv_hi1", base["hsv_hi1"])
    out["hsv_lo2"] = _hsv3("hsv_lo2", base["hsv_lo2"])
    out["hsv_hi2"] = _hsv3("hsv_hi2", base["hsv_hi2"])
    out["min_area"] = max(0.00003, min(0.05, float(raw.get("min_area", base["min_area"]))))
    out["target_area"] = max(0.005, min(0.25, float(raw.get("target_area", base["target_area"]))))
    out["too_close"] = max(
        out["target_area"] + 0.01,
        min(0.4, float(raw.get("too_close", base["too_close"]))),
    )
    out["thr_approach"] = max(0.3, min(1.0, float(raw.get("thr_approach", base["thr_approach"]))))
    out["thr_back"] = max(-0.8, min(-0.1, float(raw.get("thr_back", base["thr_back"]))))
    out["search_fwd_s"] = max(0.8, min(3.0, float(raw.get("search_fwd_s", base["search_fwd_s"]))))
    out["search_rev_s"] = max(0.8, min(3.0, float(raw.get("search_rev_s", base["search_rev_s"]))))
    out["search_max_cycles"] = max(
        1, min(30, int(raw.get("search_max_cycles", base["search_max_cycles"])))
    )
    preset = out["preset"].lower()
    if preset in COLOR_PRESETS:
        out["preset"] = preset
        lo1, hi1, lo2, hi2 = COLOR_PRESETS[preset]
        out["hsv_lo1"] = list(lo1)
        out["hsv_hi1"] = list(hi1)
        out["hsv_lo2"] = list(lo2)
        out["hsv_hi2"] = list(hi2)
    else:
        out["preset"] = "custom"
    return out


def cfg_from_dict(d: dict) -> ColorCfg:
    c = clamp_color_cfg(d)
    return ColorCfg(
        hsv_lo1=tuple(c["hsv_lo1"]),  # type: ignore[arg-type]
        hsv_hi1=tuple(c["hsv_hi1"]),  # type: ignore[arg-type]
        hsv_lo2=tuple(c["hsv_lo2"]),  # type: ignore[arg-type]
        hsv_hi2=tuple(c["hsv_hi2"]),  # type: ignore[arg-type]
        min_area=float(c["min_area"]),
        target_area=float(c["target_area"]),
        too_close=float(c["too_close"]),
        thr_approach=float(c["thr_approach"]),
        thr_back=float(c["thr_back"]),
        search_fwd_s=float(c["search_fwd_s"]),
        search_rev_s=float(c["search_rev_s"]),
        search_max_cycles=int(c["search_max_cycles"]),
        preset=str(c["preset"]),
    )


@dataclass
class ColorResult:
    ok: bool
    seen: bool
    steer: float
    throttle: float
    err: float
    area: float
    cx: float | None
    cy: float | None
    box: tuple[int, int, int, int] | None = None
    phase: str = "idle"  # follow | lost | search_fwd | search_rev | idle
    search_side: str | None = None  # left | right


def _norm_x(cx: float, w: int) -> float:
    return (cx / max(w - 1, 1)) * 2.0 - 1.0


def _mask_hsv(bgr: np.ndarray, cfg: ColorCfg) -> np.ndarray:
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    m1 = cv2.inRange(hsv, np.asarray(cfg.hsv_lo1), np.asarray(cfg.hsv_hi1))
    m2 = cv2.inRange(hsv, np.asarray(cfg.hsv_lo2), np.asarray(cfg.hsv_hi2))
    mask = cv2.bitwise_or(m1, m2)
    # 3×3 only — 5×5 OPEN wiped far/small markers and killed long-range detect
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, k, iterations=1)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, k, iterations=1)
    return mask


def detect_blob(bgr: np.ndarray, cfg: ColorCfg) -> ColorResult:
    h, w = bgr.shape[:2]
    frame_area = float(max(1, h * w))
    mask = _mask_hsv(bgr, cfg)
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    best = None
    best_a = 0.0
    for c in cnts:
        a = float(cv2.contourArea(c))
        if a > best_a:
            best_a = a
            best = c
    min_px = cfg.min_area * frame_area
    if best is None or best_a < min_px:
        return ColorResult(
            ok=False,
            seen=False,
            steer=0.0,
            throttle=0.0,
            err=0.0,
            area=0.0,
            cx=None,
            cy=None,
            phase="lost",
        )
    x, y, bw, bh = cv2.boundingRect(best)
    m = cv2.moments(best)
    if m["m00"] > 1e-3:
        cx = float(m["m10"] / m["m00"])
        cy = float(m["m01"] / m["m00"])
    else:
        cx = x + bw * 0.5
        cy = y + bh * 0.5
    area_frac = best_a / frame_area
    err = _norm_x(cx, w)
    steer = max(-STEER_MAX, min(STEER_MAX, -err * 1.15))
    # Full throttle while chasing: hold-at-target used to zero motors (steer-only bug).
    # too_close → reverse; otherwise always drive forward at full intent.
    if area_frac >= cfg.too_close:
        thr = -1.0
    else:
        thr = 1.0
    return ColorResult(
        ok=True,
        seen=True,
        steer=steer,
        throttle=float(thr),
        err=float(err),
        area=float(area_frac),
        cx=cx,
        cy=cy,
        box=(x, y, bw, bh),
        phase="follow",
    )


@dataclass
class ColorTracker:
    cfg: ColorCfg = field(default_factory=ColorCfg)
    _lost_n: int = 0
    _last_nx: float | None = None
    _last_cy_frac: float | None = None
    _phase: str = "idle"
    _search_side: str | None = None  # left | right
    _phase_t0: float = 0.0
    _cycles: int = 0

    def reset(self) -> None:
        self._lost_n = 0
        self._last_nx = None
        self._last_cy_frac = None
        self._phase = "idle"
        self._search_side = None
        self._phase_t0 = 0.0
        self._cycles = 0

    def set_cfg(self, cfg: ColorCfg) -> None:
        self.cfg = cfg

    def _pick_search_side(self) -> str:
        up = self._last_cy_frac is not None and self._last_cy_frac < UP_CY_FRAC
        if up or self._last_nx is None or abs(self._last_nx) < 0.08:
            return random.choice(("left", "right"))
        return "left" if self._last_nx < 0 else "right"

    def _result(
        self,
        *,
        steer: float,
        throttle: float,
        phase: str,
        side: str | None,
    ) -> ColorResult:
        return ColorResult(
            ok=False,
            seen=False,
            steer=steer,
            throttle=throttle,
            err=0.0,
            area=0.0,
            cx=None,
            cy=None,
            phase=phase,
            search_side=side,
        )

    def _search_cmds(self, now: float) -> ColorResult:
        """Ackermann search: FWD arc → pause → REV arc → pause (no instant FWD↔REV)."""
        side = self._search_side or "right"
        steer_sign = 1.0 if side == "left" else -1.0
        steer = SEARCH_STEER * steer_sign
        fwd_s = self.cfg.search_fwd_s
        rev_s = self.cfg.search_rev_s
        pause_s = SEARCH_PAUSE_S
        elapsed = now - self._phase_t0
        phase = self._phase

        if phase == "search_fwd":
            if elapsed >= fwd_s:
                self._phase = "search_pause_rev"
                self._phase_t0 = now
                return self._result(steer=steer, throttle=0.0, phase="search_pause_rev", side=side)
            return self._result(steer=steer, throttle=SEARCH_THR, phase="search_fwd", side=side)

        if phase == "search_pause_rev":
            if elapsed >= pause_s:
                self._phase = "search_rev"
                self._phase_t0 = now
                return self._result(steer=steer, throttle=-SEARCH_THR, phase="search_rev", side=side)
            return self._result(steer=steer, throttle=0.0, phase="search_pause_rev", side=side)

        if phase == "search_rev":
            if elapsed >= rev_s:
                self._phase = "search_pause_fwd"
                self._phase_t0 = now
                return self._result(steer=steer, throttle=0.0, phase="search_pause_fwd", side=side)
            return self._result(steer=steer, throttle=-SEARCH_THR, phase="search_rev", side=side)

        # search_pause_fwd (default after rev)
        if elapsed >= pause_s:
            self._cycles += 1
            if self._cycles >= self.cfg.search_max_cycles:
                self._search_side = "right" if side == "left" else "left"
                self._cycles = 0
                side = self._search_side
                steer = SEARCH_STEER * (1.0 if side == "left" else -1.0)
            self._phase = "search_fwd"
            self._phase_t0 = now
            return self._result(steer=steer, throttle=SEARCH_THR, phase="search_fwd", side=side)
        return self._result(steer=steer, throttle=0.0, phase="search_pause_fwd", side=side)

    def update(self, bgr: np.ndarray) -> ColorResult:
        now = time.monotonic()
        h = bgr.shape[0]
        det = detect_blob(bgr, self.cfg)
        if det.ok and det.cx is not None:
            self._lost_n = 0
            self._last_nx = _norm_x(det.cx, bgr.shape[1])
            self._last_cy_frac = float(det.cy) / max(h - 1, 1) if det.cy is not None else None
            self._phase = "follow"
            self._search_side = None
            self._cycles = 0
            det.phase = "follow"
            return det

        self._lost_n += 1
        if self._phase in ("search_fwd", "search_rev"):
            return self._search_cmds(now)

        if self._lost_n < LOST_FRAMES:
            return ColorResult(
                ok=False,
                seen=False,
                steer=0.0,
                throttle=0.0,
                err=0.0,
                area=0.0,
                cx=None,
                cy=None,
                phase="lost",
            )

        # Start search (forward arc first — never jump straight into reverse)
        self._search_side = self._pick_search_side()
        self._phase = "search_fwd"
        self._phase_t0 = now
        self._cycles = 0
        return self._search_cmds(now)


def draw_target(bgr: np.ndarray, res: ColorResult) -> np.ndarray:
    out = bgr.copy()
    h, w = out.shape[:2]
    cv2.line(out, (w // 2, 0), (w // 2, h), (80, 80, 80), 1, cv2.LINE_AA)
    label = res.phase.upper()
    color = (0, 220, 80) if res.ok else ((0, 180, 255) if res.phase.startswith("search") else (0, 80, 255))
    if res.box is not None:
        x, y, bw, bh = res.box
        cv2.rectangle(out, (x, y), (x + bw, y + bh), color, 2)
        if res.cx is not None and res.cy is not None:
            cv2.circle(out, (int(res.cx), int(res.cy)), 6, color, -1)
    txt = f"{label} a={res.area:.3f}"
    if res.search_side:
        txt += f" {res.search_side}"
    cv2.putText(
        out,
        txt,
        (8, 22),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.55,
        color,
        2,
        cv2.LINE_AA,
    )
    return out
