"""Black target / stripe follower with target memory.

Locks onto one dark object near frame center, then tracks that ID over time
instead of jumping to every black blob / glare patch.
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

STEER_MAX = 0.90
THR_MIN = 0.70
THR_MAX = 1.00

ENGAGE_MIN_Y = 0.24
ENGAGE_MIN_AREA = 0.0045
ENGAGE_MIN_H = 0.05

# First lock only if target is near horizontal center
ACQUIRE_NX = 0.34
# Keep tracking within this normalized distance of last lock
TRACK_NX = 0.55
TRACK_NY = 0.45
TRACK_AREA_LO = 0.35  # vs last area
TRACK_AREA_HI = 2.80
LOST_MAX = 14  # frames (~0.35s @40Hz) before reacquire

STRAIGHT_ERR = 0.10
STRAIGHT_CURVE = 0.18
STRAIGHT_TILT = 18.0
RAMP_UP = 0.010
RAMP_DOWN = 0.045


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
    locked: bool = False  # memory lock active


@dataclass
class _Cand:
    cnt: np.ndarray
    x: int
    y: int
    bw: int
    bh: int
    cx: float
    cy: float
    area: float
    fill: float
    mean_v: float


def _norm_x(cx: float, w: int) -> float:
    return (cx / max(w - 1, 1)) * 2.0 - 1.0


def _wrap_tilt(angle_deg: float) -> float:
    tilt = float(angle_deg)
    while tilt > 90:
        tilt -= 180
    while tilt < -90:
        tilt += 180
    return tilt


def _dark_mask(bgr_roi: np.ndarray) -> tuple[np.ndarray, float]:
    """True dark material — low V, not colorful; rejects bright glare cores."""
    hsv = cv2.cvtColor(bgr_roi, cv2.COLOR_BGR2HSV)
    v = hsv[:, :, 2]
    s = hsv[:, :, 1]
    mean_v = float(np.mean(v))
    # Cap threshold so bright scenes don't mark everything "black"
    thr = int(max(26, min(58, mean_v * 0.40)))
    dark = (v <= thr) & (s <= 100)
    # Kill specular spikes: very bright pixels nearby often fool binary_inv
    bright = v >= max(170, int(mean_v + 55))
    if np.any(bright):
        dil = cv2.dilate(bright.astype(np.uint8) * 255, np.ones((7, 7), np.uint8), 1)
        dark = dark & (dil == 0)
    mask = dark.astype(np.uint8) * 255
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8), iterations=2)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8), iterations=1)
    return mask, mean_v


def _find_candidates(mask: np.ndarray, vchan: np.ndarray) -> list[_Cand]:
    rh, rw = mask.shape[:2]
    min_area = max(100.0, 0.005 * rw * rh)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    out: list[_Cand] = []
    for cnt in contours:
        area = float(cv2.contourArea(cnt))
        if area < min_area:
            continue
        x, y, bw, bh = cv2.boundingRect(cnt)
        if bw < 8 or bh < 10:
            continue
        fill = area / float(max(bw * bh, 1))
        if fill < 0.22:
            continue
        # Inside-blob darkness — reject grey carpet / light halos
        roi_v = vchan[y : y + bh, x : x + bw]
        roi_m = mask[y : y + bh, x : x + bw] > 0
        if not np.any(roi_m):
            continue
        mean_v = float(np.mean(roi_v[roi_m]))
        if mean_v > 52:
            continue
        cx = x + bw * 0.5
        cy = y + bh * 0.5
        out.append(_Cand(cnt, x, y, bw, bh, cx, cy, area, fill, mean_v))
    return out


def _cand_score_acquire(c: _Cand, rw: int, rh: int) -> float:
    nx = abs(_norm_x(c.cx, rw))
    if nx > ACQUIRE_NX:
        return -1.0
    center = 1.0 - nx / ACQUIRE_NX
    near = 0.35 + 0.65 * (c.cy / max(rh - 1, 1))
    dark = 1.0 - min(1.0, c.mean_v / 52.0)
    return c.area * (0.35 + 0.65 * center) * near * (0.5 + 0.5 * c.fill) * (0.6 + 0.4 * dark)


def _cand_score_track(c: _Cand, mem: dict, rw: int, rh: int) -> float:
    dx = abs(c.cx - mem["cx"]) / max(rw, 1)
    dy = abs(c.cy - mem["cy"]) / max(rh, 1)
    if dx > TRACK_NX or dy > TRACK_NY:
        return -1.0
    ar = c.area / max(float(mem["area"]), 1.0)
    if ar < TRACK_AREA_LO or ar > TRACK_AREA_HI:
        return -1.0
    prox = 1.0 - min(1.0, (dx * 1.2 + dy) / 1.2)
    area_sim = 1.0 - min(1.0, abs(np.log(ar)) / 1.2)
    return prox * 2.0 + area_sim * 1.2 + c.fill * 0.4 + (1.0 - c.mean_v / 52.0) * 0.3


def _geometry(
    cand: _Cand,
    mask: np.ndarray,
    y0: int,
    h: int,
    w: int,
    *,
    kp: float,
) -> LineResult:
    rh, rw = mask.shape[:2]
    cnt, x, y, bw, bh, cx, cy, area = (
        cand.cnt,
        cand.x,
        cand.y,
        cand.bw,
        cand.bh,
        cand.cx,
        cand.cy,
        cand.area,
    )
    fx, fy = int(x), int(y + y0)
    fcx, fcy = float(cx), float(cy + y0)

    rect = cv2.minAreaRect(cnt)
    box_pts = cv2.boxPoints(rect)
    box_pts[:, 1] += y0
    pts = box_pts.astype(np.float32)
    e01 = pts[1] - pts[0]
    e12 = pts[2] - pts[1]
    long = e01 if (e01[0] ** 2 + e01[1] ** 2) >= (e12[0] ** 2 + e12[1] ** 2) else e12
    angle_deg = float(np.degrees(np.arctan2(long[1], long[0])))
    tilt = _wrap_tilt(angle_deg)

    near_cx = fcx
    far_cx = fcx
    if bh >= 12:
        my0, my1 = y, y + bh
        mid = (my0 + my1) // 2
        far_cut = my0 + max(2, (my1 - my0) // 3)
        far_band = mask[my0:far_cut, :]
        near_band = mask[mid:my1, :]
        for band, name in ((far_band, "far"), (near_band, "near")):
            ys, xs = np.where(band > 0)
            if xs.size >= 6:
                c = float(np.mean(xs))
                if name == "far":
                    far_cx = c
                else:
                    near_cx = c
        curve = float(min(1.0, abs(far_cx - near_cx) / max(rw * 0.32, 1.0)))
        err = 0.40 * _norm_x(near_cx, rw) + 0.60 * _norm_x(far_cx, rw)
    else:
        curve = 0.0
        err = _norm_x(fcx, w)

    area_frac = area / float(rw * rh)
    y_norm = fcy / max(h - 1, 1)
    h_frac = bh / float(rh)
    close_enough = (
        y_norm >= ENGAGE_MIN_Y
        and area_frac >= ENGAGE_MIN_AREA
        and h_frac >= ENGAGE_MIN_H
    )
    dist = float(
        np.clip(
            0.55 * (1.0 - (y_norm - ENGAGE_MIN_Y) / max(1.0 - ENGAGE_MIN_Y, 1e-3))
            + 0.45 * (1.0 - min(1.0, area_frac / 0.08)),
            0.0,
            1.0,
        )
    )
    box = (fx, fy, int(bw), int(bh))
    corners = box_pts.astype(np.int32)
    black_frac = float(np.mean(mask > 0))

    if not close_enough:
        return LineResult(
            False,
            0.0,
            0.0,
            float(err),
            float(curve),
            fcx,
            fcy,
            black_frac,
            box,
            corners,
            float(tilt),
            seen=True,
            dist=1.0,
            locked=True,
        )

    if abs(err) < 0.05:
        err = 0.0
    turn_sign = float(np.sign(far_cx - near_cx)) if abs(far_cx - near_cx) > 2.0 else 0.0
    tilt_n = float(np.clip(tilt / 90.0, -1.0, 1.0))
    steer = float(
        np.clip(
            -kp * err - 0.32 * turn_sign * curve - 0.18 * tilt_n,
            -STEER_MAX,
            STEER_MAX,
        )
    )
    if abs(steer) < 0.05:
        steer = 0.0

    turn_load = min(
        1.0,
        0.50 * abs(err)
        + 0.35 * curve
        + 0.25 * abs(tilt_n)
        + 0.20 * abs(steer) / STEER_MAX,
    )
    approach = 1.0 - dist
    slow = min(1.0, 0.55 * turn_load + 0.50 * approach)
    thr_target = float(np.clip(THR_MIN + (THR_MAX - THR_MIN) * (1.0 - slow), THR_MIN, THR_MAX))

    return LineResult(
        True,
        steer,
        thr_target,
        float(err),
        float(curve),
        fcx,
        fcy,
        black_frac,
        box,
        corners,
        float(tilt),
        seen=True,
        dist=dist,
        locked=True,
    )


def analyze_line_bgr(
    bgr: np.ndarray,
    *,
    thresh: int | None = None,
    kp: float = 1.05,
    mem: dict | None = None,
) -> tuple[LineResult, dict | None, str]:
    """Returns (result, new_mem, phase) where phase is acquire|track|lost|empty."""
    empty = LineResult(False, 0.0, 0.0, 0.0, 0.0, None, None, 0.0)
    if bgr is None or bgr.size == 0:
        return empty, None, "empty"

    h, w = bgr.shape[:2]
    y0 = int(h * 0.08)
    roi = bgr[y0:, :]
    mask, _mean_v = _dark_mask(roi)
    # optional fixed thresh override via V
    if thresh is not None:
        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        _, mask = cv2.threshold(gray, int(thresh), 255, cv2.THRESH_BINARY_INV)

    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    vchan = hsv[:, :, 2]
    black_frac = float(np.mean(mask > 0))
    if black_frac < 0.002 or black_frac > 0.32:
        return (
            LineResult(False, 0.0, 0.0, 0.0, 0.0, None, None, black_frac),
            mem,
            "empty",
        )

    cands = _find_candidates(mask, vchan)
    if not cands:
        return (
            LineResult(False, 0.0, 0.0, 0.0, 0.0, None, None, black_frac),
            mem,
            "empty",
        )

    rh, rw = mask.shape[:2]
    chosen: _Cand | None = None
    phase = "acquire"

    if mem is not None:
        best_s = -1.0
        for c in cands:
            s = _cand_score_track(c, mem, rw, rh)
            if s > best_s:
                best_s = s
                chosen = c
        if chosen is not None and best_s > 0:
            phase = "track"
        else:
            return (
                LineResult(
                    False,
                    0.0,
                    0.0,
                    0.0,
                    0.0,
                    float(mem["cx"]),
                    float(mem["cy"] + y0),
                    black_frac,
                    locked=True,
                ),
                mem,
                "lost",
            )
    else:
        best_s = -1.0
        for c in cands:
            s = _cand_score_acquire(c, rw, rh)
            if s > best_s:
                best_s = s
                chosen = c
        if chosen is None or best_s < 0:
            # Show nearest center-ish blob as FAR hint only
            hint = max(cands, key=lambda c: _cand_score_acquire(c, rw, rh))
            if _cand_score_acquire(hint, rw, rh) < 0:
                hint = min(cands, key=lambda c: abs(_norm_x(c.cx, rw)))
            res = _geometry(hint, mask, y0, h, w, kp=kp)
            res = LineResult(
                False,
                0.0,
                0.0,
                res.err,
                res.curve,
                res.cx,
                res.cy,
                black_frac,
                res.box,
                res.corners,
                res.angle_deg,
                seen=True,
                dist=1.0,
                locked=False,
            )
            return res, None, "acquire"

    assert chosen is not None
    new_mem = {
        "cx": float(chosen.cx),
        "cy": float(chosen.cy),
        "area": float(chosen.area),
        "bw": int(chosen.bw),
        "bh": int(chosen.bh),
    }
    res = _geometry(chosen, mask, y0, h, w, kp=kp)
    res.locked = True
    # Commit memory only when close enough to drive, or already tracking
    if phase == "track" or res.ok:
        return res, new_mem, phase
    # Centered but still FAR — show hint, do not lock yet
    res.locked = False
    return res, None, "acquire"


class LineTracker:
    """Target memory + throttle ramp."""

    def __init__(self) -> None:
        self._thr = THR_MIN
        self._was_ok = False
        self._mem: dict | None = None
        self._lost = 0

    def reset(self) -> None:
        self._thr = THR_MIN
        self._was_ok = False
        self._mem = None
        self._lost = 0

    def _bump_lost(self) -> None:
        self._lost += 1
        if self._lost >= LOST_MAX:
            self._mem = None
            self._lost = 0
            self._thr = THR_MIN
            self._was_ok = False

    def update(self, bgr: np.ndarray) -> LineResult:
        res, new_mem, phase = analyze_line_bgr(bgr, mem=self._mem)

        if phase == "lost":
            self._bump_lost()
            return LineResult(
                False,
                0.0,
                0.0,
                res.err,
                res.curve,
                res.cx,
                res.cy,
                res.black_frac,
                res.box,
                res.corners,
                res.angle_deg,
                seen=False,
                dist=res.dist,
                locked=self._mem is not None,
            )

        if phase == "empty":
            if self._mem is not None:
                self._bump_lost()
            else:
                self._thr = THR_MIN
                self._was_ok = False
            return res

        if phase == "acquire" and new_mem is None:
            # Waiting for a dark target in the center corridor
            self._thr = THR_MIN
            self._was_ok = False
            return res

        # track or first engage lock
        if new_mem is not None:
            self._mem = new_mem
            self._lost = 0

        if not res.ok:
            self._thr = THR_MIN
            self._was_ok = False
            return res

        if not self._was_ok:
            self._thr = THR_MIN
            self._was_ok = True

        target = float(res.throttle)
        straight = (
            abs(res.err) <= STRAIGHT_ERR
            and res.curve <= STRAIGHT_CURVE
            and abs(res.angle_deg) <= STRAIGHT_TILT
            and abs(res.steer) <= 0.22
        )

        if target < self._thr - 0.01:
            self._thr = max(THR_MIN, self._thr - RAMP_DOWN)
            self._thr = min(self._thr, target + 0.02)
        elif straight and target > self._thr:
            self._thr = min(THR_MAX, self._thr + RAMP_UP, target)
        else:
            if not straight:
                self._thr = max(THR_MIN, min(self._thr, target))
            else:
                self._thr = 0.85 * self._thr + 0.15 * target

        self._thr = float(np.clip(self._thr, THR_MIN, THR_MAX))
        return LineResult(
            res.ok,
            res.steer,
            self._thr,
            res.err,
            res.curve,
            res.cx,
            res.cy,
            res.black_frac,
            res.box,
            res.corners,
            res.angle_deg,
            res.seen,
            res.dist,
            locked=True,
        )


def draw_target(bgr: np.ndarray, res: LineResult) -> np.ndarray:
    out = bgr
    h, w = out.shape[:2]
    # Acquisition corridor
    x0 = int(w * (0.5 - ACQUIRE_NX * 0.5))
    x1 = int(w * (0.5 + ACQUIRE_NX * 0.5))
    cv2.line(out, (x0, 0), (x0, h), (80, 80, 80), 1, cv2.LINE_AA)
    cv2.line(out, (x1, 0), (x1, h), (80, 80, 80), 1, cv2.LINE_AA)

    if res.ok:
        color = (0, 255, 0)
        tag = "LOCK"
    elif res.locked and not res.seen:
        color = (0, 200, 255)
        tag = "HOLD"
    elif res.seen:
        color = (0, 180, 255)
        tag = "WAIT" if not res.locked else "FAR"
    else:
        color = (0, 140, 255)
        tag = "LOST"

    if res.corners is not None and len(res.corners) >= 4:
        pts = res.corners.astype(np.int32).reshape((-1, 1, 2))
        cv2.polylines(out, [pts], True, color, 2, cv2.LINE_AA)
        for p in res.corners.astype(np.int32):
            cv2.circle(out, (int(p[0]), int(p[1])), 3, color, -1, cv2.LINE_AA)
        if res.ok and res.cx is not None and res.cy is not None and abs(res.steer) > 0.04:
            tx = int(np.clip(res.cx - res.err * w * 0.2, 0, w - 1))
            ty = int(np.clip(res.cy - 16, 0, h - 1))
            cv2.arrowedLine(
                out,
                (int(res.cx), int(res.cy)),
                (tx, ty),
                color,
                2,
                cv2.LINE_AA,
                tipLength=0.35,
            )
    elif res.box is not None:
        x, y, bw, bh = res.box
        cv2.rectangle(out, (x, y), (x + bw, y + bh), color, 2, cv2.LINE_AA)

    cv2.putText(
        out,
        f"{tag} ang={res.angle_deg:+.0f} e={res.err:+.2f} t={res.throttle:.2f}",
        (4, 16),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.38,
        (255, 255, 255),
        1,
        cv2.LINE_AA,
    )
    return out
