"""DonkeyCar-style line follower: HSV scan-band + histogram + P controller.

Horizontal slice at scan_y; finds column with most in-range pixels; steers to center.
Default HSV targets a dark stripe (low V). No neural net / dataset.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np

STEER_MAX = 0.90
THR_MIN = 0.55
THR_MAX = 0.95
THR_STEP = 0.04

# Scan band as fraction of frame height (Donkey SCAN_Y / SCAN_HEIGHT)
DEFAULT_SCAN_Y = 0.62
DEFAULT_SCAN_H = 0.12

# Dark line on light floor (OpenCV HSV)
DEFAULT_HSV_LO = (0, 0, 0)
DEFAULT_HSV_HI = (180, 80, 90)

CONFIDENCE_MIN = 800  # sum of mask column (depends on height*255)
TARGET_THRESH_PX = 18  # slow down if |err_px| larger


@dataclass
class LineCfg:
    hsv_lo: tuple[int, int, int] = DEFAULT_HSV_LO
    hsv_hi: tuple[int, int, int] = DEFAULT_HSV_HI
    scan_y: float = DEFAULT_SCAN_Y
    scan_h: float = DEFAULT_SCAN_H
    conf_min: float = CONFIDENCE_MIN
    kp: float = 1.35
    thr_min: float = THR_MIN
    thr_max: float = THR_MAX
    thr_step: float = THR_STEP


def default_line_cfg() -> dict[str, Any]:
    c = LineCfg()
    return {
        "hsv_lo": list(c.hsv_lo),
        "hsv_hi": list(c.hsv_hi),
        "scan_y": c.scan_y,
        "scan_h": c.scan_h,
        "conf_min": c.conf_min,
        "kp": c.kp,
        "thr_min": c.thr_min,
        "thr_max": c.thr_max,
        "thr_step": c.thr_step,
    }


def clamp_line_cfg(raw: dict | None) -> dict[str, Any]:
    base = default_line_cfg()
    if not isinstance(raw, dict):
        return base
    out = dict(base)

    def _hsv3(key: str, fallback: list) -> list[int]:
        v = raw.get(key, fallback)
        if not isinstance(v, (list, tuple)) or len(v) < 3:
            v = fallback
        return [
            max(0, min(180 if i == 0 else 255, int(v[i])))
            for i in range(3)
        ]

    out["hsv_lo"] = _hsv3("hsv_lo", base["hsv_lo"])
    out["hsv_hi"] = _hsv3("hsv_hi", base["hsv_hi"])
    out["scan_y"] = max(0.05, min(0.92, float(raw.get("scan_y", base["scan_y"]))))
    out["scan_h"] = max(0.04, min(0.40, float(raw.get("scan_h", base["scan_h"]))))
    if out["scan_y"] + out["scan_h"] > 0.98:
        out["scan_h"] = 0.98 - out["scan_y"]
    out["conf_min"] = max(50.0, min(50000.0, float(raw.get("conf_min", base["conf_min"]))))
    out["kp"] = max(0.2, min(4.0, float(raw.get("kp", base["kp"]))))
    out["thr_min"] = max(0.2, min(0.9, float(raw.get("thr_min", base["thr_min"]))))
    out["thr_max"] = max(out["thr_min"] + 0.05, min(1.0, float(raw.get("thr_max", base["thr_max"]))))
    out["thr_step"] = max(0.01, min(0.15, float(raw.get("thr_step", base["thr_step"]))))
    return out


def cfg_from_dict(d: dict) -> LineCfg:
    c = clamp_line_cfg(d)
    return LineCfg(
        hsv_lo=tuple(c["hsv_lo"]),  # type: ignore[arg-type]
        hsv_hi=tuple(c["hsv_hi"]),  # type: ignore[arg-type]
        scan_y=float(c["scan_y"]),
        scan_h=float(c["scan_h"]),
        conf_min=float(c["conf_min"]),
        kp=float(c["kp"]),
        thr_min=float(c["thr_min"]),
        thr_max=float(c["thr_max"]),
        thr_step=float(c["thr_step"]),
    )


@dataclass
class LineResult:
    ok: bool
    steer: float
    throttle: float
    err: float
    curve: float
    cx: float | None
    cy: float | None
    black_frac: float
    box: tuple[int, int, int, int] | None = None
    corners: np.ndarray | None = None
    angle_deg: float = 0.0
    seen: bool = False
    dist: float = 0.0
    locked: bool = False
    confidence: float = 0.0


def _scan_slice(h: int, cfg: LineCfg) -> tuple[int, int]:
    y0 = int(h * cfg.scan_y)
    y1 = min(h, y0 + max(2, int(h * cfg.scan_h)))
    return y0, y1


def get_i_color(bgr: np.ndarray, cfg: LineCfg) -> tuple[int, float, np.ndarray, int, int]:
    """Donkey get_i_color: max column of HSV mask in scan band. Returns i, conf, mask, y0, y1."""
    h, w = bgr.shape[:2]
    y0, y1 = _scan_slice(h, cfg)
    band = bgr[y0:y1, :, :]
    hsv = cv2.cvtColor(band, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, np.asarray(cfg.hsv_lo), np.asarray(cfg.hsv_hi))
    hist = np.sum(mask, axis=0)
    if hist.size == 0:
        return w // 2, 0.0, mask, y0, y1
    i_max = int(np.argmax(hist))
    conf = float(hist[i_max])
    return i_max, conf, mask, y0, y1


@dataclass
class LineTracker:
    cfg: LineCfg = field(default_factory=LineCfg)
    _throttle: float = 0.7
    _target_px: float | None = None

    def reset(self) -> None:
        self._throttle = 0.7
        self._target_px = None

    def set_cfg(self, cfg: LineCfg) -> None:
        self.cfg = cfg

    def update(self, bgr: np.ndarray) -> LineResult:
        h, w = bgr.shape[:2]
        i_col, conf, _mask, y0, y1 = get_i_color(bgr, self.cfg)
        mid = (w - 1) * 0.5
        if self._target_px is None:
            self._target_px = mid
        if conf < self.cfg.conf_min:
            # bleed throttle down, center steer
            self._throttle = max(self.cfg.thr_min, self._throttle - self.cfg.thr_step)
            return LineResult(
                ok=False,
                steer=0.0,
                throttle=0.0,
                err=0.0,
                curve=0.0,
                cx=None,
                cy=None,
                black_frac=0.0,
                seen=False,
                confidence=conf,
            )
        err_px = float(i_col) - float(self._target_px)
        err_n = err_px / max(mid, 1.0)
        # Donkey convention: positive yellow-right → steer; our servo: +steer = left
        steer = max(-STEER_MAX, min(STEER_MAX, -err_n * self.cfg.kp))
        if abs(err_px) > TARGET_THRESH_PX:
            self._throttle = max(self.cfg.thr_min, self._throttle - self.cfg.thr_step)
        else:
            self._throttle = min(self.cfg.thr_max, self._throttle + self.cfg.thr_step)
        cy = (y0 + y1) * 0.5
        box = (max(0, i_col - 4), y0, 8, max(1, y1 - y0))
        return LineResult(
            ok=True,
            steer=float(steer),
            throttle=float(self._throttle),
            err=float(err_n),
            curve=abs(err_n),
            cx=float(i_col),
            cy=float(cy),
            black_frac=conf / max(1.0, (y1 - y0) * 255.0 * w),
            box=box,
            seen=True,
            locked=True,
            confidence=conf,
        )


def draw_roi(bgr: np.ndarray, cfg: LineCfg | None = None) -> np.ndarray:
    out = bgr.copy()
    h, w = out.shape[:2]
    c = cfg or LineCfg()
    y0, y1 = _scan_slice(h, c)
    cv2.rectangle(out, (0, y0), (w - 1, y1), (0, 200, 255), 1)
    cv2.line(out, (w // 2, y0), (w // 2, y1), (255, 180, 0), 1)
    return out


def draw_target(bgr: np.ndarray, res: LineResult, cfg: LineCfg | None = None) -> np.ndarray:
    out = draw_roi(bgr, cfg)
    h, w = out.shape[:2]
    color = (0, 220, 80) if res.ok else (0, 80, 255)
    if res.cx is not None and res.cy is not None:
        cv2.circle(out, (int(res.cx), int(res.cy)), 7, color, -1)
        cv2.line(out, (w // 2, int(res.cy)), (int(res.cx), int(res.cy)), color, 2)
    if res.box is not None:
        x, y, bw, bh = res.box
        cv2.rectangle(out, (x, y), (x + bw, y + bh), color, 2)
    label = "LINE OK" if res.ok else "LINE LOST"
    cv2.putText(
        out,
        f"{label} conf={res.confidence:.0f}",
        (8, 22),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.55,
        color,
        2,
        cv2.LINE_AA,
    )
    return out
