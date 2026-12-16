#!/usr/bin/env python3
"""Ground-plane geometry for PiRacer obstacle awareness.

Maps image pixels → approximate ground coordinates (meters) using camera
height/pitch/FOV, then tests whether an object intersects the car corridor
(own width + safety margin).

Optical FOV of the Waveshare cam is ~160°; usable rectilinear approx is lower.
True FOV still needs the wide lens — this module uses the full frame instead of
cropping it away, and reasons about car size.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

# Physical car (approx Waveshare PiRacer AI body)
CAR_WIDTH_M = 0.17
CAR_LENGTH_M = 0.22
# How much wider than the body we protect while driving
CORRIDOR_MARGIN_M = 0.06

# Camera mount (tune if mount changes)
CAMERA_HEIGHT_M = 0.095
CAMERA_PITCH_DEG = 22.0  # nose-down
# Usable FOV after fisheye edges (optical sticker says 160°)
HFOV_DEG = 125.0
VFOV_DEG = 95.0

# Clamp ground distances
Z_NEAR_M = 0.08
Z_FAR_M = 2.5


@dataclass
class GroundPoint:
    x: float  # +right (m), camera center
    z: float  # +forward (m)


@dataclass
class ObstacleMetric:
    z_m: float
    x_m: float
    width_m: float
    blocks: bool
    est_cm: float


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def pixel_to_ground(u: float, v: float, w: int, h: int) -> GroundPoint | None:
    """Pinhole + pitched camera → ground plane intersection."""
    if w < 2 or h < 2:
        return None
    # Normalized image plane, y+ down in pixels → camera y+ down
    nx = (u - (w - 1) * 0.5) / max(1.0, (w - 1) * 0.5)
    ny = (v - (h - 1) * 0.5) / max(1.0, (h - 1) * 0.5)
    hfov = math.radians(HFOV_DEG)
    vfov = math.radians(VFOV_DEG)
    # Ray in camera frame: x right, y down, z forward
    x = math.tan(hfov * 0.5) * nx
    y = math.tan(vfov * 0.5) * ny
    z = 1.0
    # Rotate by pitch (nose-down positive): camera looks toward ground
    pitch = math.radians(CAMERA_PITCH_DEG)
    # Rotate around X: y' = y*c - z*s, z' = y*s + z*c
    c, s = math.cos(pitch), math.sin(pitch)
    y2 = y * c - z * s
    z2 = y * s + z * c
    # Camera origin at height H above ground, looking with +z forward
    # Ray: origin (0, -H, 0) in ground frame where Y up… use Y down ground? 
    # Ground: X right, Z forward, Y up. Camera at (0, H, 0), ray dir after converting y_down→y_up.
    dir_x = x
    dir_y = -y2  # up
    dir_z = z2
    if dir_y >= -1e-6:
        # Ray parallel / upward — no ground hit
        return None
    # origin_y = H; H + t*dir_y = 0 → t = -H/dir_y
    t = -CAMERA_HEIGHT_M / dir_y
    if t <= 0:
        return None
    gx = dir_x * t
    gz = dir_z * t
    if gz < Z_NEAR_M or gz > Z_FAR_M:
        gz = _clamp(gz, Z_NEAR_M, Z_FAR_M)
    return GroundPoint(x=float(gx), z=float(gz))


def corridor_half_width(z_m: float) -> float:
    """Slightly wider corridor farther ahead (steering uncertainty)."""
    base = CAR_WIDTH_M * 0.5 + CORRIDOR_MARGIN_M
    return base + 0.04 * _clamp(z_m, 0.0, 1.5)


def obstacle_from_bbox(
    x: int,
    y: int,
    w: int,
    h: int,
    frame_w: int,
    frame_h: int,
    stop_cm: float,
) -> ObstacleMetric | None:
    """Use bbox bottom edge as contact with ground."""
    if w <= 1 or h <= 1:
        return None
    u_l = float(x)
    u_r = float(x + w)
    u_c = float(x + w * 0.5)
    v_b = float(y + h)  # bottom
    # Prefer bottom corners / center for lateral width
    pl = pixel_to_ground(u_l, v_b, frame_w, frame_h)
    pr = pixel_to_ground(u_r, v_b, frame_w, frame_h)
    pc = pixel_to_ground(u_c, v_b, frame_w, frame_h)
    if pc is None and pl is None and pr is None:
        return None
    pts = [p for p in (pl, pr, pc) if p is not None]
    z_m = min(p.z for p in pts)
    xs = [p.x for p in pts]
    x_m = sum(xs) / len(xs)
    width_m = abs(xs[-1] - xs[0]) if len(xs) >= 2 else max(0.05, w / max(1, frame_w) * z_m)
    half = corridor_half_width(z_m)
    # Blocks if any part of object width overlaps car corridor
    obj_left = x_m - width_m * 0.5
    obj_right = x_m + width_m * 0.5
    overlaps = not (obj_right < -half or obj_left > half)
    est_cm = z_m * 100.0
    blocks = bool(overlaps and est_cm <= float(stop_cm))
    return ObstacleMetric(
        z_m=z_m,
        x_m=x_m,
        width_m=width_m,
        blocks=blocks,
        est_cm=est_cm,
    )


def metric_in_corridor(metric: ObstacleMetric) -> bool:
    """True if object width overlaps the driving corridor (ignore stop_cm)."""
    half = corridor_half_width(metric.z_m)
    obj_left = metric.x_m - metric.width_m * 0.5
    obj_right = metric.x_m + metric.width_m * 0.5
    return not (obj_right < -half or obj_left > half)


def _u_scale(frame_w: int) -> tuple[float, float]:
    hfov = math.radians(HFOV_DEG)
    scale = (frame_w * 0.5) / max(1e-6, math.tan(hfov * 0.5))
    return frame_w * 0.5, scale


def u_at(x_m: float, z_m: float, frame_w: int) -> float:
    cx, scale = _u_scale(frame_w)
    return cx + (x_m / max(0.05, z_m)) * scale


def v_for_z(target_z: float, frame_w: int, frame_h: int) -> int:
    cx = frame_w * 0.5
    best_v, best_err = frame_h - 1, 1e9
    for v in range(max(1, frame_h // 6), frame_h):
        p = pixel_to_ground(cx, float(v), frame_w, frame_h)
        if p is None:
            continue
        err = abs(p.z - target_z)
        if err < best_err:
            best_err, best_v = err, v
    return best_v


def corridor_polygon(frame_w: int, frame_h: int) -> list[tuple[int, int]]:
    """Image polygon approximating the driving corridor (car gabarit) for HUD."""
    half = corridor_half_width(0.20)
    half_f = corridor_half_width(1.20)
    v_near = v_for_z(0.20, frame_w, frame_h)
    v_far = v_for_z(1.20, frame_w, frame_h)
    u_nl = int(_clamp(u_at(-half, 0.20, frame_w), 0, frame_w - 1))
    u_nr = int(_clamp(u_at(half, 0.20, frame_w), 0, frame_w - 1))
    u_fl = int(_clamp(u_at(-half_f, 1.20, frame_w), 0, frame_w - 1))
    u_fr = int(_clamp(u_at(half_f, 1.20, frame_w), 0, frame_w - 1))
    return [
        (u_nl, v_near),
        (u_nr, v_near),
        (u_fr, v_far),
        (u_fl, v_far),
    ]


def corridor_scan_rect(frame_w: int, frame_h: int) -> tuple[int, int, int, int]:
    """Axis-aligned ROI covering the gabarit corridor (for still-object scan)."""
    poly = corridor_polygon(frame_w, frame_h)
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    x0, x1 = max(0, min(xs) - 8), min(frame_w - 1, max(xs) + 8)
    # Extend upward so tall legs above the trapezoid still count.
    y0 = max(0, int(frame_h * 0.12))
    y1 = min(frame_h - 1, max(ys) + 4)
    return x0, y0, max(8, x1 - x0), max(8, y1 - y0)


def rects_intersect(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return not (ax + aw <= bx or bx + bw <= ax or ay + ah <= by or by + bh <= ay)


def danger_level(est_cm: float | None, stop_cm: float) -> str:
    """green / yellow / red for danger-zone frame color."""
    if est_cm is None or est_cm >= 900:
        return "green"
    stop = float(stop_cm)
    if est_cm <= stop:
        return "red"
    if est_cm <= stop * 1.55:
        return "yellow"
    return "green"


DANGER_COLORS = {
    "green": (0, 220, 0),
    "yellow": (0, 220, 255),
    "red": (0, 0, 255),
}
