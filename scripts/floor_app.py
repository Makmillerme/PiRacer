#!/usr/bin/env python3
"""PiRacer floor control: fast MJPEG + manual WASD + color follow + Donkey-style line."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import mimetypes
import os
import sys
import socket
import struct
import subprocess
import socketserver
import threading
import time
from http import server
from pathlib import Path
from threading import Condition
from urllib.parse import parse_qs, urlparse

from adafruit_ina219 import INA219
from adafruit_ssd1306 import SSD1306_I2C
from board import SCL, SDA
from libcamera import Transform
from PIL import Image, ImageDraw, ImageFont
from picamera2 import Picamera2
import busio

import cv2
import numpy as np

from piracer_drv8870 import PiRacerDRV8870
import color_follow
import line_follow

VALID_MODES = ("manual", "color", "line")

HOST = "0.0.0.0"
PORT = 8088

# Low-latency camera: small frame, high FPS, soft JPEG.
CAM_W = 480
CAM_H = 360
CAM_FPS = 30
STREAM_JPEG_Q = 52
CONTROL_HZ = 50
VISION_HZ = 40
STEER_LIMIT = 0.90  # pre-clip; final endstops in piracer_drv8870 (L0.72 / R0.90)
LINE_POWER_FLOOR = 0.70  # LINE never below 70% motor
# Autonomous (COLOR/LINE/turn test): fixed motor power — ignore UI slider
# COLOR/LINE/turn use MAN power slider (state["power"]), not a fixed ceiling
# Ackermann pivot timing reference at current MAN power + max steer
TURN_S_PER_90 = 1.15
TURN_PAUSE_S = 0.85  # brake window between FWD↔REV (reverse interlock)
TURN_DEGREES = (90, 180, 270, 360)
# Manual pad: if no cmd refresh, cut motors (lost pointerup / dropped WS frame)
PAD_STALE_S = 0.35
HOLD_LOCK_MAX_S = 12.0

CAM_SIZE_CHOICES = (
    (320, 240),
    (480, 360),
    (640, 480),
    (800, 600),
    (1280, 720),
)
CAM_FPS_CHOICES = (10, 15, 20, 24, 30)

DEFAULT_POWER = 0.85
BATT_V_EMPTY = 9.6
BATT_V_FULL = 12.6

_APP_DIR = Path(__file__).resolve().parent
SETTINGS_PATH = _APP_DIR / "drive_settings.json"
WEB_DIST_CANDIDATES = (_APP_DIR / "web_dist",)

# Fallback UI if web_dist missing
PAGE = """<!doctype html>
<html><head><meta charset="utf-8"/><meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1"/>
<title>PiRacer</title>
<style>
html,body{margin:0;height:100%;background:#000;color:#fff;font-family:system-ui,sans-serif;overflow:hidden}
#v{position:fixed;inset:0;width:100%;height:100%;object-fit:cover}
#hud{position:fixed;left:12px;right:12px;top:10px;display:flex;justify-content:space-between;z-index:2;pointer-events:none;text-shadow:0 1px 3px #000}
.pad{position:fixed;bottom:18px;z-index:3;display:flex;gap:12px}
.L{left:14px}.R{right:14px;flex-direction:column}
.btn{width:72px;height:72px;border-radius:16px;border:2px solid #fff6;background:#141820aa;color:#fff;font-size:26px;font-weight:700}
#stop{position:fixed;left:50%;bottom:22px;transform:translateX(-50%);z-index:3;height:44px;min-width:90px;border-radius:12px;border:2px solid #f88;background:#781414aa;color:#fff;font-weight:700}
#mode{position:fixed;left:50%;top:48px;transform:translateX(-50%);z-index:4;height:40px;padding:0 16px;border-radius:12px;border:2px solid #fff5;background:#0c0e12aa;color:#fff;font-weight:700}
#lock{position:fixed;left:50%;top:94px;transform:translateX(-50%);z-index:4;pointer-events:none;font:700 13px system-ui;text-shadow:0 1px 3px #000;color:#8cf;min-height:1em}
</style></head><body>
<img id="v" src="/stream.mjpg"/>
<div id="hud"><b>PiRacer</b><div id="net">…</div></div>
<button id="mode" type="button">MAN</button>
<div id="lock"></div>
<div class="pad L" style="flex-direction:column;gap:10px">
  <div style="display:flex;gap:12px">
    <button class="btn" id="btnQ" type="button" style="width:56px;height:56px;font-size:20px">Q</button>
    <button class="btn" id="btnE" type="button" style="width:56px;height:56px;font-size:20px">E</button>
    </div>
  <div style="display:flex;gap:12px">
    <button class="btn" data-k="a">A</button><button class="btn" data-k="d">D</button>
  </div>
</div>
<div class="pad R"><button class="btn" data-k="w">W</button><button class="btn" data-k="s">S</button></div>
<button id="stop" data-k="x">STOP</button>
<script>
let mode='manual', pressed=new Set(), ws=null, last='';
const net=document.getElementById('net'), lockEl=document.getElementById('lock');
function sendRaw(c){if(ws&&ws.readyState===1)ws.send(c); else fetch('/cmd?c='+encodeURIComponent(c));}
function cmd(){let t=0,s=0,b=0; if(pressed.has('w'))t=1; if(pressed.has('s'))t=-1; if(pressed.has('a'))s=1; if(pressed.has('d'))s=-1; if(pressed.has('x')){t=0;s=0;b=1;}
  let c='t='+t+';s='+s+(b?';b=1':''); if(c===last)return; last=c; sendRaw(c);}
function down(k){pressed.add(k);cmd();} function up(k){pressed.delete(k);cmd();}
document.querySelectorAll('[data-k]').forEach(el=>{const k=el.getAttribute('data-k');
  el.onpointerdown=e=>{e.preventDefault();down(k)}; el.onpointerup=e=>{e.preventDefault();up(k)};
  el.onpointercancel=e=>{e.preventDefault();up(k)};});
document.getElementById('mode').onclick=()=>{mode=mode==='manual'?'color':(mode==='color'?'line':'manual');
  document.getElementById('mode').textContent=mode==='line'?'LINE':(mode==='color'?'COLOR':'MAN');
  fetch('/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({mode})});};
document.getElementById('btnQ').onclick=e=>{e.preventDefault();sendRaw('q=1');};
document.getElementById('btnE').onclick=e=>{e.preventDefault();sendRaw('e=1');};
const keyMap={KeyW:'w',KeyA:'a',KeyS:'s',KeyD:'d',Space:'x'};
window.addEventListener('keydown',e=>{
  if(e.repeat)return;
  if(e.code==='KeyQ'){e.preventDefault();sendRaw('q=1');return;}
  if(e.code==='KeyE'){e.preventDefault();sendRaw('e=1');return;}
  const k=keyMap[e.code]; if(!k)return; e.preventDefault(); down(k);
});
window.addEventListener('keyup',e=>{
  const k=keyMap[e.code]; if(!k)return; e.preventDefault(); up(k);
});
window.addEventListener('blur',()=>{pressed.clear();last='';cmd();});
document.addEventListener('visibilitychange',()=>{if(document.hidden){pressed.clear();last='';cmd();}});
setInterval(()=>{if(pressed.size){last='';cmd();}},80);
function wsConnect(){ws=new WebSocket((location.protocol==='https:'?'wss:':'ws:')+'//'+location.host+'/ws');
  ws.onclose=()=>setTimeout(wsConnect,500);} wsConnect();
setInterval(async()=>{try{const j=await(await fetch('/status')).json();
  net.innerHTML='BAT '+(j.batt_pct??'--')+'%<br/>'+j.ip+'<br/>WiFi '+(j.ssid||'?');
  if(j.mode){mode=j.mode; document.getElementById('mode').textContent=mode==='line'?'LINE':(mode==='color'?'COLOR':'MAN');}
  const sl=j.steer_lock||'';
  lockEl.textContent=sl==='left'?'SERVO LOCK ← Q':(sl==='right'?'SERVO LOCK → E':'');
  const q=document.getElementById('btnQ'), ee=document.getElementById('btnE');
  if(q) q.style.outline=sl==='left'?'2px solid #8cf':'none';
  if(ee) ee.style.outline=sl==='right'?'2px solid #8cf':'none';
}catch(e){}},800);
</script></body></html>
"""


class StreamingOutput:
    def __init__(self) -> None:
        self.frame: bytes | None = None
        self.condition = Condition()

    def set_frame(self, jpeg: bytes) -> None:
        with self.condition:
            self.frame = jpeg
            self.condition.notify_all()


output = StreamingOutput()
car_lock = threading.RLock()  # reentrant: apply_settings/apply_cmd may save while holding
car: PiRacerDRV8870 | None = None
oled = None
battery = None
latest_bgr: np.ndarray | None = None
frame_lock = threading.Lock()
picam2_ref: Picamera2 | None = None
cam_apply_lock = threading.Lock()
_cam_need_size = False
_cam_need_controls = False


def _default_cam() -> dict:
    return {
        "w": CAM_W,
        "h": CAM_H,
        "fps": CAM_FPS,
        "quality": STREAM_JPEG_Q,
        "zoom": 1.0,  # 1=wide FOV, >1 = digital zoom in
    }


state = {
    "ip": "?",
    "hostname": "piracer",
    "ssid": "?",
    "batt_pct": None,
    "power": DEFAULT_POWER,
    "mode": "manual",  # manual | color | line
    "cam": _default_cam(),
    "color": color_follow.default_color_cfg(),
    "line": line_follow.default_line_cfg(),
    "user_throttle": 0.0,
    "user_steer": 0.0,
    "actual_throttle": 0.0,
    "actual_steer": 0.0,
    "brake": False,
    "steer_lock": None,  # None | "left" | "right" — hold at driver endstops
    "last_pad_cmd_t": 0.0,  # monotonic; manual deadman
    "line_ok": False,
    "line_seen": False,
    "line_err": 0.0,
    "line_curve": 0.0,
    "line_angle": 0.0,
    "line_box": None,
    "line_corners": None,
    "color_ok": False,
    "color_seen": False,
    "color_area": 0.0,
    "color_err": 0.0,
    "color_box": None,
    "color_phase": "idle",
    "search_side": None,
    "pad_rev_override": False,
    "ai_running": False,  # COLOR/LINE: detect+overlay always; motors only when True
    "turn_s_per_90": TURN_S_PER_90,
    "vision_hz": 0.0,
}


def local_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "0.0.0.0"


def battery_percent() -> int | None:
    global battery
    if battery is None:
        return None
    try:
        v = float(battery.bus_voltage + battery.shunt_voltage)
        pct = (v - BATT_V_EMPTY) / (BATT_V_FULL - BATT_V_EMPTY) * 100.0
        return int(max(0, min(100, round(pct))))
    except Exception:
        return None


def current_wifi_ssid() -> str:
    """Best-effort SSID — control works over IP even if this returns '?'."""
    cmds = (
        ["iwgetid", "-r"],
        ["nmcli", "-t", "-f", "GENERAL.CONNECTION", "device", "show", "wlan0"],
        ["nmcli", "-t", "-f", "NAME,TYPE,DEVICE", "connection", "show", "--active"],
        ["nmcli", "-t", "-f", "ACTIVE,SSID", "dev", "wifi"],
    )
    for cmd in cmds:
        try:
            out = subprocess.check_output(
                cmd,
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=3,
            ).strip()
        except Exception:
            continue
        if not out:
            continue
        if cmd[0] == "iwgetid":
            return out[:21]
        if "GENERAL.CONNECTION" in cmd:
            for line in out.splitlines():
                if "GENERAL.CONNECTION" in line or line.startswith("GENERAL.CONNECTION:"):
                    val = line.split(":", 1)[-1].strip()
                    if val and val.lower() not in ("--", "unknown"):
                        return val[:21]
            if ":" not in out and out.lower() not in ("--", "unknown"):
                return out[:21]
            continue
        if cmd[-1] == "--active":
            for line in out.splitlines():
                parts = line.split(":")
                if len(parts) >= 3 and parts[1] == "802-11-wireless":
                    return (parts[0] or "?")[:21]
            continue
        for line in out.splitlines():
            if line.startswith("yes:"):
                return (line.split(":", 1)[1] or "?")[:21]
    return "?"


def oled_blank() -> None:
    global oled
    if oled is None:
        return
    image = Image.new("1", (oled.width, oled.height), 0)
    oled.image(image)
    oled.show()


def oled_status_lines() -> list[str]:
    ssid = state.get("ssid") or "?"
    ip = state.get("ip") or "?"
    pct = state.get("batt_pct")
    batt = f"BAT {pct}%" if pct is not None else "BAT --%"
    return [f"WiFi {ssid}"[:21], str(ip)[:21], batt[:21]]


def oled_draw(lines: list[str]) -> None:
    global oled
    if oled is None:
        return
    image = Image.new("1", (oled.width, oled.height))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, oled.width, oled.height), outline=0, fill=0)
    try:
        font = ImageFont.load_default()
    except Exception:
        font = None
    y = 0
    for line in lines[:3]:
        draw.text((0, y), line[:21], font=font, fill=255)
        y += 10
    oled.image(image)
    oled.show()


def boot_self_test(vehicle: PiRacerDRV8870) -> None:
    logging.info("boot self-test: motors forward/back")
    vehicle.set_steering_percent(0.0)
    vehicle.set_throttle_percent(0.35)
    time.sleep(0.55)
    vehicle.coast()
    time.sleep(0.2)
    vehicle.set_throttle_percent(-0.35)
    time.sleep(0.55)
    vehicle.coast()
    time.sleep(0.2)
    logging.info("boot self-test: servo sweep")
    # Use same software endstops as live driving (not mechanical slam ±1).
    for s in (0.0, 0.72, -0.90, 0.72, -0.90, 0.0):
        vehicle.set_steering_percent(s)
        time.sleep(0.4)
    vehicle.set_steering_percent(0.0)
    vehicle.coast()
    logging.info("boot self-test: done")
    # Wi-Fi connect chirp (motors as speaker) when already associated.
    try:
        ssid = current_wifi_ssid()
        if not ssid or ssid == "?":
            time.sleep(0.5)
            ssid = current_wifi_ssid()
        if ssid and ssid != "?":
            app_dir = str(Path(__file__).resolve().parent)
            if app_dir not in sys.path:
                sys.path.insert(0, app_dir)
            import wifi_connect_chirp as chirp  # type: ignore

            logging.info("boot self-test: wifi chirp ssid=%s", ssid)
            chirp.chirp_pattern(car=vehicle)
            logging.info("boot self-test: wifi chirp OK")
        else:
            logging.info("boot self-test: no wifi yet, skip chirp")
    except Exception as exc:
        logging.warning("boot self-test: wifi chirp failed: %s", exc)


def _clamp_cam(raw: dict | None) -> dict:
    cam = _default_cam()
    if not isinstance(raw, dict):
        return cam
    try:
        w = int(raw.get("w", cam["w"]))
        h = int(raw.get("h", cam["h"]))
    except Exception:
        w, h = cam["w"], cam["h"]
    if (w, h) not in CAM_SIZE_CHOICES:
        # pick nearest by width
        w, h = min(CAM_SIZE_CHOICES, key=lambda s: abs(s[0] - w))
    try:
        fps = int(raw.get("fps", cam["fps"]))
    except Exception:
        fps = cam["fps"]
    if fps not in CAM_FPS_CHOICES:
        fps = min(CAM_FPS_CHOICES, key=lambda x: abs(x - fps))
    try:
        quality = int(raw.get("quality", cam["quality"]))
    except Exception:
        quality = cam["quality"]
    quality = max(30, min(90, quality))
    try:
        zoom = float(raw.get("zoom", cam["zoom"]))
    except Exception:
        zoom = cam["zoom"]
    zoom = max(1.0, min(2.5, round(zoom * 10) / 10))
    return {"w": w, "h": h, "fps": fps, "quality": quality, "zoom": zoom}


def load_drive_settings() -> None:
    try:
        raw = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except Exception:
        return
    with car_lock:
        if "power" in raw:
            try:
                p = float(raw["power"])
                if p > 1.0:
                    p /= 100.0
                state["power"] = max(0.1, min(1.0, p))
            except Exception:
                pass
        m = str(raw.get("mode", "")).strip().lower()
        if m in VALID_MODES:
            state["mode"] = m
        elif m in ("ai", "roam"):
            state["mode"] = "manual"
        if "cam" in raw:
            state["cam"] = _clamp_cam(raw.get("cam"))
        if "color" in raw:
            state["color"] = color_follow.clamp_color_cfg(raw.get("color"))
        if "line" in raw:
            state["line"] = line_follow.clamp_line_cfg(raw.get("line"))
        if "turn_s_per_90" in raw:
            try:
                state["turn_s_per_90"] = max(
                    0.4, min(3.0, float(raw["turn_s_per_90"]))
                )
            except Exception:
                pass


def save_drive_settings() -> None:
    try:
        with car_lock:
            payload = {
                "power": state.get("power"),
                "mode": state.get("mode"),
                "cam": dict(state.get("cam") or _default_cam()),
                "color": dict(state.get("color") or color_follow.default_color_cfg()),
                "line": dict(state.get("line") or line_follow.default_line_cfg()),
                "turn_s_per_90": float(state.get("turn_s_per_90") or TURN_S_PER_90),
            }
        SETTINGS_PATH.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    except Exception:
        pass


def _cam_public_unlocked() -> dict:
    cam = dict(state.get("cam") or _default_cam())
    cam["sizes"] = [{"w": w, "h": h, "label": f"{w}×{h}"} for w, h in CAM_SIZE_CHOICES]
    cam["fps_choices"] = list(CAM_FPS_CHOICES)
    return cam


def _cam_public() -> dict:
    with car_lock:
        return _cam_public_unlocked()


def _apply_scaler_zoom(picam2: Picamera2, zoom: float) -> None:
    """Digital zoom via ScalerCrop. 1.0 = full FOV, 2.0 ≈ 2× closer."""
    zoom = max(1.0, min(2.5, float(zoom)))
    full = picam2.camera_properties.get("ScalerCropMaximum")
    if not full or len(full) < 4:
        return
    fx, fy, fw, fh = [int(v) for v in full]
    if fw < 16 or fh < 16:
        return
    cw = max(16, int(fw / zoom)) & ~1
    ch = max(16, int(fh / zoom)) & ~1
    cx = fx + max(0, (fw - cw) // 2)
    cy = fy + max(0, (fh - ch) // 2)
    picam2.set_controls({"ScalerCrop": (cx, cy, cw, ch)})


def _apply_cam_controls(picam2: Picamera2, cam: dict) -> None:
    try:
        picam2.set_controls({"FrameRate": float(cam["fps"])})
    except Exception as exc:
        logging.warning("FrameRate set failed: %s", exc)
    try:
        _apply_scaler_zoom(picam2, float(cam["zoom"]))
    except Exception as exc:
        logging.warning("ScalerCrop zoom failed: %s", exc)


def _reconfigure_cam_size(picam2: Picamera2, cam: dict) -> None:
    picam2.stop()
    cfg = picam2.create_video_configuration(
        # BGR888 = native OpenCV order (RGB888 on Pi often looks R↔B swapped)
        main={"size": (int(cam["w"]), int(cam["h"])), "format": "BGR888"},
        controls={"FrameRate": float(cam["fps"])},
        buffer_count=2,
        transform=Transform(hflip=True, vflip=True),
    )
    picam2.configure(cfg)
    picam2.start()
    _apply_cam_controls(picam2, cam)
    logging.info(
        "camera reconfigured %sx%s@%s zoom=%.1f q=%s",
        cam["w"],
        cam["h"],
        cam["fps"],
        cam["zoom"],
        cam["quality"],
    )


def parse_drive_cmd(raw: str) -> tuple[float, float, bool, str | None]:
    thr = 0.0
    st = 0.0
    hard_stop = False
    lock_tog: str | None = None  # "left" | "right"
    for part in raw.split(";"):
        if part.startswith("t="):
            try:
                thr = float(part[2:])
            except ValueError:
                thr = 0.0
        elif part.startswith("s="):
            try:
                st = float(part[2:])
            except ValueError:
                st = 0.0
        elif part.startswith("b="):
            hard_stop = part[2:].strip() in ("1", "true", "yes")
        elif part.startswith("q=") and part[2:].strip() in ("1", "true", "yes"):
            lock_tog = "left"
        elif part.startswith("e=") and part[2:].strip() in ("1", "true", "yes"):
            lock_tog = "right"
    return thr, st, hard_stop, lock_tog


def _toggle_steer_lock(side: str) -> str:
    """Lock servo at current software endstops (does not change %)."""
    cur = state.get("steer_lock")
    if cur == side:
        state["steer_lock"] = None
        return "off"
    state["steer_lock"] = side
    return side


def apply_cmd(raw: str) -> str:
    thr, st, hard_stop, lock_tog = parse_drive_cmd(raw)
    with car_lock:
        mode = state.get("mode") or "manual"
        state["last_pad_cmd_t"] = time.monotonic()
        if lock_tog in ("left", "right"):
            new = _toggle_steer_lock(lock_tog)
            return f"ok STEER_LOCK={new}"
        if hard_stop:
            state["brake"] = True
            state["user_throttle"] = 0.0
            state["user_steer"] = 0.0
            state["steer_lock"] = None
            state["pad_rev_override"] = False
            state["ai_running"] = False
            if mode in ("line", "color"):
                state["mode"] = "manual"
                save_drive_settings()
            return "ok STOP"
        state["brake"] = False
        # In color/line mode, pad only allowed for reverse / emergency steer nudge
        if mode in ("line", "color"):
            if thr < 0:
                state["pad_rev_override"] = True
                state["user_throttle"] = thr
                state["user_steer"] = st
            elif abs(thr) < 1e-6 and abs(st) > 1e-6:
                state["user_steer"] = st
            elif abs(thr) < 1e-6:
                state["pad_rev_override"] = False
                if float(state.get("user_throttle") or 0.0) < 0:
                    state["user_throttle"] = 0.0
                if abs(st) < 1e-6:
                    state["user_steer"] = 0.0
                elif abs(st) > 1e-6:
                    state["user_steer"] = st
            tag = "COLOR-PAD" if mode == "color" else "LINE-PAD"
            return f"ok {tag} t={thr:+.2f} s={st:+.2f}"
        state["user_throttle"] = thr
        state["user_steer"] = st
        return f"ok MAN t={thr:+.2f} s={st:+.2f}"


def _hold_lock_active() -> bool:
    """True while chirp owns actuators; auto-clear stale lock files."""
    try:
        age = time.time() - os.path.getmtime(HOLD_LOCK)
    except OSError:
        return False
    if age > HOLD_LOCK_MAX_S:
        try:
            os.remove(HOLD_LOCK)
        except OSError:
            pass
        logging.warning("cleared stale HOLD_LOCK age=%.1fs", age)
        return False
    return True


def apply_settings_patch(patch: dict) -> dict:
    global _cam_need_size, _cam_need_controls
    with car_lock:
        if "power" in patch:
            try:
                p = float(patch["power"])
                if p > 1.0:
                    p /= 100.0
                state["power"] = max(0.1, min(1.0, round(p * 10) / 10))
            except Exception:
                pass
        if "mode" in patch:
            m = str(patch["mode"]).strip().lower()
            if m in ("ai", "roam"):
                m = "manual"
            if m in VALID_MODES:
                prev_m = state.get("mode")
                state["mode"] = m
                state["pad_rev_override"] = False
                # Selecting AI mode arms settings UI but does not drive until Start
                if m != prev_m:
                    state["ai_running"] = False
                if m == "manual":
                    state["user_throttle"] = 0.0
                    state["user_steer"] = 0.0
                    state["ai_running"] = False
        if "ai_running" in patch:
            try:
                want = bool(patch["ai_running"])
            except Exception:
                want = False
            if state.get("mode") in ("color", "line"):
                state["ai_running"] = want
                if want:
                    state["brake"] = False
                else:
                    state["user_throttle"] = 0.0
                    state["user_steer"] = 0.0
            else:
                state["ai_running"] = False
        if "cam" in patch and isinstance(patch.get("cam"), dict):
            prev = dict(state.get("cam") or _default_cam())
            nxt = _clamp_cam({**prev, **patch["cam"]})
            state["cam"] = nxt
            if (nxt["w"], nxt["h"]) != (prev["w"], prev["h"]):
                _cam_need_size = True
            if nxt["fps"] != prev["fps"] or abs(float(nxt["zoom"]) - float(prev["zoom"])) > 1e-6:
                _cam_need_controls = True
            # quality applied live in camera_loop
        if "color" in patch and isinstance(patch.get("color"), dict):
            prev_c = dict(state.get("color") or color_follow.default_color_cfg())
            state["color"] = color_follow.clamp_color_cfg({**prev_c, **patch["color"]})
        if "line" in patch and isinstance(patch.get("line"), dict):
            prev_l = dict(state.get("line") or line_follow.default_line_cfg())
            state["line"] = line_follow.clamp_line_cfg({**prev_l, **patch["line"]})
        if "turn_s_per_90" in patch:
            try:
                state["turn_s_per_90"] = max(
                    0.4, min(3.0, float(patch["turn_s_per_90"]))
                )
            except Exception:
                pass
        out = {
            "power": state["power"],
            "mode": state["mode"],
            "ai_running": bool(state.get("ai_running")),
            "ai_drive_power": float(state.get("power") or DEFAULT_POWER),
            "turn_s_per_90": float(state.get("turn_s_per_90") or TURN_S_PER_90),
            "cam": _cam_public_unlocked(),
            "color": dict(state.get("color") or color_follow.default_color_cfg()),
            "line": dict(state.get("line") or line_follow.default_line_cfg()),
            "color_presets": list(color_follow.PRESET_NAMES),
        }
    save_drive_settings()
    sound_patch = patch.get("sound") if isinstance(patch.get("sound"), dict) else None
    if sound_patch:
        out["sound"] = save_sound_cfg(sound_patch)
    else:
        out["sound"] = load_sound_cfg()
    return out


def settings_payload() -> dict:
    with car_lock:
        out = {
            "power": state.get("power"),
            "mode": state.get("mode"),
            "ai_running": bool(state.get("ai_running")),
            "ai_drive_power": float(state.get("power") or DEFAULT_POWER),
            "turn_s_per_90": float(state.get("turn_s_per_90") or TURN_S_PER_90),
            "cam": _cam_public_unlocked(),
            "color": dict(state.get("color") or color_follow.default_color_cfg()),
            "line": dict(state.get("line") or line_follow.default_line_cfg()),
            "color_presets": list(color_follow.PRESET_NAMES),
        }
    out["sound"] = load_sound_cfg()
    return out


def camera_loop(picam2: Picamera2, stop_evt: threading.Event) -> None:
    """Capture → optional line overlay → JPEG stream. Also publishes BGR for vision."""
    global latest_bgr, _cam_need_size, _cam_need_controls
    while not stop_evt.is_set():
        with cam_apply_lock:
            do_size = _cam_need_size
            do_ctrl = _cam_need_controls
            if do_size or do_ctrl:
                _cam_need_size = False
                _cam_need_controls = False
                with car_lock:
                    cam = dict(state.get("cam") or _default_cam())
                try:
                    if do_size:
                        _reconfigure_cam_size(picam2, cam)
                    else:
                        _apply_cam_controls(picam2, cam)
                except Exception:
                    logging.exception("camera apply failed")
                    time.sleep(0.05)
                    continue

        try:
            # Picamera2 "BGR888"/"RGB888" channel order is unreliable on this
            # OV5647 stack — empirically buffers are RGB memory order, while
            # OpenCV imencode/HSV expect BGR. Always swap R↔B once.
            raw = picam2.capture_array("main")
            bgr = raw[:, :, ::-1].copy()
        except Exception:
            time.sleep(0.01)
            continue
        with frame_lock:
            latest_bgr = bgr
        with car_lock:
            mode = state.get("mode")
            q = int((state.get("cam") or {}).get("quality") or STREAM_JPEG_Q)
            line_cfg = line_follow.cfg_from_dict(
                state.get("line") or line_follow.default_line_cfg()
            )
            line_dbg = line_follow.LineResult(
                ok=bool(state.get("line_ok")),
                steer=float(state.get("actual_steer") or 0.0),
                throttle=float(state.get("actual_throttle") or 0.0),
                err=float(state.get("line_err") or 0.0),
                curve=float(state.get("line_curve") or 0.0),
                cx=None,
                cy=None,
                black_frac=0.0,
                box=state.get("line_box"),
                corners=state.get("line_corners"),
                angle_deg=float(state.get("line_angle") or 0.0),
                seen=bool(state.get("line_seen")),
            )
            if state.get("line_box"):
                x, y, bw, bh = state["line_box"]
                line_dbg.cx = x + bw * 0.5
                line_dbg.cy = y + bh * 0.5
            color_dbg = color_follow.ColorResult(
                ok=bool(state.get("color_ok")),
                seen=bool(state.get("color_seen")),
                steer=float(state.get("actual_steer") or 0.0),
                throttle=float(state.get("actual_throttle") or 0.0),
                err=float(state.get("color_err") or 0.0),
                area=float(state.get("color_area") or 0.0),
                cx=None,
                cy=None,
                box=state.get("color_box"),
                phase=str(state.get("color_phase") or "idle"),
                search_side=state.get("search_side"),
            )
            if state.get("color_box"):
                x, y, bw, bh = state["color_box"]
                color_dbg.cx = x + bw * 0.5
                color_dbg.cy = y + bh * 0.5
        view = bgr
        if mode == "line":
            view = line_follow.draw_target(view, line_dbg, line_cfg)
        elif mode == "color":
            view = color_follow.draw_target(view, color_dbg)
        # manual: full FOV, no ROI overlay
        encode_params = [int(cv2.IMWRITE_JPEG_QUALITY), max(30, min(90, q))]
        ok, buf = cv2.imencode(".jpg", view, encode_params)
        if ok:
            output.set_frame(buf.tobytes())


def vision_loop(stop_evt: threading.Event) -> None:
    """Color / line analysis — never writes PCA. control_loop owns I2C."""
    dt = 1.0 / VISION_HZ
    last_hz_t = time.monotonic()
    frames = 0
    line_tracker = line_follow.LineTracker()
    color_tracker = color_follow.ColorTracker()
    last_mode = "manual"
    while not stop_evt.is_set():
        t0 = time.monotonic()
        with car_lock:
            mode = state.get("mode") or "manual"
            running = bool(state.get("ai_running"))
            color_cfg_d = dict(state.get("color") or color_follow.default_color_cfg())
            line_cfg_d = dict(state.get("line") or line_follow.default_line_cfg())
        if mode != last_mode:
            line_tracker.reset()
            color_tracker.reset()
            last_mode = mode
        if mode not in ("line", "color"):
            with car_lock:
                state["line_ok"] = False
                state["color_ok"] = False
                state["color_phase"] = "idle"
            time.sleep(0.05)
            continue
        with frame_lock:
            frame = None if latest_bgr is None else latest_bgr.copy()
        if frame is None:
            time.sleep(0.005)
            continue
        if mode == "line":
            line_tracker.set_cfg(line_follow.cfg_from_dict(line_cfg_d))
            res = line_tracker.update(frame)
            with car_lock:
                state["line_ok"] = bool(res.ok)
                state["line_seen"] = bool(res.seen)
                state["line_err"] = float(res.err)
                state["line_curve"] = float(res.curve)
                state["line_angle"] = float(res.angle_deg)
                state["line_box"] = res.box
                state["line_corners"] = None
                state["color_ok"] = False
                state["color_phase"] = "idle"
                if not running:
                    if not state.get("pad_rev_override"):
                        state["user_throttle"] = 0.0
                        state["user_steer"] = 0.0
                elif not state.get("brake") and not state.get("pad_rev_override"):
                    if res.ok:
                        state["user_throttle"] = float(res.throttle)
                        state["user_steer"] = float(res.steer)
                    else:
                        state["user_throttle"] = 0.0
                        state["user_steer"] = 0.0
        else:
            # COLOR: always detect for overlay; search FSM only when running
            color_tracker.set_cfg(color_follow.cfg_from_dict(color_cfg_d))
            if running:
                cres = color_tracker.update(frame)
            else:
                color_tracker.reset()
                cres = color_follow.detect_blob(frame, color_tracker.cfg)
                cres.phase = "armed" if cres.ok else "idle"
            with car_lock:
                state["color_ok"] = bool(cres.ok)
                state["color_seen"] = bool(cres.seen)
                state["color_area"] = float(cres.area)
                state["color_err"] = float(cres.err)
                state["color_box"] = cres.box
                state["color_phase"] = cres.phase
                state["search_side"] = cres.search_side
                state["line_ok"] = False
                if not running:
                    if not state.get("pad_rev_override"):
                        state["user_throttle"] = 0.0
                        state["user_steer"] = 0.0
                elif not state.get("brake") and not state.get("pad_rev_override"):
                    state["user_throttle"] = float(cres.throttle)
                    state["user_steer"] = float(cres.steer)
        frames += 1
        now = time.monotonic()
        if now - last_hz_t >= 1.0:
            with car_lock:
                state["vision_hz"] = frames / (now - last_hz_t)
            frames = 0
            last_hz_t = now
        time.sleep(max(0.0, dt - (time.monotonic() - t0)))


def control_loop(stop_evt: threading.Event) -> None:
    dt = 1.0 / CONTROL_HZ
    last_oled = 0.0
    last_meta = 0.0
    while not stop_evt.is_set():
        t0 = time.monotonic()
        held = _hold_lock_active()
        with car_lock:
            user_t = float(state.get("user_throttle") or 0.0)
            user_s = float(state.get("user_steer") or 0.0)
            power = float(state.get("power") or DEFAULT_POWER)
            stop_lock = bool(state.get("brake"))
            mode = state.get("mode") or "manual"

            # Deadman: lost button-up / dropped frame → stop (manual only)
            if mode == "manual" and not stop_lock:
                last_pad = float(state.get("last_pad_cmd_t") or 0.0)
                if last_pad > 0.0 and (time.monotonic() - last_pad) > PAD_STALE_S:
                    user_t = 0.0
                    user_s = 0.0
                    state["user_throttle"] = 0.0
                    state["user_steer"] = 0.0

            # ±90% pre-clip; driver still applies L/R endstop %
            # Manual stick deadband only — MUST NOT apply in LINE/COLOR (tick / search)
            if mode == "manual" and abs(user_s) < 0.06:
                user_s = 0.0
            steer_cmd = 0.0 if stop_lock else max(-STEER_LIMIT, min(STEER_LIMIT, user_s))
            if stop_lock:
                thr = 0.0
            elif mode == "line":
                # MAN power slider = ceiling; vision intent maps into [floor..ceiling]
                if abs(user_t) < 0.05:
                    thr = 0.0
                else:
                    ceiling = max(0.1, min(1.0, power))
                    floor = min(LINE_POWER_FLOOR, ceiling)
                    span = max(1e-6, 1.0 - floor)
                    t_norm = (min(1.0, max(floor, abs(user_t))) - floor) / span
                    mag = floor + t_norm * (ceiling - floor)
                    thr = mag if user_t > 0 else -mag
            elif mode == "color":
                # MAN power slider; vision ±intent (−1..+1)
                if abs(user_t) < 0.05:
                    thr = 0.0
                else:
                    thr = (1.0 if user_t > 0 else -1.0) * max(0.1, min(1.0, power)) * min(
                        1.0, abs(user_t)
                    )
            else:
                thr = max(-1.0, min(1.0, user_t * power))
                steer_cmd = max(-STEER_LIMIT, min(STEER_LIMIT, steer_cmd))

            # Q/E lock at current software extremes (same % as A/D max)
            if not stop_lock:
                slock = state.get("steer_lock")
                if slock == "left":
                    steer_cmd = float(PiRacerDRV8870.STEER_LEFT_MAX)
                elif slock == "right":
                    steer_cmd = float(-PiRacerDRV8870.STEER_RIGHT_MAX)

            state["actual_throttle"] = thr
            state["actual_steer"] = steer_cmd

            # Pause actuator I2C while chirp holds the bus.
            if car is not None and not held:
                # Fine write eps so LINE/COLOR turns are smooth
                prev = state.get("_last_steer_written")
                write_eps = 0.012 if mode in ("line", "color") else 0.04
                if prev is None or abs(steer_cmd - float(prev)) >= write_eps:
                    car.set_steering_percent(steer_cmd)
                    state["_last_steer_written"] = float(steer_cmd)
                # Throttle: skip no-op I2C (constant rewrite @50Hz = motor tick-tick)
                prev_thr = state.get("_last_thr_written")
                thr_eps = 0.03
                thr_changed = (
                    prev_thr is None
                    or abs(float(thr) - float(prev_thr)) >= thr_eps
                    or (abs(thr) < 0.05) != (abs(float(prev_thr)) < 0.05)
                )
                if stop_lock:
                    if thr_changed or prev_thr is None or abs(float(prev_thr)) > 0.01:
                        car.hard_brake()
                        state["_last_thr_written"] = 0.0
                elif thr_changed:
                    car.set_throttle_percent(thr)
                    state["_last_thr_written"] = float(thr)

        now = time.monotonic()
        if not held:
            if now - last_meta > 1.0:
                state["ip"] = local_ip()
                state["hostname"] = socket.gethostname()
                state["ssid"] = current_wifi_ssid()
                state["batt_pct"] = battery_percent()
                last_meta = now
            if now - last_oled > 0.5:
                oled_draw(oled_status_lines())
                last_oled = now
        time.sleep(max(0.0, dt - (time.monotonic() - t0)))



SOUND_CFG_PATH = _APP_DIR / "sound_chirp.json"
HOLD_LOCK = "/tmp/piracer-actuator-hold.lock"
_sound_busy = threading.Lock()


def _sound_defaults() -> dict:
    return {"duty": 0.17, "dither_hz": 250.0, "tuk_s": 0.14, "mode": "dither"}


def load_sound_cfg() -> dict:
    cfg = _sound_defaults()
    try:
        raw = json.loads(SOUND_CFG_PATH.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            cfg.update(raw)
    except Exception:
        pass
    cfg["duty"] = max(0.05, min(0.20, float(cfg.get("duty", 0.17))))
    cfg["dither_hz"] = max(80.0, min(320.0, float(cfg.get("dither_hz", 250.0))))
    cfg["tuk_s"] = max(0.06, min(0.25, float(cfg.get("tuk_s", 0.14))))
    cfg["mode"] = "dither"
    return cfg


def save_sound_cfg(patch: dict) -> dict:
    cfg = load_sound_cfg()
    if "duty" in patch:
        cfg["duty"] = max(0.05, min(0.20, float(patch["duty"])))
    if "dither_hz" in patch:
        cfg["dither_hz"] = max(80.0, min(320.0, float(patch["dither_hz"])))
    if "tuk_s" in patch:
        cfg["tuk_s"] = max(0.06, min(0.25, float(patch["tuk_s"])))
    cfg["mode"] = "dither"
    SOUND_CFG_PATH.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    return cfg


def run_sound_chirp() -> dict:
    if not _sound_busy.acquire(blocking=False):
        return {"ok": False, "error": "busy"}
    try:
        app_dir = str(Path(__file__).resolve().parent)
        if app_dir not in sys.path:
            sys.path.insert(0, app_dir)
        import wifi_connect_chirp as chirp  # type: ignore

        if car is None:
            return {"ok": False, "error": "no car"}
        with open(HOLD_LOCK, "w", encoding="utf-8") as f:
            f.write(f"floor-chirp {os.getpid()}\n")
        time.sleep(0.08)
        with car_lock:
            used = chirp.chirp_pattern(car=car)
        return {"ok": True, **used}
    except Exception as exc:
        logging.exception("sound chirp failed")
        return {"ok": False, "error": str(exc)}
    finally:
        try:
            os.remove(HOLD_LOCK)
        except FileNotFoundError:
            pass
        _sound_busy.release()


def _steer_for_side(side: str) -> float:
    if side == "left":
        return float(PiRacerDRV8870.STEER_LEFT_MAX)
    return float(-PiRacerDRV8870.STEER_RIGHT_MAX)


def _drive_segment(steer: float, thr: float, duration: float) -> None:
    """Set steer, drive thr for duration, hard-brake. Caller holds HOLD_LOCK."""
    assert car is not None
    with car_lock:
        car.set_steering_percent(steer)
    time.sleep(0.12)
    t0 = time.monotonic()
    while time.monotonic() - t0 < duration:
        with car_lock:
            car.set_steering_percent(steer)
            car.set_throttle_percent(thr)
        time.sleep(0.02)
    with car_lock:
        car.hard_brake()


def _turn_pause() -> None:
    time.sleep(TURN_PAUSE_S)


def _star_legs_for_side(start_side: str, thr: float) -> tuple[tuple[str, float], ...]:
    """Одна зірочка = 90°. Старт left: L↑ R↓ L↑ R↓; right: R↑ L↓ R↑ L↓."""
    other = "right" if start_side == "left" else "left"
    return (
        (start_side, thr),
        (other, -thr),
        (start_side, thr),
        (other, -thr),
    )


def _run_star_once(start_side: str, leg_s: float, thr: float) -> float:
    """Одна 90° зірочка. Повертає сумарний час ніжок (без пауз)."""
    total = 0.0
    for i, (leg_side, leg_thr) in enumerate(_star_legs_for_side(start_side, thr)):
        if i > 0:
            _turn_pause()
        _drive_segment(_steer_for_side(leg_side), leg_thr, leg_s)
        total += leg_s
    return total


def run_turn_test(degrees: int, side: str = "left", pattern: str = "arc") -> dict:
    """Розворот зірочкою. Еталон: 1 зірочка = 90° (підтверджено на підлозі).

    180/270/360 = 2/3/4 зірочки підряд. Сторона = з якого боку стартуємо.
    pattern=star — те саме, що ←90° (одна зірочка left).
    Потужність = MAN slider.
    """
    pattern = str(pattern or "arc").strip().lower()
    if pattern not in ("arc", "star"):
        return {"ok": False, "error": "pattern must be arc|star"}
    side = "left" if str(side).lower() not in ("right", "r") else "right"
    if pattern == "star":
        degrees = 90
        side = "left"
    if degrees not in TURN_DEGREES:
        return {"ok": False, "error": f"deg must be one of {TURN_DEGREES}"}
    repeats = max(1, int(degrees // 90))
    if not _sound_busy.acquire(blocking=False):
        return {"ok": False, "error": "busy"}
    try:
        if car is None:
            return {"ok": False, "error": "no car"}
        with car_lock:
            s_per_90 = float(state.get("turn_s_per_90") or TURN_S_PER_90)
            thr = max(0.1, min(1.0, float(state.get("power") or DEFAULT_POWER)))
            state["ai_running"] = False
            state["user_throttle"] = 0.0
            state["user_steer"] = 0.0
            state["brake"] = True
        with open(HOLD_LOCK, "w", encoding="utf-8") as f:
            f.write(f"turn-test starx{repeats} {degrees} {side}\n")
        time.sleep(0.1)
        with car_lock:
            car.hard_brake()

        leg_s = max(0.2, s_per_90 * 0.5)
        total = 0.0
        for n in range(repeats):
            if n > 0:
                _turn_pause()
            total += _run_star_once(side, leg_s, thr)

        with car_lock:
            car.hard_brake()
            time.sleep(0.2)
            car.set_steering_percent(0.0)
            state["brake"] = False
            state["user_throttle"] = 0.0
            state["user_steer"] = 0.0
            state["_last_thr_written"] = 0.0
            state["_last_steer_written"] = 0.0
        return {
            "ok": True,
            "pattern": "star",
            "deg": degrees,
            "side": side,
            "stars": repeats,
            "pivots": repeats * 4,
            "duration_s": round(total, 3),
            "turn_s_per_90": s_per_90,
            "leg_s": leg_s,
            "power": thr,
        }
    except Exception as exc:
        logging.exception("turn test failed")
        return {"ok": False, "error": str(exc)}
    finally:
        try:
            os.remove(HOLD_LOCK)
        except FileNotFoundError:
            pass
        _sound_busy.release()


WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
_ws_clients: set = set()
_ws_clients_lock = threading.Lock()


def _ws_accept_key(key: str) -> str:
    digest = hashlib.sha1((key + WS_GUID).encode("utf-8")).digest()
    return base64.b64encode(digest).decode("ascii")


def _ws_recv_text(rfile) -> str | None:
    hdr = rfile.read(2)
    if not hdr or len(hdr) < 2:
        return None
    b1, b2 = hdr[0], hdr[1]
    opcode = b1 & 0x0F
    masked = (b2 & 0x80) != 0
    length = b2 & 0x7F
    if length == 126:
        ext = rfile.read(2)
        if len(ext) < 2:
            return None
        length = struct.unpack("!H", ext)[0]
    elif length == 127:
        ext = rfile.read(8)
        if len(ext) < 8:
            return None
        length = struct.unpack("!Q", ext)[0]
    mask = rfile.read(4) if masked else b""
    if masked and len(mask) < 4:
        return None
    data = rfile.read(length) if length else b""
    if length and len(data) < length:
        return None
    if masked:
        data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
    if opcode == 0x8:
        return None
    if opcode != 0x1:
        return ""
    return data.decode("utf-8", errors="replace")


def resolve_web_dist() -> Path | None:
    for p in WEB_DIST_CANDIDATES:
        if (p / "index.html").is_file():
            return p
    return None


def _safe_web_file(dist: Path, url_path: str) -> Path | None:
    rel = url_path.lstrip("/")
    if not rel or ".." in rel.split("/"):
        return None
    target = (dist / rel).resolve()
    try:
        target.relative_to(dist.resolve())
    except ValueError:
        return None
    return target


class Handler(server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/ws":
            self._handle_websocket()
            return

        if path.startswith("/cmd"):
            qs = parse_qs(parsed.query)
            raw = (qs.get("c") or ["t=0;s=0"])[0]
            msg = apply_cmd(raw)
            body = msg.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return

        if path == "/sound":
            body = json.dumps(load_sound_cfg()).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return

        if path == "/settings":
            body = json.dumps(settings_payload()).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return

        if path == "/status":
            with car_lock:
                payload = {
                    "ip": state.get("ip"),
                    "ssid": state.get("ssid"),
                    "batt_pct": state.get("batt_pct"),
                    "mode": state.get("mode"),
                    "power": state.get("power"),
                    "ai_running": bool(state.get("ai_running")),
                    "cam": _cam_public_unlocked(),
                    "brake": bool(state.get("brake")),
                    "line_ok": bool(state.get("line_ok")),
                    "line_seen": bool(state.get("line_seen")),
                    "line_err": state.get("line_err"),
                    "line_curve": state.get("line_curve"),
                    "line_angle": state.get("line_angle"),
                    "line_box": state.get("line_box"),
                    "color_ok": bool(state.get("color_ok")),
                    "color_seen": bool(state.get("color_seen")),
                    "color_area": state.get("color_area"),
                    "color_err": state.get("color_err"),
                    "color_box": state.get("color_box"),
                    "color_phase": state.get("color_phase"),
                    "search_side": state.get("search_side"),
                    "color": dict(state.get("color") or color_follow.default_color_cfg()),
                    "line": dict(state.get("line") or line_follow.default_line_cfg()),
                    "vision_hz": state.get("vision_hz"),
                    "t": state.get("actual_throttle"),
                    "s": state.get("actual_steer"),
                    "steer_lock": state.get("steer_lock"),
                }
            body = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return

        if path == "/stream.mjpg":
            self.send_response(200)
            self.send_header("Age", "0")
            self.send_header("Cache-Control", "no-cache, private")
            self.send_header("Pragma", "no-cache")
            self.send_header(
                "Content-Type", "multipart/x-mixed-replace; boundary=FRAME"
            )
            self.end_headers()
            try:
                while True:
                    with output.condition:
                        output.condition.wait(timeout=1.0)
                        frame = output.frame
                    if not frame:
                        continue
                    self.wfile.write(b"--FRAME\r\n")
                    self.send_header("Content-Type", "image/jpeg")
                    self.send_header("Content-Length", str(len(frame)))
                    self.end_headers()
                    self.wfile.write(frame)
                    self.wfile.write(b"\r\n")
            except (BrokenPipeError, ConnectionResetError):
                return

        dist = resolve_web_dist()
        if dist is not None:
            if path in ("/", "/index.html"):
                target = dist / "index.html"
            else:
                target = _safe_web_file(dist, path)
            if target is not None and target.is_file():
                body = target.read_bytes()
                ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
                if target.name.endswith(".js"):
                    ctype = "text/javascript"
                elif target.name.endswith(".css"):
                    ctype = "text/css"
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
                return

        if path in ("/", "/index.html"):
            body = PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return

        self.send_error(404)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            payload = {}
        if parsed.path == "/settings":
            out = apply_settings_patch(payload if isinstance(payload, dict) else {})
            body = json.dumps(out).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/sound":
            out = save_sound_cfg(payload if isinstance(payload, dict) else {})
            body = json.dumps(out).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/sound/test":
            if isinstance(payload, dict) and payload:
                save_sound_cfg(payload)
            out = run_sound_chirp()
            body = json.dumps(out).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/turn/test":
            deg = 90
            side = "left"
            pattern = "arc"
            if isinstance(payload, dict):
                try:
                    deg = int(payload.get("deg", 90))
                except Exception:
                    deg = 90
                side = str(payload.get("side", "left"))
                pattern = str(payload.get("pattern", "arc"))
            out = run_turn_test(deg, side, pattern)
            body = json.dumps(out).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_error(404)

    def _handle_websocket(self) -> None:
        if self.headers.get("Upgrade", "").lower() != "websocket":
            self.send_error(400, "Expected WebSocket upgrade")
            return
        key = self.headers.get("Sec-WebSocket-Key")
        if not key:
            self.send_error(400, "Missing Sec-WebSocket-Key")
            return
        accept = _ws_accept_key(key)
        self.send_response(101, "Switching Protocols")
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept)
        self.end_headers()
        with _ws_clients_lock:
            _ws_clients.add(self.wfile)
        try:
            while True:
                msg = _ws_recv_text(self.rfile)
                if msg is None:
                    break
                if not msg:
                    continue
                text = msg.strip()
                if text.startswith("{"):
                    try:
                        payload = json.loads(text)
                    except Exception:
                        continue
                    if isinstance(payload, dict) and (
                        payload.get("type") == "settings"
                        or "mode" in payload
                        or "power" in payload
                        or "cam" in payload
                        or "color" in payload
                        or "line" in payload
                        or "ai_running" in payload
                    ):
                        apply_settings_patch(payload)
                    continue
                apply_cmd(text)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            with _ws_clients_lock:
                _ws_clients.discard(self.wfile)
                alone = len(_ws_clients) == 0
            if alone:
                apply_cmd("t=0;s=0;b=1")

    def log_message(self, fmt: str, *args) -> None:
        msg = fmt % args
        if " /status " in msg or " /stream.mjpg " in msg:
            return
        logging.info("%s - %s", self.client_address[0], msg)


class ThreadingServer(socketserver.ThreadingMixIn, server.HTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def main() -> None:
    global car, oled, battery
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    state["ip"] = local_ip()

    i2c = busio.I2C(SCL, SDA)
    oled = SSD1306_I2C(128, 32, i2c, addr=0x3C)
    oled_blank()
    try:
        battery = INA219(i2c, addr=0x41)
    except Exception as e:
        logging.warning("INA219 unavailable: %s", e)
        battery = None
    state["hostname"] = socket.gethostname()
    state["ssid"] = current_wifi_ssid()
    state["batt_pct"] = battery_percent()

    car = PiRacerDRV8870()
    load_drive_settings()
    boot_self_test(car)

    state["ip"] = local_ip()
    state["ssid"] = current_wifi_ssid()
    state["batt_pct"] = battery_percent()
    oled_draw(oled_status_lines())

    global picam2_ref
    cam0 = dict(state.get("cam") or _default_cam())
    picam2 = Picamera2()
    picam2_ref = picam2
    cfg = picam2.create_video_configuration(
        main={"size": (int(cam0["w"]), int(cam0["h"])), "format": "BGR888"},
        controls={"FrameRate": float(cam0["fps"])},
        buffer_count=2,
        transform=Transform(hflip=True, vflip=True),
    )
    picam2.configure(cfg)
    picam2.start()
    try:
        _apply_cam_controls(picam2, cam0)
    except Exception:
        logging.exception("initial cam controls failed")

    stop_evt = threading.Event()
    threading.Thread(target=camera_loop, args=(picam2, stop_evt), daemon=True).start()
    threading.Thread(target=vision_loop, args=(stop_evt,), daemon=True).start()
    threading.Thread(target=control_loop, args=(stop_evt,), daemon=True).start()

    logging.info(
        "floor app http://%s:%s/ cam=%sx%s@%s zoom=%.1f q=%s mode=%s",
        state["ip"],
        PORT,
        cam0["w"],
        cam0["h"],
        cam0["fps"],
        cam0["zoom"],
        cam0["quality"],
        state["mode"],
    )
    try:
        with ThreadingServer((HOST, PORT), Handler) as httpd:
            httpd.serve_forever()
    finally:
        stop_evt.set()
        try:
            car.stop()
        except Exception:
            pass
        try:
            picam2.stop()
        except Exception:
            pass


if __name__ == "__main__":
    main()
