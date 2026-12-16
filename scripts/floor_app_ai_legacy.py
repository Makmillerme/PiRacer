#!/usr/bin/env python3
"""PiRacer floor control: OLED + MJPEG + browser WASD on one port."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import mimetypes
import os
import socket
import struct
import subprocess
import socketserver
import sys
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
from picamera2.encoders import JpegEncoder
from picamera2.outputs import FileOutput
import busio

import cv2
import numpy as np

from piracer_drv8870 import PiRacerDRV8870
import come_to_me
import vision_geometry as vgeo

HOST = "0.0.0.0"
PORT = 8088
# Capture moderate res (FOV kept); stream is further downscaled for latency.
WIDTH = 960
HEIGHT = 540
FPS = 18
COME_HZ = 8
# Pilot stream: nicer JPEG; AI never uses this size.
STREAM_W = 640
STREAM_H = 360
STREAM_JPEG_Q = 68
# Vision: tiny grayscale grid only (professional split: preview ≠ analyse).
VISION_PROC_W = 240
VISION_PROC_H = 135
# Ground-plane clamp is 8cm — treat that band as floor noise unless blob is tall.
MIN_TRUST_CM = 14.0
RETREAT_THROTTLE = -0.85  # strong reverse — weak PWM only buzzes, no roll
SAFE_CLEAR_FACTOR = 1.35  # soft target; exit retreat on yellow+
HARD_BRAKE_S = 0.25  # brief lock, then reverse until yellow
RETREAT_MAX_S = 3.5  # safety cap — primary exit is live yellow/green
RETREAT_COOLDOWN_S = 1.2  # pause after leaving red
DANGER_MEMORY_S = 6.0  # soft hold while rolling
ROAM_THROTTLE = 0.52  # cruise speed in auto room mode
ROAM_TURN = 0.70  # steer away after reverse
ROAM_TURN_S = 0.85

DEFAULT_POWER = 0.90
DEFAULT_STOP_CM = 35
AI_HZ = 12  # lighter vision grid → can run a bit faster

# No soft-start: throttle snaps to target. Space / release → hard cut.
CONTROL_HZ = 50

PAGE = """<!doctype html>
<html>
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no, viewport-fit=cover"/>
<meta name="apple-mobile-web-app-capable" content="yes"/>
<meta name="mobile-web-app-capable" content="yes"/>
<title>PiRacer</title>
<style>
  *{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
  html,body{margin:0;height:100%;background:#000;color:#fff;font-family:system-ui,sans-serif;overflow:hidden;user-select:none;-webkit-user-select:none}
  #stage{position:fixed;inset:0}
  #v{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;background:#000;pointer-events:none}
  #hud{position:absolute;left:0;right:0;top:0;padding:calc(8px + env(safe-area-inset-top)) 12px 0;display:flex;justify-content:space-between;align-items:flex-start;gap:8px;pointer-events:none;z-index:2}
  #hud h1{margin:0;font-size:14px;font-weight:600;text-shadow:0 1px 3px #000}
  #netinfo{font-size:12px;line-height:1.35;opacity:.95;text-shadow:0 1px 3px #000;text-align:right;max-width:70%}
  #status{position:absolute;left:12px;top:calc(48px + env(safe-area-inset-top));z-index:4;font-size:12px;opacity:.85;text-shadow:0 1px 3px #000;pointer-events:none}
  #live{position:absolute;left:12px;top:calc(28px + env(safe-area-inset-top));z-index:4;font-size:12px;font-weight:700;text-shadow:0 1px 3px #000;pointer-events:none}
  #topbar{
    position:absolute;left:50%;top:calc(40px + env(safe-area-inset-top));transform:translateX(-50%);
    z-index:4;display:flex;flex-direction:column;align-items:center;gap:8px;pointer-events:auto;
    width:min(320px,86vw);touch-action:auto
  }
  #power-wrap,#mode-wrap,#dist-wrap,#sound-wrap,#sound-panel{
    width:100%;display:flex;align-items:center;gap:10px;
    background:rgba(12,14,18,.55);border:1px solid rgba(255,255,255,.25);border-radius:14px;
    padding:8px 12px;backdrop-filter:blur(6px)
  }
  #sound-panel{flex-direction:column;align-items:stretch;gap:8px;display:none}
  #sound-panel.open{display:flex}
  #power-wrap label,#mode-wrap span,#dist-wrap label,#sound-wrap span,
  #sound-panel label{font-size:13px;font-weight:700;min-width:52px}
  #pwr,#dst,#snd-vol,#snd-hz{flex:1;touch-action:pan-y}
  #pwr-val,#dst-val,#snd-vol-val,#snd-hz-val{font-size:13px;font-weight:700;min-width:44px;text-align:right}
  #ai,#snd-toggle,#snd-test{
    flex:1;height:40px;border-radius:10px;border:2px solid rgba(255,255,255,.35);
    background:rgba(20,24,32,.55);color:#fff;font-size:14px;font-weight:700
  }
  #ai.on,#snd-toggle.on{background:rgba(46,125,50,.85);border-color:#81c784}
  #snd-test{background:rgba(43,108,176,.75);border-color:#63b3ed}
  #sound-row{width:100%;display:flex;align-items:center;gap:10px}
  .pad{position:absolute;bottom:calc(18px + env(safe-area-inset-bottom));z-index:3;display:flex;gap:14px;touch-action:none}
  .pad-left{left:calc(14px + env(safe-area-inset-left));flex-direction:row;align-items:center}
  .pad-right{right:calc(14px + env(safe-area-inset-right));flex-direction:column;align-items:center}
  .btn{
    width:76px;height:76px;border-radius:18px;border:2px solid rgba(255,255,255,.35);
    background:rgba(20,24,32,.55);backdrop-filter:blur(6px);
    color:#fff;font-size:28px;font-weight:700;display:flex;align-items:center;justify-content:center;
    box-shadow:0 6px 18px rgba(0,0,0,.35);touch-action:none
  }
  .btn.on{background:rgba(43,108,176,.85);border-color:#63b3ed;transform:scale(.96)}
  #stop{
    position:absolute;left:50%;bottom:calc(22px + env(safe-area-inset-bottom));
    transform:translateX(-50%);z-index:3;min-width:96px;height:48px;border-radius:14px;
    border:2px solid rgba(255,120,120,.55);background:rgba(120,20,20,.55);
    color:#fff;font-size:14px;font-weight:700;padding:0 16px;touch-action:none
  }
  #stop.on{background:rgba(180,40,40,.9)}
  @media (min-width:700px){
    .btn{width:88px;height:88px;font-size:32px}
  }
</style>
</head>
<body>
<div id="stage">
  <img id="v" src="/stream.mjpg" alt="camera"/>
  <div id="hud">
    <h1>PiRacer</h1>
    <div id="netinfo">BAT --%<br/>IP …<br/>WiFi …</div>
    </div>
  <div id="live">t=0 s=0</div>
  <div id="status">connecting…</div>
  <div id="topbar">
    <div id="power-wrap">
      <label for="pwr">PWR</label>
      <input id="pwr" type="range" min="10" max="100" step="10" value="90"/>
      <div id="pwr-val">90%</div>
  </div>
    <div id="dist-wrap">
      <label for="dst">STOP</label>
      <input id="dst" type="range" min="20" max="60" step="5" value="35"/>
      <div id="dst-val">35cm</div>
    </div>
    <div id="mode-wrap">
      <span>MODE</span>
      <button type="button" id="ai" class="on">ШІ ON</button>
    </div>
    <div id="sound-wrap">
      <span>SND</span>
      <button type="button" id="snd-toggle">ЗВУК</button>
      <button type="button" id="snd-test">ТЕСТ</button>
    </div>
    <div id="sound-panel">
      <div class="sound-row" id="sound-row">
        <label for="snd-vol">VOL</label>
        <input id="snd-vol" type="range" min="1" max="100" step="1" value="70"/>
        <div id="snd-vol-val">70</div>
      </div>
      <div class="sound-row" style="width:100%;display:flex;align-items:center;gap:10px">
        <label for="snd-hz">HZ</label>
        <input id="snd-hz" type="range" min="80" max="320" step="10" value="250"/>
        <div id="snd-hz-val">250</div>
      </div>
    </div>
  </div>
  <div class="pad pad-left">
    <button type="button" class="btn" id="k-a" data-key="a">A</button>
    <button type="button" class="btn" id="k-d" data-key="d">D</button>
  </div>
  <div class="pad pad-right">
    <button type="button" class="btn" id="k-w" data-key="w">W</button>
    <button type="button" class="btn" id="k-s" data-key="s">S</button>
  </div>
  <button type="button" id="stop" data-key="x">STOP</button>
</div>
<script>
const pressed = new Set();
const map = {KeyW:'w', KeyA:'a', KeyS:'s', KeyD:'d', Space:'x'};
const idByKey = {w:'k-w', a:'k-a', s:'k-s', d:'k-d', x:'stop'};
let ws = null;
let lastCmd = '';
let power = 90;
let stopCm = 35;
let mode = 'ai';

function setOn(key, on){
  const id = idByKey[key];
  if(id) document.getElementById(id).classList.toggle('on', on);
}

function status(t){ document.getElementById('status').textContent = t; }

function driveCmd(t, s, hardStop){
  let cmd = 't='+t+';s='+s+';p='+power+';m='+mode+';d='+stopCm;
  if(hardStop) cmd += ';b=1';
  return cmd;
}

function send(cmd, force){
  if(!force && cmd === lastCmd) return;
  lastCmd = cmd;
  if(ws && ws.readyState === 1){
    ws.send(cmd);
    return;
  }
  fetch('/cmd?c='+encodeURIComponent(cmd), {cache:'no-store', keepalive:true}).catch(()=>{});
}

function connectWs(){
  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
  try{
    ws = new WebSocket(proto + '//' + location.host + '/ws');
  }catch(e){
    status('ws fail');
    setTimeout(connectWs, 800);
    return;
  }
  ws.onopen = ()=>{ status('ws ok'); send(lastCmd || driveCmd(0,0,false)); };
  ws.onclose = ()=>{ status('ws reconnect…'); setTimeout(connectWs, 400); };
  ws.onerror = ()=>{ try{ ws.close(); }catch(e){} };
  ws.onmessage = (ev)=>{ if(typeof ev.data === 'string' && ev.data) status(ev.data); };
}

function sync(force){
  let t = 0, s = 0;
  let hardStop = false;
  if(pressed.has('w')) t = 1;
  if(pressed.has('s')) t = -1;
  if(pressed.has('a')) s = 1;
  if(pressed.has('d')) s = -1;
  if(pressed.has('x')){ t=0; s=0; hardStop = true; }
  const live = document.getElementById('live');
  if(live) live.textContent = 't='+t+' s='+s+(hardStop?' STOP':'');
  send(driveCmd(t,s,hardStop), !!force);
}
// Keep streaming commands while held — fights dropped mobile pointer ends
setInterval(()=>{ if(pressed.size) sync(true); }, 80);

function down(key){
  if(!key || pressed.has(key)) return;
  pressed.add(key);
  setOn(key, true);
  sync();
}

function up(key){
  if(!key) return;
  pressed.delete(key);
  setOn(key, false);
  if(key==='x'){
    pressed.clear();
    Object.keys(idByKey).forEach(k=>setOn(k,false));
  }
  sync();
}

function stopAll(){
  pressed.clear();
  Object.keys(idByKey).forEach(k=>setOn(k,false));
  lastCmd = '';
  send(driveCmd(0,0,true));
}

function setAi(on){
  mode = on ? 'ai' : 'manual';
  const b = document.getElementById('ai');
  b.classList.toggle('on', on);
  b.textContent = on ? 'ШІ ON' : 'ШІ OFF';
  sync();
}

document.getElementById('pwr').addEventListener('input', (e)=>{
  power = Math.round(Number(e.target.value) / 10) * 10;
  power = Math.max(10, Math.min(100, power));
  e.target.value = String(power);
  document.getElementById('pwr-val').textContent = power + '%';
  sync();
});
document.getElementById('dst').addEventListener('input', (e)=>{
  stopCm = Math.round(Number(e.target.value) / 5) * 5;
  stopCm = Math.max(20, Math.min(60, stopCm));
  e.target.value = String(stopCm);
  document.getElementById('dst-val').textContent = stopCm + 'cm';
  sync();
});
document.getElementById('ai').addEventListener('click', ()=> setAi(mode !== 'ai'));

let soundVol = 70;
let soundHz = 250;
function volToDuty(v){
  // UI 1..100 → duty 0.05..0.20 (hard speaker ceiling, no wheel roll)
  const t = Math.max(1, Math.min(100, Number(v))) / 100;
  return 0.05 + t * (0.20 - 0.05);
}
async function loadSound(){
  try{
    const r = await fetch('/sound', {cache:'no-store'});
    const j = await r.json();
    if(j.duty != null){
      soundVol = Math.round(((Number(j.duty) - 0.05) / (0.20 - 0.05)) * 100);
      soundVol = Math.max(1, Math.min(100, soundVol));
    }
    if(j.dither_hz != null) soundHz = Math.round(Number(j.dither_hz) / 10) * 10;
    document.getElementById('snd-vol').value = String(soundVol);
    document.getElementById('snd-vol-val').textContent = String(soundVol);
    document.getElementById('snd-hz').value = String(soundHz);
    document.getElementById('snd-hz-val').textContent = String(soundHz);
  }catch(e){}
}
async function saveSound(){
  const duty = volToDuty(soundVol);
  try{
    await fetch('/sound', {
      method:'POST',
      headers:{'Content-Type':'application/json'},
      body: JSON.stringify({duty:duty, dither_hz:soundHz})
    });
  }catch(e){}
}
document.getElementById('snd-toggle').addEventListener('click', ()=>{
  const p = document.getElementById('sound-panel');
  const b = document.getElementById('snd-toggle');
  const open = !p.classList.contains('open');
  p.classList.toggle('open', open);
  b.classList.toggle('on', open);
});
document.getElementById('snd-vol').addEventListener('input', (e)=>{
  soundVol = Math.max(1, Math.min(100, Number(e.target.value)|0));
  document.getElementById('snd-vol-val').textContent = String(soundVol);
});
document.getElementById('snd-vol').addEventListener('change', ()=> saveSound());
document.getElementById('snd-hz').addEventListener('input', (e)=>{
  soundHz = Math.round(Number(e.target.value) / 10) * 10;
  soundHz = Math.max(80, Math.min(320, soundHz));
  e.target.value = String(soundHz);
  document.getElementById('snd-hz-val').textContent = String(soundHz);
});
document.getElementById('snd-hz').addEventListener('change', ()=> saveSound());
document.getElementById('snd-test').addEventListener('click', async ()=>{
  await saveSound();
  status('sound…');
  try{
    const r = await fetch('/sound/test', {method:'POST', cache:'no-store'});
    const j = await r.json();
    status(j.ok ? ('sound OK '+Math.round((j.duty||0)*100)+'% '+Math.round(j.dither_hz||0)+'Hz') : ('sound FAIL '+(j.error||'')));
  }catch(e){ status('sound FAIL'); }
});
loadSound();

window.addEventListener('keydown', (e)=>{
  if(e.code === 'KeyQ'){ e.preventDefault(); setAi(mode !== 'ai'); return; }
  const c = map[e.code];
  if(!c) return;
  e.preventDefault();
  down(c);
});
window.addEventListener('keyup', (e)=>{
  const c = map[e.code];
  if(!c) return;
  e.preventDefault();
  up(c);
});
window.addEventListener('blur', stopAll);
document.addEventListener('visibilitychange', ()=>{ if(document.hidden) stopAll(); });

document.querySelectorAll('[data-key]').forEach((el)=>{
  const key = el.getAttribute('data-key');
  const start = (e)=>{
    e.preventDefault();
    e.stopPropagation();
    try{ el.setPointerCapture(e.pointerId); }catch(err){}
    down(key);
    sync(true);
  };
  // Do NOT end on lostpointercapture/pointerleave — mobile kills A/D that way.
  const end = (e)=>{
    e.preventDefault();
    up(key);
    sync(true);
  };
  el.addEventListener('pointerdown', start);
  el.addEventListener('touchstart', start, {passive:false});
  el.addEventListener('pointerup', end);
  el.addEventListener('touchend', end, {passive:false});
  el.addEventListener('pointercancel', end);
  el.addEventListener('touchcancel', end, {passive:false});
  el.addEventListener('contextmenu', (e)=>e.preventDefault());
});

async function pollStatus(){
  try{
    const r = await fetch('/status', {cache:'no-store'});
    const j = await r.json();
    const batt = (j.batt_pct != null) ? ('BAT ' + j.batt_pct + '%') : 'BAT --%';
    const ip = j.ip || '…';
    const ssid = j.ssid || '…';
    const net = document.getElementById('netinfo');
    if(net) net.innerHTML = batt + '<br/>' + ip + '<br/>WiFi ' + ssid;
    const bits = [];
    bits.push(j.mode === 'roam' ? 'AUTO' : (j.mode === 'ai' ? 'ШІ' : 'MAN'));
    bits.push((Math.round((j.power||0)*100)) + '%');
    if(j.stop_cm) bits.push('stop ' + j.stop_cm + 'cm');
    if(j.obstacle) bits.push('ГАЛЬМО ~' + (j.est_cm != null ? Math.round(j.est_cm)+'cm' : '?'));
    else if(j.est_cm != null) bits.push('~' + Math.round(j.est_cm) + 'cm');
    status(bits.join(' · '));
  }catch(e){}
}
setInterval(pollStatus, 1500);
pollStatus();

connectWs();
send(driveCmd(0,0,false));
</script>
</body>
</html>
"""


class StreamingOutput(io.BufferedIOBase):
    def __init__(self) -> None:
        self.frame = None  # raw camera jpeg (AI / encode source)
        self.view_frame = None  # annotated jpeg for /stream.mjpg
        self.condition = Condition()

    def write(self, buf: bytes) -> int:  # type: ignore[override]
        with self.condition:
            self.frame = buf
            if self.view_frame is None:
                self.view_frame = buf
            self.condition.notify_all()
        return len(buf)

    def set_view(self, jpeg: bytes) -> None:
        with self.condition:
            self.view_frame = jpeg
            self.condition.notify_all()



output = StreamingOutput()
car_lock = threading.Lock()
car: PiRacerDRV8870 | None = None
oled = None
battery = None

# target = from browser; actual = output to hardware
state = {
    "ip": "?",
    "hostname": "piracer",
    "ssid": "?",
    "batt_pct": None,
    "target_throttle": 0.0,
    "target_steer": 0.0,
    "actual_throttle": 0.0,
    "actual_steer": 0.0,
    "estop": False,
    "power": DEFAULT_POWER,
    "mode": "ai",  # auto AI safety on; UI can switch to manual
    "stop_cm": DEFAULT_STOP_CM,
    "obstacle": False,
    "obstacle_score": 0.0,
    "est_cm": None,
    "brake": False,  # STOP button lock only (continuous hard_brake)
    "ai_block": False,  # forward blocked by camera; steer still allowed
    "user_throttle": 0.0,
    "user_steer": 0.0,
    "ai_relearn": False,
    "danger_level": "green",  # green|yellow|red from object distance vs stop_cm
    "retreat": False,  # auto reverse after red hard-stop
    "retreat_until_cm": None,
    "retreat_until_t": 0.0,  # monotonic deadline (max reverse time)
    "retreat_cooldown_until": 0.0,  # no re-trigger until this time
    "hard_brake_until": 0.0,  # monotonic deadline for short-brake dwell
    "danger_mem_cm": None,  # last known obstacle distance while parked
    "danger_mem_until": 0.0,
    "parked_red": False,  # latched after red approach; clears only on reverse
    "parked_red_cm": None,
    "roam_phase": "idle",  # idle|cruise|turn
    "roam_until": 0.0,
    "roam_steer": 0.0,
    "obj_side": 0.0,  # +right of nearest corridor object
    # Come-to-me (Wi-Fi RSSI toward AP / phone hotspot). Session = who called.
    "come": {
        "active": False,
        "session_id": None,
        "phase": "idle",
        "rssi": None,
        "ssid": None,
        "toward_phone": False,
        "note": "",
        "saved_mode": None,
    },
    # Last vision overlay boxes: list of {x,y,w,h,label,color}
    "vision_boxes": [],
}

# 3S Li-ion pack approx empty/full for % estimate
BATT_V_EMPTY = 9.6
BATT_V_FULL = 12.6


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
    try:
        out = subprocess.check_output(
            ["nmcli", "-t", "-f", "ACTIVE,SSID", "dev", "wifi"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=3,
        )
        for line in out.splitlines():
            if line.startswith("yes:"):
                return (line.split(":", 1)[1] or "?")[:21]
    except Exception:
        pass
    return "?"


def oled_status_lines() -> list[str]:
    ssid = state.get("ssid") or "?"
    ip = state.get("ip") or "?"
    pct = state.get("batt_pct")
    batt = f"BAT {pct}%" if pct is not None else "BAT --%"
    return [f"WiFi {ssid}"[:21], f"{ip}:{PORT}"[:21], batt[:21]]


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



def oled_blank() -> None:
    global oled
    if oled is None:
        return
    image = Image.new("1", (oled.width, oled.height), 0)
    oled.image(image)
    oled.show()


def boot_self_test(vehicle: PiRacerDRV8870) -> None:
    # Power-on motor + servo check before OLED status / HTTP.
    logging.info("boot self-test: motors forward/back")
    vehicle.set_steering_percent(0.0)
    vehicle.set_throttle_percent(0.35)
    time.sleep(0.65)
    vehicle.coast()
    time.sleep(0.25)
    vehicle.set_throttle_percent(-0.35)
    time.sleep(0.65)
    vehicle.coast()
    time.sleep(0.25)
    logging.info("boot self-test: servo sweep")
    for s in (0.0, 1.0, -1.0, 1.0, -1.0, 0.0):
        vehicle.set_steering_percent(s)
        time.sleep(0.45)
    vehicle.set_steering_percent(0.0)
    vehicle.coast()
    logging.info("boot self-test: done")
    # After motors/servo check: if Wi-Fi already up, play connect chirp once.
    # (NM dispatcher often fires before floor_app is ready.)
    try:
        ssid = current_wifi_ssid()
        if ssid:
            logging.info("boot self-test: wifi chirp ssid=%s", ssid)
            app_dir = str(Path(__file__).resolve().parent)
            if app_dir not in sys.path:
                sys.path.insert(0, app_dir)
            import wifi_connect_chirp as chirp  # type: ignore

            chirp.chirp_pattern(car=vehicle)
            logging.info("boot self-test: wifi chirp OK")
        else:
            logging.info("boot self-test: no wifi yet, skip chirp")
    except Exception as exc:
        logging.warning("boot self-test: wifi chirp failed: %s", exc)


def _approach(current: float, target: float, rate: float, dt: float) -> float:
    if current < target:
        return min(target, current + rate * dt)
    if current > target:
        return max(target, current - rate * dt)
    return target


def parse_drive_cmd(
    raw: str,
) -> tuple[float, float, float | None, str | None, float | None, bool]:
    thr = 0.0
    st = 0.0
    power: float | None = None
    mode: str | None = None
    stop_cm: float | None = None
    hard_stop = False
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
        elif part.startswith("p="):
            try:
                pct = float(part[2:])
                if pct > 1.0:
                    pct = pct / 100.0
                pct = round(pct * 10) / 10.0
                power = max(0.1, min(1.0, pct))
            except ValueError:
                power = None
        elif part.startswith("m="):
            m = part[2:].strip().lower()
            if m in ("ai", "manual", "roam"):
                mode = m
        elif part.startswith("d="):
            try:
                cm = float(part[2:])
                cm = round(cm / 5.0) * 5.0
                stop_cm = max(20.0, min(60.0, cm))
            except ValueError:
                stop_cm = None
        elif part.startswith("b="):
            hard_stop = part[2:].strip() in ("1", "true", "yes")
    return thr, st, power, mode, stop_cm, hard_stop


def static_danger_cm(
    gray_full: np.ndarray,
    danger_rect: tuple[int, int, int, int],
    stop_cm: float,
) -> float | None:
    """Still-scene range in danger sector (works without motion).

    Looks for *vertical structure* (legs/walls) vs carpet texture — not global
    brightness. Returns cm or None if danger looks like open floor.
    """
    fh, fw = gray_full.shape[:2]
    dx, dy, dw, dh = danger_rect
    dx = max(0, min(int(dx), fw - 2))
    dy = max(0, min(int(dy), fh - 2))
    dw = max(4, min(int(dw), fw - dx))
    dh = max(4, min(int(dh), fh - dy))
    roi = gray_full[dy : dy + dh, dx : dx + dw]
    if roi.size < 80:
        return None

    fy0, fy1 = int(fh * 0.86), int(fh * 0.98)
    fx0, fx1 = int(fw * 0.32), int(fw * 0.68)
    floor = gray_full[fy0:fy1, fx0:fx1]
    if floor.size < 40:
        return None

    sobelx = cv2.Sobel(roi, cv2.CV_32F, 1, 0, ksize=3)
    sobelx_f = cv2.Sobel(floor, cv2.CV_32F, 1, 0, ksize=3)
    vx = float(np.mean(np.abs(sobelx)))
    vx_f = float(np.mean(np.abs(sobelx_f)))
    # Carpet usually has similar micro-edges; legs/walls spike vertical edges.
    if vx < 9.0 or vx < vx_f * 1.25:
        return None

    # Bottom of strongest vertical column ≈ contact with ground.
    col = np.mean(np.abs(sobelx), axis=0)
    if col.size < 3:
        return None
    ci = int(np.argmax(col))
    col_peak = float(col[ci])
    if col_peak < 12.0:
        return None
    # Row where this column is strongest near bottom third of ROI.
    col_vec = np.abs(sobelx[:, ci])
    third = max(1, (2 * len(col_vec)) // 3)
    local = col_vec[third:]
    if local.size == 0:
        return None
    ri = third + int(np.argmax(local))
    v_contact = float(dy + ri)
    gp = vgeo.pixel_to_ground(float(dx + ci), v_contact, fw, fh)
    if gp is None:
        return None
    cm = float(gp.z * 100.0)
    if cm < MIN_TRUST_CM:
        return None
    return float(min(cm, float(stop_cm) * 1.8))


def detect_obstacle(
    jpeg: bytes,
    stop_cm: float,
    bg: np.ndarray | None,
    freeze_bg: bool,
) -> tuple[bool, float, float, np.ndarray | None, list[dict], str]:
    """Decode once then analyse (prefer detect_obstacle_bgr from ai_loop)."""
    arr = np.frombuffer(jpeg, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        return False, 0.0, 999.0, bg, [], "green"
    return detect_obstacle_bgr(img, stop_cm, bg, freeze_bg)


def detect_obstacle_bgr(
    img: np.ndarray,
    stop_cm: float,
    bg: np.ndarray | None,
    freeze_bg: bool,
) -> tuple[bool, float, float, np.ndarray | None, list[dict], str]:
    """Object capture only — gabarit corridor + bbox distances (no danger rect).

    ``hit`` = object in driving corridor with object-est_cm <= stop_cm.
    ``level`` = green/yellow/red from nearest *corridor* object distance.
    """
    fh, fw = img.shape[:2]
    gray_full = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    y0, y1 = int(fh * 0.02), int(fh * 0.98)
    x0, x1 = int(fw * 0.02), int(fw * 0.98)
    roi_g = gray_full[y0:y1, x0:x1]
    gray = cv2.resize(
        roi_g, (VISION_PROC_W, VISION_PROC_H), interpolation=cv2.INTER_AREA
    ).astype(np.float32)
    sx = (x1 - x0) / float(VISION_PROC_W)
    sy = (y1 - y0) / float(VISION_PROC_H)
    scan = vgeo.corridor_scan_rect(fw, fh)

    boxes: list[dict] = [
        {
            "poly": vgeo.corridor_polygon(fw, fh),
            "label": f"car {int(vgeo.CAR_WIDTH_M*100)}cm",
            "color": (0, 220, 0),
            "kind": "corridor",
        },
    ]

    if bg is None or bg.shape != gray.shape:
        return False, 0.0, 999.0, gray.copy(), boxes, "green"

    delta = np.abs(gray - bg)
    mad = float(np.mean(delta))
    change_frac = float(np.mean(delta > 22.0))
    patch = cv2.resize(delta, (32, 18), interpolation=cv2.INTER_AREA)
    peak = float(np.percentile(patch, 90))
    score = float(
        max(
            0.0,
            min(
                1.0,
                0.55 * change_frac
                + 0.25 * (mad / 45.0)
                + 0.20 * (peak / 120.0),
            ),
        )
    )
    tile = cv2.resize(delta, (8, 5), interpolation=cv2.INTER_AREA)
    t_mean = float(np.mean(tile))
    t_std = float(np.std(tile))
    ego_motion = bool(
        change_frac >= 0.42
        and mad >= 32.0
        and t_mean > 18.0
        and t_std < max(6.0, 0.40 * t_mean)
    )

    mask = (delta > 22.0).astype(np.uint8) * 255
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    min_area = max(40.0, 0.004 * VISION_PROC_W * VISION_PROC_H)
    max_area = 0.45 * VISION_PROC_W * VISION_PROC_H
    tracked: list[tuple[float, dict]] = []
    nearest_cm = 999.0
    nearest_side = 0.0  # +right for roam steering away
    any_hit = False
    motion_ok = (not ego_motion) and (
        change_frac >= 0.028 or (peak >= 28.0 and mad >= 8.0)
    )

    for cnt in contours:
        area = float(cv2.contourArea(cnt))
        if area < min_area or area > max_area:
            continue
        bx, by, bw, bh = cv2.boundingRect(cnt)
        fx = int(x0 + bx * sx)
        fy = int(y0 + by * sy)
        fbw = max(2, int(bw * sx))
        fbh = max(2, int(bh * sy))
        if fy + fbh > int(fh * 0.62) and fbh < int(fh * 0.08):
            continue
        if fy > int(fh * 0.58) and fbw > int(fw * 0.45) and fbh < int(fh * 0.12):
            continue
        if ego_motion and fbw > int(fw * 0.40) and fbh < int(fh * 0.18):
            continue
        metric = vgeo.obstacle_from_bbox(
            fx, fy, fbw, fbh, fw, fh, stop_cm=float(stop_cm)
        )
        if metric is None:
            continue
        est_cm = float(metric.est_cm)
        width_cm = int(metric.width_m * 100)
        tall_enough = fbh >= int(fh * 0.10)
        if est_cm < MIN_TRUST_CM and not tall_enough:
            continue
        in_path = vgeo.metric_in_corridor(metric)
        blocks = bool(motion_ok and metric.blocks and in_path)
        if (not ego_motion) and in_path and est_cm < 900:
            if est_cm < nearest_cm:
                nearest_cm = est_cm
                nearest_side = float(metric.x_m)
        if blocks:
            any_hit = True
            nearest_cm = min(nearest_cm, est_cm)
            nearest_side = float(metric.x_m)
        if blocks:
            label = f"STOP {int(est_cm)}cm"
            color = (0, 0, 255)
        elif in_path:
            label = f"{int(est_cm)}cm"
            color = (0, 220, 255)
        else:
            label = f"side {int(est_cm)}cm"
            color = (0, 180, 255)
        tracked.append(
            (
                area,
                {
                    "x": fx,
                    "y": fy,
                    "w": fbw,
                    "h": fbh,
                    "label": label if width_cm <= 0 else f"{label} w{width_cm}",
                    "color": color,
                    "kind": "obstacle",
                    "blocks": blocks,
                    "est_cm": est_cm,
                    "side": float(metric.x_m),
                },
            )
        )

    tracked.sort(key=lambda t: t[0], reverse=True)
    boxes.extend([b for _, b in tracked[:8]])

    static_cm = None if ego_motion else static_danger_cm(
        gray_full, scan, float(stop_cm)
    )
    if static_cm is not None and float(static_cm) >= MIN_TRUST_CM:
        if float(static_cm) < nearest_cm:
            nearest_cm = float(static_cm)
        if float(static_cm) <= float(stop_cm):
            any_hit = True
        boxes.append(
            {
                "x": scan[0],
                "y": scan[1],
                "w": scan[2],
                "h": max(8, scan[3] // 5),
                "label": f"obj {int(static_cm)}cm",
                "color": (0, 0, 255)
                if float(static_cm) <= float(stop_cm)
                else (0, 200, 255),
                "kind": "obstacle",
                "blocks": float(static_cm) <= float(stop_cm),
                "est_cm": float(static_cm),
            }
        )

    level = vgeo.danger_level(
        None if nearest_cm >= 900 else nearest_cm, float(stop_cm)
    )
    if any_hit:
        level = "red"

    hit = bool(any_hit)
    est_cm = nearest_cm if nearest_cm < 900 else 999.0

    if freeze_bg and not ego_motion:
        new_bg = bg
    elif ego_motion:
        new_bg = (0.70 * bg) + (0.30 * gray)
    else:
        new_bg = (0.92 * bg) + (0.08 * gray)
    # Stash side hint on score channel? return via boxes only; roam reads nearest.
    if tracked and nearest_cm < 900:
        for _, b in tracked[:3]:
            if abs(float(b.get("est_cm", 999)) - nearest_cm) < 0.5:
                nearest_side = float(b.get("side") or nearest_side)
                break
    # Encode side into a box meta for roam (ai_loop reads vision_boxes).
    if nearest_cm < 900:
        boxes.append(
            {
                "kind": "meta",
                "label": f"near {int(nearest_cm)}cm",
                "est_cm": nearest_cm,
                "side": nearest_side,
                "color": vgeo.DANGER_COLORS.get(level, (0, 220, 0)),
            }
        )
    return hit, score, float(est_cm), new_bg, boxes, level


def annotate_frame(
    jpeg: bytes,
    boxes: list[dict],
    hud: list[str] | None = None,
    *,
    out_w: int = STREAM_W,
    out_h: int = STREAM_H,
    quality: int = STREAM_JPEG_Q,
) -> bytes:
    """Draw HUD on a downscaled frame — keeps MJPEG light for the pilot."""
    arr = np.frombuffer(jpeg, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        return jpeg
    return annotate_frame_bgr(
        img, boxes, hud, out_w=out_w, out_h=out_h, quality=quality
    )


def annotate_frame_bgr(
    img: np.ndarray,
    boxes: list[dict],
    hud: list[str] | None = None,
    *,
    out_w: int = STREAM_W,
    out_h: int = STREAM_H,
    quality: int = STREAM_JPEG_Q,
) -> bytes:
    """Annotate already-decoded BGR (avoids second JPEG decode)."""
    fh, fw = img.shape[:2]
    sx = out_w / float(fw)
    sy = out_h / float(fh)
    small = cv2.resize(img, (out_w, out_h), interpolation=cv2.INTER_AREA)

    def _sxy(x: float, y: float) -> tuple[int, int]:
        return int(x * sx), int(y * sy)

    for b in boxes or []:
        color = tuple(int(c) for c in b.get("color", (0, 255, 0)))
        kind = b.get("kind")
        if kind == "corridor" and b.get("poly"):
            pts = np.array([_sxy(p[0], p[1]) for p in b["poly"]], dtype=np.int32)
            overlay = small.copy()
            cv2.fillPoly(overlay, [pts], color)
            cv2.addWeighted(overlay, 0.15, small, 0.85, 0, small)
            cv2.polylines(small, [pts], True, color, 2, cv2.LINE_AA)
        elif kind in ("meta", "danger"):
            continue
        elif kind != "fov":
            x, y = _sxy(b.get("x", 0), b.get("y", 0))
            w, h = max(2, int(b.get("w", 2) * sx)), max(2, int(b.get("h", 2) * sy))
            cv2.rectangle(small, (x, y), (x + w, y + h), color, 2)
        else:
            x, y = _sxy(b.get("x", 0), b.get("y", 0))
            w, h = max(2, int(b.get("w", 2) * sx)), max(2, int(b.get("h", 2) * sy))
            cv2.rectangle(small, (x, y), (x + w, y + h), color, 1)
        label = str(b.get("label") or "")
        if label and kind in ("obstacle", "corridor"):
            if kind == "corridor" and b.get("poly"):
                tx, ty = _sxy(b["poly"][0][0], b["poly"][0][1])
            else:
                tx, ty = _sxy(b.get("x", 8), b.get("y", 18))
            cv2.putText(
                small,
                label,
                (tx, max(14, ty - 4)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.4,
                color,
                1,
                cv2.LINE_AA,
            )
    if hud:
        y = 16
        for line in hud[:5]:
            cv2.putText(
                small,
                line,
                (6, y),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.45,
                (255, 255, 255),
                2,
                cv2.LINE_AA,
            )
            y += 16
    ok, buf = cv2.imencode(
        ".jpg", small, [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)]
    )
    if ok:
        return bytes(buf)
    ok2, buf2 = cv2.imencode(".jpg", small, [int(cv2.IMWRITE_JPEG_QUALITY), 50])
    return bytes(buf2) if ok2 else b""


def set_targets(throttle_key: float, steer_key: float, hard_stop: bool = False) -> str:
    """Only update intent flags — control_loop owns all PCA9685 I2C writes."""
    with car_lock:
        power = float(state.get("power") or DEFAULT_POWER)
        mode = state.get("mode") or "manual"
        obstacle = bool(state.get("obstacle"))
        retreat = bool(state.get("retreat"))
        braking = float(state.get("hard_brake_until") or 0.0) > time.monotonic()
        st = max(-1.0, min(1.0, float(steer_key)))

        if hard_stop:
            state["brake"] = True
            state["ai_block"] = False
            state["retreat"] = False
            state["hard_brake_until"] = 0.0
            state["retreat_until_t"] = 0.0
            state["retreat_cooldown_until"] = time.monotonic() + RETREAT_COOLDOWN_S
            state["parked_red"] = False
            state["parked_red_cm"] = None
            state["roam_phase"] = "idle" if mode != "roam" else "cruise"
            state["roam_until"] = 0.0
            state["user_throttle"] = 0.0
            state["user_steer"] = 0.0
            state["target_throttle"] = 0.0
            state["target_steer"] = 0.0
            state["estop"] = True
            # STOP in roam also drops to manual so car stays parked.
            if mode == "roam":
                state["mode"] = "manual"
                state["roam_phase"] = "idle"
            return "ok STOP-BRAKE p=%d" % int(power * 100)

        # Any non-STOP command releases STOP latch
        state["brake"] = False

        # Auto-roam owns throttle/steer; pad only STOP or reverse.
        if mode == "roam" and throttle_key >= 0:
            return "ok ROAM"

        parked = bool(state.get("parked_red"))
        danger_red = (state.get("danger_level") or "") == "red"
        # AI-first: in AI mode pad W is a request; vision owns forward authority.
        ai_owns = mode == "ai" and (
            retreat
            or braking
            or parked
            or obstacle
            or danger_red
            or bool(state.get("ai_block"))
        )
        if ai_owns and throttle_key > 0:
            state["user_steer"] = st
            state["target_steer"] = st
            state["ai_block"] = True
            if retreat:
                state["user_throttle"] = RETREAT_THROTTLE
                state["target_throttle"] = RETREAT_THROTTLE * power
                return "ok AI-RETREAT"
            state["user_throttle"] = 0.0
            state["target_throttle"] = 0.0
            return "ok AI-HOLD"

        if (retreat or braking) and throttle_key >= 0:
            state["user_steer"] = st
            state["target_steer"] = st
            if retreat:
                state["user_throttle"] = RETREAT_THROTTLE
                state["target_throttle"] = RETREAT_THROTTLE * power
            else:
                state["user_throttle"] = 0.0
                state["target_throttle"] = 0.0
            return "ok RETREAT-HOLD" if retreat else "ok BRAKE-HOLD"

        state["user_throttle"] = float(throttle_key)
        state["user_steer"] = float(steer_key)

        if throttle_key < 0:
            # Manual reverse — pilot override, clear AI latch.
            state["obstacle"] = False
            state["ai_block"] = False
            state["retreat"] = False
            state["hard_brake_until"] = 0.0
            state["parked_red"] = False
            state["parked_red_cm"] = None
            state["ai_relearn"] = True
            thr = max(-1.0, min(1.0, float(throttle_key))) * power
        state["target_throttle"] = thr
        state["target_steer"] = st
            state["estop"] = False
            return f"ok REV t={thr:+.2f} s={st:+.2f} p={int(power*100)}"

        if abs(throttle_key) < 1e-6:
            state["target_throttle"] = 0.0
            state["target_steer"] = st
            # Do NOT clear parked/obstacle on key release — that re-enabled W.
            state["estop"] = abs(st) < 1e-6
            return f"ok STEER s={st:+.2f} p={int(power*100)}"

        # Forward intent — AI-first still gates in control_loop.
        thr = max(-1.0, min(1.0, float(throttle_key))) * power
        if mode in ("ai", "roam") and (obstacle or parked or danger_red) and thr > 0:
            state["ai_block"] = True
            state["user_throttle"] = 0.0
            state["target_throttle"] = 0.0
            state["target_steer"] = st
            tag = "AI-STOP"
            out_t = 0.0
        else:
            state["ai_block"] = False
            state["target_throttle"] = thr
            state["target_steer"] = st
            tag = mode
            out_t = thr
        state["estop"] = abs(out_t) < 1e-6 and abs(st) < 1e-6
        est = state.get("est_cm")
        est_s = f" ~{est:.0f}cm" if isinstance(est, (int, float)) else ""
    return f"ok {tag}{est_s} t={out_t:+.2f} s={st:+.2f} p={int(power*100)}"


def come_snapshot() -> dict:
    with car_lock:
        come = dict(state.get("come") or {})
    return come_to_me.public_status(come)


_come_homer = come_to_me.RssiHomer()


def start_come(session_id: str) -> dict:
    sid = (session_id or "").strip() or "anon"
    sample = come_to_me.read_wifi_rssi()
    toward_phone = come_to_me.is_likely_phone_hotspot(sample.ssid)
    _come_homer.reset()
    with car_lock:
        come = state["come"]
        come["saved_mode"] = state.get("mode") or "ai"
        # Obstacle avoidance stays on while seeking the Wi-Fi signal.
        state["mode"] = "ai"
        state["brake"] = False
        come["active"] = True
        come["session_id"] = sid
        come["phase"] = "seek"
        come["rssi"] = sample.dbm
        come["ssid"] = sample.ssid
        come["toward_phone"] = toward_phone
        come["note"] = (
            "hotspot≈phone"
            if toward_phone
            else "RSSI=роутер, не телефон — для «до мене» увімкни hotspot на телефоні"
        )
        state["ai_relearn"] = True
    broadcast_settings()
    return come_snapshot()


def stop_come(*, restore_mode: bool = True) -> dict:
    with car_lock:
        come = state["come"]
        was = bool(come.get("active"))
        saved = come.get("saved_mode")
        come["active"] = False
        come["phase"] = "idle"
        come["rssi"] = None
        if restore_mode and saved in ("ai", "manual", "roam"):
            state["mode"] = saved
        come["saved_mode"] = None
    if was:
        set_targets(0.0, 0.0, hard_stop=False)
        broadcast_settings()
    return come_snapshot()


def apply_cmd(raw: str) -> str:
    thr, st, power, mode, stop_cm, hard_stop = parse_drive_cmd(raw)
    settings_touched = False
    with car_lock:
        come_on = bool((state.get("come") or {}).get("active"))
        # Human pad / STOP cancels come-to-me (module stays isolated).
        if come_on and (hard_stop or abs(thr) > 1e-6 or abs(st) > 1e-6):
            come = state["come"]
            come["active"] = False
            come["phase"] = "idle"
            saved = come.get("saved_mode")
            if saved in ("ai", "manual", "roam"):
                state["mode"] = saved
            come["saved_mode"] = None
            settings_touched = True
        if power is not None and abs(float(state.get("power") or 0) - power) > 1e-9:
            state["power"] = power
            settings_touched = True
        if stop_cm is not None and abs(float(state.get("stop_cm") or 0) - stop_cm) > 1e-9:
            state["stop_cm"] = stop_cm
            settings_touched = True
        if mode is not None and state.get("mode") != mode:
            state["mode"] = mode
            settings_touched = True
            if mode == "manual":
                state["obstacle"] = False
                state["ai_block"] = False
                state["ai_relearn"] = True
                state["roam_phase"] = "idle"
                state["roam_until"] = 0.0
                if not hard_stop:
                    state["brake"] = False
            elif mode == "roam":
                state["brake"] = False
                state["roam_phase"] = "cruise"
                state["roam_until"] = 0.0
                state["ai_relearn"] = True
    if settings_touched:
        persist_drive_settings()
        broadcast_settings()
    with car_lock:
        come_on = bool((state.get("come") or {}).get("active"))
    # Ignore idle zero cmds while come-to-me / auto-retreat / roam owns the throttle.
    with car_lock:
        cur_mode = state.get("mode") or ""
        auto_hold = (
            bool(state.get("retreat"))
            or bool(state.get("parked_red"))
            or (float(state.get("hard_brake_until") or 0.0) > time.monotonic())
            or cur_mode == "roam"
            or (
                cur_mode == "ai"
                and (
                    bool(state.get("obstacle"))
                    or bool(state.get("ai_block"))
                    or (state.get("danger_level") or "") == "red"
                )
            )
        )
    if come_on and not hard_stop and abs(thr) < 1e-6 and abs(st) < 1e-6:
        return "ok COME"
    if auto_hold and not hard_stop and thr >= 0:
        return set_targets(thr, st, hard_stop=False)
    return set_targets(thr, st, hard_stop=hard_stop)


def ai_loop(stop_evt: threading.Event) -> None:
    """Vision only — NEVER writes PCA9685 (servo/motors). Sets obstacle flags."""
    dt = 1.0 / AI_HZ
    hits = 0
    bg: np.ndarray | None = None
    prev_mode = "manual"
    clear_frames = 0
    retreat_clear = 0
    while not stop_evt.is_set():
        t0 = time.monotonic()
        frame = None
        with output.condition:
            output.condition.wait(timeout=0.12)
            frame = output.frame
        raw_hit = False
        score = 0.0
        est_cm = 999.0
        with car_lock:
            stop_cm = float(state.get("stop_cm") or DEFAULT_STOP_CM)
            mode = state.get("mode") or "manual"
            relearn = bool(state.get("ai_relearn"))
            user_t = float(state.get("user_throttle") or 0.0)
            blocked = bool(state.get("ai_block") or state.get("obstacle"))
            retreat = bool(state.get("retreat"))
            parked_red = bool(state.get("parked_red"))
            if relearn:
                state["ai_relearn"] = False
        if mode != prev_mode or relearn:
            bg = None
            hits = 0
            clear_frames = 0
            retreat_clear = 0
            prev_mode = mode
        with car_lock:
            come_on = bool((state.get("come") or {}).get("active"))
        vision_on = mode in ("ai", "roam") or come_on
        # Freeze while stopped on red so object is not absorbed into background.
        # Never freeze while reversing.
        freeze = (not retreat) and (
            parked_red or blocked or (user_t > 0 and hits >= 1)
        )
        boxes: list[dict] = []
        level = "green"
        img_bgr: np.ndarray | None = None
        if frame:
            try:
                arr = np.frombuffer(frame, dtype=np.uint8)
                img_bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            except Exception:
                img_bgr = None
        if img_bgr is not None and vision_on:
            try:
                raw_hit, score, est_cm, bg, boxes, level = detect_obstacle_bgr(
                    img_bgr, stop_cm, bg, freeze_bg=freeze
                )
            except Exception:
                raw_hit, score, est_cm, boxes, level = (
                    False,
                    0.0,
                    999.0,
                    [],
                    "green",
                )
        elif img_bgr is not None:
            try:
                _h, _s, _e, _b, boxes, level = detect_obstacle_bgr(
                    img_bgr, stop_cm, None, freeze_bg=False
                )
            except Exception:
                boxes, level = [], "green"
        if raw_hit:
            hits = min(hits + 1, 8)
            clear_frames = 0
            retreat_clear = 0
        else:
            hits = max(0, hits - 1)
            clear_frames += 1
            retreat_clear += 1
        hit = hits >= 2  # need 2 frames — kills single-frame floor flashes
        if clear_frames >= 4 and user_t <= 0 and not retreat:
            hits = 0
            hit = False
        live_hit = bool(hit)
        live_level = level
        live_est = est_cm
        # Live red = motion danger (can start retreat). Parked latch keeps HUD red.
        live_red = live_hit and live_level == "red"
        now_m = time.monotonic()
        mem_hold = False
        with car_lock:
            mem_until = float(state.get("danger_mem_until") or 0.0)
            mem_cm = state.get("danger_mem_cm")
            parked_red = bool(state.get("parked_red"))
            parked_cm = state.get("parked_red_cm")
            retreat = bool(state.get("retreat"))

            # Latch on confirmed hit (motion or still static structure).
            if live_red and live_est < 900:
                state["parked_red"] = True
                state["parked_red_cm"] = float(live_est)
                parked_red = True
                parked_cm = float(live_est)
                state["danger_mem_cm"] = float(live_est)
                state["danger_mem_until"] = now_m + DANGER_MEMORY_S
                mem_cm = float(live_est)
                mem_until = now_m + DANGER_MEMORY_S
            elif live_hit and live_est < 900:
                state["danger_mem_cm"] = float(live_est)
                state["danger_mem_until"] = now_m + DANGER_MEMORY_S
                mem_cm = float(live_est)
                mem_until = now_m + DANGER_MEMORY_S
            elif (not parked_red) and clear_frames >= 8:
                state["danger_mem_cm"] = None
                state["danger_mem_until"] = 0.0
                mem_cm = None
                mem_until = 0.0
            elif (not parked_red) and now_m >= mem_until:
                state["danger_mem_cm"] = None
                state["danger_mem_until"] = 0.0
                mem_cm = None

            # While parked (and not already reversing): keep red on HUD.
            if parked_red and (not retreat) and isinstance(parked_cm, (int, float)):
                mem_hold = True
                est_cm = float(parked_cm)
                level = "red"
            elif (
                (not live_hit)
                and now_m < mem_until
                and isinstance(mem_cm, (int, float))
            ):
                mem_hold = True
                est_cm = float(mem_cm)
                level = vgeo.danger_level(est_cm, float(stop_cm))
            else:
                est_cm = live_est
                level = live_level

            # Nearest object side for roam steer-away.
            for b in boxes:
                if b.get("kind") == "meta" and b.get("side") is not None:
                    state["obj_side"] = float(b.get("side") or 0.0)
                    break

            state["obstacle_score"] = score
            state["est_cm"] = None if est_cm >= 900 else est_cm
            state["vision_boxes"] = boxes
            state["danger_level"] = level
            user_t = float(state.get("user_throttle") or 0.0)
            come_on = bool((state.get("come") or {}).get("active"))
            come = dict(state.get("come") or {})
            # Red / parked latch blocks forward; AI auto-reverses from parked too.
            stop_forward = level == "red" or parked_red or mem_hold
            if mode not in ("ai", "roam") and not come_on:
                state["obstacle"] = False
                state["ai_block"] = False
                state["retreat"] = False
                state["hard_brake_until"] = 0.0
                state["retreat_until_t"] = 0.0
                state["retreat_cooldown_until"] = 0.0
                state["danger_mem_cm"] = None
                state["danger_mem_until"] = 0.0
                state["parked_red"] = False
                state["parked_red_cm"] = None
                state["roam_phase"] = "idle"
                state["roam_until"] = 0.0
                hits = 0
                bg = None
            else:
                state["obstacle"] = bool(live_red or level == "red" or parked_red)
                brake_until = float(state.get("hard_brake_until") or 0.0)
                braking = brake_until > 0.0 and now_m < brake_until
                cooldown = now_m < float(state.get("retreat_cooldown_until") or 0.0)
                # Manual S during AI: only clear if pilot is reversing (not AI retreat).
                if user_t < 0 and not retreat and not braking and abs(user_t - RETREAT_THROTTLE) > 0.05:
                    state["ai_block"] = False
                    state["retreat"] = False
                    state["hard_brake_until"] = 0.0
                    state["retreat_until_t"] = 0.0
                    state["parked_red"] = False
                    state["parked_red_cm"] = None
                    state["danger_mem_cm"] = None
                    state["danger_mem_until"] = 0.0
                    hits = 0
                    bg = None
                    state["ai_relearn"] = True
                elif retreat:
                    deadline = float(state.get("retreat_until_t") or 0.0)
                    timed_out = deadline > 0.0 and now_m >= deadline
                    started = deadline - RETREAT_MAX_S if deadline > 0 else now_m
                    min_reverse_done = (now_m - started) >= 0.70
                    # Need real reverse time before allowing "clear" (else instant exit).
                    left_red = (
                        min_reverse_done
                        and live_level != "red"
                        and (not live_hit)
                    )
                    if left_red or timed_out:
                        state["retreat"] = False
                        state["retreat_until_cm"] = None
                        state["retreat_until_t"] = 0.0
                        state["hard_brake_until"] = 0.0
                        state["retreat_cooldown_until"] = now_m + RETREAT_COOLDOWN_S
                        state["parked_red"] = False
                        state["parked_red_cm"] = None
                        state["user_throttle"] = 0.0
                        state["target_throttle"] = 0.0
                        state["user_steer"] = 0.0
                        state["ai_block"] = bool(live_level == "red")
                        state["obstacle"] = bool(live_level == "red")
                        retreat_clear = 0
                        bg = None
                        state["ai_relearn"] = True
                        if mode == "roam" and live_level != "red":
                            side = float(state.get("obj_side") or 0.0)
                            turn_dir = -1.0 if side >= 0.0 else 1.0
                            state["roam_phase"] = "turn"
                            state["roam_steer"] = turn_dir * ROAM_TURN
                            state["roam_until"] = now_m + ROAM_TURN_S
                    else:
                        state["hard_brake_until"] = 0.0
                        state["ai_block"] = False
                        state["user_throttle"] = RETREAT_THROTTLE
                        state["target_throttle"] = RETREAT_THROTTLE
                        state["user_steer"] = 0.0
                elif (live_red or parked_red) and not cooldown:
                    # AI-first: stop then auto reverse without needing pad S.
                    state["ai_block"] = True
                    state["user_throttle"] = 0.0
                    state["target_throttle"] = 0.0
                    if brake_until <= 0.0:
                        state["hard_brake_until"] = now_m + HARD_BRAKE_S
                    elif now_m >= brake_until:
                        state["hard_brake_until"] = 0.0
                        state["retreat"] = True
                        state["retreat_until_cm"] = float(stop_cm) * SAFE_CLEAR_FACTOR
                        state["retreat_until_t"] = now_m + RETREAT_MAX_S
                        # Keep parked_red False during reverse so vision can clear.
                        state["parked_red"] = False
                        state["parked_red_cm"] = None
                        state["ai_block"] = False
                        state["user_throttle"] = RETREAT_THROTTLE
                        state["target_throttle"] = RETREAT_THROTTLE
                        state["user_steer"] = 0.0
                        retreat_clear = 0
                        bg = None
                        state["ai_relearn"] = True
                elif stop_forward:
                    # Standing close / parked latch: block W, keep red on HUD.
                    state["ai_block"] = True
                    state["hard_brake_until"] = 0.0
                    if user_t > 0 or mode == "roam":
                        state["user_throttle"] = 0.0
                        state["target_throttle"] = 0.0
                else:
                    state["ai_block"] = False
                    state["hard_brake_until"] = 0.0
                    if mode == "roam" and not come_on:
                        phase = str(state.get("roam_phase") or "cruise")
                        until = float(state.get("roam_until") or 0.0)
                        side = float(state.get("obj_side") or 0.0)
                        turn_dir = -1.0 if side >= 0.0 else 1.0
                        if phase == "turn" and now_m < until:
                            steer = float(state.get("roam_steer") or (turn_dir * ROAM_TURN))
                            state["user_throttle"] = ROAM_THROTTLE * 0.55
                            state["target_throttle"] = ROAM_THROTTLE * 0.55
                            state["user_steer"] = steer
                            state["target_steer"] = steer
                        elif level == "yellow":
                            steer = turn_dir * ROAM_TURN * 0.85
                            state["roam_phase"] = "cruise"
                            state["roam_until"] = 0.0
                            state["user_throttle"] = ROAM_THROTTLE * 0.35
                            state["target_throttle"] = ROAM_THROTTLE * 0.35
                            state["user_steer"] = steer
                            state["target_steer"] = steer
                        else:
                            state["roam_phase"] = "cruise"
                            state["roam_until"] = 0.0
                            state["user_throttle"] = ROAM_THROTTLE
                            state["target_throttle"] = ROAM_THROTTLE
                            state["user_steer"] = 0.0
                            state["target_steer"] = 0.0
                    elif mode != "roam":
                        state["roam_phase"] = "idle"
                        state["roam_until"] = 0.0
        if img_bgr is not None:
            dist_s = f"{int(est_cm)}cm" if est_cm < 900 else "—"
            hud = [
                f"car {int(vgeo.CAR_WIDTH_M*100)}cm  dist {dist_s}  prox:{level}"
            ]
            if mode == "roam":
                hud.append(f"ROAM {state.get('roam_phase') or 'idle'}")
            if float(state.get("hard_brake_until") or 0.0) > time.monotonic():
                hud.append("BRAKE")
            if bool(state.get("retreat")):
                hud.append("RETREAT→YEL")
            if bool(state.get("parked_red")):
                hud.append("HOLD")
            elif mem_hold and not live_red:
                hud.append("MEM")
            if come_on:
                rssi = come.get("rssi")
                hud.append(
                    f"COME {come.get('phase') or ''} "
                    f"{'' if rssi is None else f'{rssi:.0f}dBm'}"
                )
            elif level == "red":
                hud.append(f"STOP ~{int(est_cm)}cm")
            elif est_cm < 900:
                hud.append(f"near ~{int(est_cm)}cm")
            try:
                output.set_view(annotate_frame_bgr(img_bgr, boxes, hud))
            except Exception:
                try:
                    im = cv2.resize(img_bgr, (STREAM_W, STREAM_H))
                    ok, buf = cv2.imencode(
                        ".jpg",
                        im,
                        [int(cv2.IMWRITE_JPEG_QUALITY), STREAM_JPEG_Q],
                    )
                    output.set_view(bytes(buf) if ok else (frame or b""))
                except Exception:
                    if frame:
                        output.set_view(frame)
        time.sleep(max(0.0, dt - (time.monotonic() - t0)))


def come_loop(stop_evt: threading.Event) -> None:
    """Home toward Wi-Fi RSSI (AP/phone hotspot). Session only identifies caller."""
    dt = 1.0 / COME_HZ
    while not stop_evt.is_set():
        t0 = time.monotonic()
        with car_lock:
            active = bool((state.get("come") or {}).get("active"))
            obstacle = bool(state.get("obstacle"))
            brake = bool(state.get("brake"))
            retreat = bool(state.get("retreat"))
        if not active or retreat:
            time.sleep(dt)
            continue
        cmd = _come_homer.step(obstacle=obstacle)
        with car_lock:
            come = state["come"]
            if not come.get("active"):
                time.sleep(max(0.0, dt - (time.monotonic() - t0)))
                continue
            come["phase"] = cmd.phase
            come["rssi"] = cmd.rssi
            if cmd.note:
                come["ssid"] = cmd.note
                come["toward_phone"] = come_to_me.is_likely_phone_hotspot(cmd.note)
        if brake:
            time.sleep(max(0.0, dt - (time.monotonic() - t0)))
            continue
        if cmd.phase == "arrived":
            set_targets(0.0, 0.0, hard_stop=False)
            with car_lock:
                if state["come"].get("active"):
                    state["come"]["phase"] = "arrived"
                    state["come"]["active"] = False
                    saved = state["come"].get("saved_mode")
                    if saved in ("ai", "manual", "roam"):
                        state["mode"] = saved
                    state["come"]["saved_mode"] = None
            broadcast_settings()
        else:
            # Quantize steer to reduce PCA chatter.
            steer = 0.0 if abs(cmd.steer) < 0.12 else (0.55 if cmd.steer > 0 else -0.55)
            if abs(cmd.steer) >= 0.65:
                steer = 0.85 if cmd.steer > 0 else -0.85
            thr = cmd.throttle
            if abs(thr) < 0.08:
                thr = 0.0
            set_targets(thr, steer, hard_stop=False)
        time.sleep(max(0.0, dt - (time.monotonic() - t0)))


def control_loop(stop_evt: threading.Event) -> None:
    """Single owner of motor+servo I2C. Steering always follows user_steer."""
    dt = 1.0 / CONTROL_HZ
    last_oled = 0.0
    last_meta = 0.0
    last_written_steer = None
    last_written_thr = None
    last_motor_mode = None  # brake|coast|drive
    hold_lock = "/tmp/piracer-actuator-hold.lock"
    was_held = False
    while not stop_evt.is_set():
        t0 = time.monotonic()
        held = os.path.exists(hold_lock)
        if was_held and not held:
            # Chirp just finished — re-push servo once.
            state["force_steer_rewrite"] = True
        was_held = held

        with car_lock:
            user_t = float(state.get("user_throttle") or 0.0)
            user_s = float(state.get("user_steer") or 0.0)
            power = float(state.get("power") or DEFAULT_POWER)
            mode = state.get("mode") or "manual"
            stop_lock = bool(state.get("brake"))
            obstacle = bool(state.get("obstacle"))
            come_on = bool((state.get("come") or {}).get("active"))
            retreat = bool(state.get("retreat"))
            parked = bool(state.get("parked_red"))
            danger_red = (state.get("danger_level") or "") == "red"
            brake_until = float(state.get("hard_brake_until") or 0.0)
            hard_braking = brake_until > 0.0 and time.monotonic() < brake_until
            ai_mode = mode in ("ai", "roam") or come_on
            # AI-first: any red/parked/obstacle blocks forward even if pad holds W.
            obstacle_stop = bool(
                ai_mode
                and (not retreat)
                and user_t >= 0
                and (hard_braking or obstacle or parked or danger_red)
            )

            # Steering NEVER gated by AI
            steer = 0.0 if stop_lock else max(-1.0, min(1.0, user_s))

            if stop_lock:
                thr = 0.0
                ai_block = False
                state["retreat"] = False
                state["hard_brake_until"] = 0.0
            elif hard_braking and not retreat:
                thr = 0.0
                ai_block = True
            elif retreat:
                # Force reverse regardless of pad W/idle sync.
                thr = RETREAT_THROTTLE * max(0.55, power)
                thr = max(-1.0, min(-0.55, thr))
                state["user_throttle"] = RETREAT_THROTTLE
                ai_block = False
            elif user_t < 0:
                thr = user_t * power
                ai_block = False
            elif obstacle_stop:
                thr = 0.0
                ai_block = True
                state["user_throttle"] = 0.0
            else:
                thr = user_t * power
                ai_block = False

            state["ai_block"] = ai_block
            state["target_throttle"] = thr
            state["target_steer"] = steer
            state["actual_throttle"] = thr
            state["actual_steer"] = steer

            # Pause ALL actuator I2C while chirp holds the bus.
            if car is not None and not held:
                force = bool(state.pop("force_steer_rewrite", False))
                if (
                    force
                    or last_written_steer is None
                    or abs(steer - last_written_steer) >= 0.012
                ):
                    car.set_steering_percent(steer)
                    last_written_steer = steer

                # Never short-brake while auto-reversing (buzz without motion).
                if retreat and not stop_lock:
                    motor_mode = "drive"
                elif stop_lock or ai_block or hard_braking:
                    motor_mode = "brake"
                    thr = 0.0
                elif abs(thr) < 0.012:
                    motor_mode = "coast"
                    thr = 0.0
                else:
                    motor_mode = "drive"

                if motor_mode != last_motor_mode or (
                    motor_mode == "drive"
                    and (
                        last_written_thr is None
                        or abs(thr - last_written_thr) >= 0.012
                    )
                ):
                    if motor_mode == "brake":
                        car.hard_brake()
                        last_written_thr = 0.0
                    elif motor_mode == "coast":
                        car.coast()
                        last_written_thr = 0.0
                    else:
                        car.set_throttle_percent(thr)
                        last_written_thr = thr
                    last_motor_mode = motor_mode

        now = time.monotonic()
        # Skip OLED/battery I2C during chirp — same bus as motors.
        if not held:
            if now - last_meta > 1.5:
            state["ip"] = local_ip()
            state["hostname"] = socket.gethostname()
            state["ssid"] = current_wifi_ssid()
            state["batt_pct"] = battery_percent()
            last_meta = now
            if now - last_oled > 1.0:
            oled_draw(oled_status_lines())
            last_oled = now

        elapsed = time.monotonic() - t0
        time.sleep(max(0.0, dt - elapsed))


WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def _ws_accept_key(key: str) -> str:
    digest = hashlib.sha1((key + WS_GUID).encode("utf-8")).digest()
    return base64.b64encode(digest).decode("ascii")


def _ws_recv_text(rfile) -> str | None:
    """Read one text WebSocket frame; return None on close/error."""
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
    if opcode == 0x8:  # close
        return None
    if opcode == 0x9:  # ping -> ignore payload, caller may pong separately
        return ""
    if opcode != 0x1:  # only text
        return ""
    return data.decode("utf-8", errors="replace")


def _ws_send_text(wfile, text: str) -> None:
    payload = text.encode("utf-8")
    n = len(payload)
    if n < 126:
        hdr = bytes([0x81, n])
    elif n < 65536:
        hdr = bytes([0x81, 126]) + struct.pack("!H", n)
    else:
        hdr = bytes([0x81, 127]) + struct.pack("!Q", n)
    wfile.write(hdr + payload)
    wfile.flush()


SOUND_CFG_PATH = Path(__file__).resolve().parent / "sound_chirp.json"
DRIVE_SETTINGS_PATH = Path(__file__).resolve().parent / "drive_settings.json"
_sound_busy = threading.Lock()
_ws_clients: set[object] = set()
_ws_clients_lock = threading.Lock()
# Prefer deployed bundle next to floor_app; fallback to repo web/dist.
_APP_DIR = Path(__file__).resolve().parent
WEB_DIST_CANDIDATES = (
    _APP_DIR / "web_dist",
    _APP_DIR.parent / "web" / "dist",
)


def resolve_web_dist() -> Path | None:
    for p in WEB_DIST_CANDIDATES:
        if (p / "index.html").is_file():
            return p
    return None


def _safe_web_file(dist: Path, url_path: str) -> Path | None:
    rel = url_path.lstrip("/") or "index.html"
    if ".." in rel.split("/"):
        return None
    candidate = (dist / rel).resolve()
    try:
        candidate.relative_to(dist.resolve())
    except ValueError:
        return None
    if candidate.is_file():
        return candidate
    # SPA fallback
    index = dist / "index.html"
    return index if index.is_file() else None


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


def save_sound_cfg(patch: dict, *, broadcast: bool = True) -> dict:
    cfg = load_sound_cfg()
    if "duty" in patch:
        cfg["duty"] = max(0.05, min(0.20, float(patch["duty"])))
    if "dither_hz" in patch:
        cfg["dither_hz"] = max(80.0, min(320.0, float(patch["dither_hz"])))
    if "tuk_s" in patch:
        cfg["tuk_s"] = max(0.06, min(0.25, float(patch["tuk_s"])))
    cfg["mode"] = "dither"
    SOUND_CFG_PATH.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    if broadcast:
        broadcast_settings()
    return cfg


def load_drive_settings() -> None:
    """Hydrate power/mode/stop_cm from disk into state (boot)."""
    try:
        raw = json.loads(DRIVE_SETTINGS_PATH.read_text(encoding="utf-8"))
    except Exception:
        return
    if not isinstance(raw, dict):
        return
    with car_lock:
        if "power" in raw:
            try:
                pct = float(raw["power"])
                if pct > 1.0:
                    pct = pct / 100.0
                state["power"] = max(0.1, min(1.0, round(pct * 10) / 10.0))
            except (TypeError, ValueError):
                pass
        if "stop_cm" in raw:
            try:
                cm = round(float(raw["stop_cm"]) / 5.0) * 5.0
                state["stop_cm"] = max(20.0, min(60.0, cm))
            except (TypeError, ValueError):
                pass
        if "mode" in raw:
            m = str(raw["mode"]).strip().lower()
            if m in ("ai", "manual", "roam"):
                state["mode"] = m


def persist_drive_settings() -> None:
    with car_lock:
        payload = {
            "power": float(state.get("power") or DEFAULT_POWER),
            "mode": state.get("mode") or "ai",
            "stop_cm": float(state.get("stop_cm") or DEFAULT_STOP_CM),
        }
    try:
        DRIVE_SETTINGS_PATH.write_text(
            json.dumps(payload, indent=2) + "\n", encoding="utf-8"
        )
    except Exception as exc:
        logging.warning("persist drive settings failed: %s", exc)


def settings_snapshot() -> dict:
    with car_lock:
        snap = {
            "type": "settings",
            "power": float(state.get("power") or DEFAULT_POWER),
            "mode": state.get("mode") or "ai",
            "stop_cm": float(state.get("stop_cm") or DEFAULT_STOP_CM),
        }
    snap["sound"] = load_sound_cfg()
    snap["come"] = come_snapshot()
    return snap


def broadcast_settings() -> None:
    raw = json.dumps(settings_snapshot(), separators=(",", ":"))
    with _ws_clients_lock:
        clients = list(_ws_clients)
    dead: list[object] = []
    for wf in clients:
        try:
            _ws_send_text(wf, raw)
        except Exception:
            dead.append(wf)
    if dead:
        with _ws_clients_lock:
            for wf in dead:
                _ws_clients.discard(wf)


def apply_settings_patch(patch: dict) -> dict:
    """Update shared drive (+ optional sound) settings; persist and notify clients."""
    changed = False
    with car_lock:
        if "power" in patch:
            try:
                pct = float(patch["power"])
                if pct > 1.0:
                    pct = pct / 100.0
                pct = max(0.1, min(1.0, round(pct * 10) / 10.0))
                if abs(float(state.get("power") or 0) - pct) > 1e-9:
                    state["power"] = pct
                    changed = True
            except (TypeError, ValueError):
                pass
        if "stop_cm" in patch or "stopCm" in patch:
            try:
                cm = float(patch.get("stop_cm", patch.get("stopCm")))
                cm = max(20.0, min(60.0, round(cm / 5.0) * 5.0))
                if abs(float(state.get("stop_cm") or 0) - cm) > 1e-9:
                    state["stop_cm"] = cm
                    changed = True
            except (TypeError, ValueError):
                pass
        if "mode" in patch:
            m = str(patch["mode"]).strip().lower()
            if m in ("ai", "manual", "roam") and state.get("mode") != m:
                state["mode"] = m
                changed = True
                if m == "manual":
                    state["obstacle"] = False
                    state["ai_block"] = False
                    state["ai_relearn"] = True
                    state["brake"] = False
                    state["roam_phase"] = "idle"
                    state["roam_until"] = 0.0
                elif m == "roam":
                    state["brake"] = False
                    state["roam_phase"] = "cruise"
                    state["roam_until"] = 0.0
                    state["ai_relearn"] = True
    sound_patch = patch.get("sound") if isinstance(patch.get("sound"), dict) else None
    if sound_patch:
        save_sound_cfg(sound_patch, broadcast=False)
        changed = True
    if changed:
        persist_drive_settings()
        broadcast_settings()
    return settings_snapshot()


def run_sound_chirp() -> dict:
    """Play Wi-Fi speaker pattern on the shared car (no second I2C/PCA)."""
    if not _sound_busy.acquire(blocking=False):
        return {"ok": False, "error": "busy"}
    hold = "/tmp/piracer-actuator-hold.lock"
    try:
        app_dir = str(Path(__file__).resolve().parent)
        if app_dir not in sys.path:
            sys.path.insert(0, app_dir)
        import wifi_connect_chirp as chirp  # type: ignore

        if car is None:
            return {"ok": False, "error": "no car"}
        with open(hold, "w", encoding="utf-8") as f:
            f.write(f"floor-chirp {os.getpid()}\n")
        # Let control_loop observe hold and stop OLED/actuator I2C.
        time.sleep(0.08)
        with car_lock:
            used = chirp.chirp_pattern(car=car)
        state["force_steer_rewrite"] = True
        return {"ok": True, **used}
    except Exception as exc:
        logging.exception("sound chirp failed")
        return {"ok": False, "error": str(exc)}
    finally:
        try:
            os.remove(hold)
        except FileNotFoundError:
            pass
        _sound_busy.release()


class Handler(server.BaseHTTPRequestHandler):
    # HTTP/1.0 avoids keep-alive hangs with StreamingMixIn + long MJPEG/WS.
    protocol_version = "HTTP/1.0"

    def _json(self, code: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/ws":
            self._handle_websocket()
            return

        if path == "/sound":
            self._json(200, load_sound_cfg())
            return

        if path == "/settings":
            self._json(200, settings_snapshot())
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

        if path == "/come":
            self._json(200, come_snapshot())
            return

        if path == "/status":
            with car_lock:
                payload = {
                    "ip": state.get("ip"),
                    "ssid": state.get("ssid"),
                    "batt_pct": state.get("batt_pct"),
                    "mode": state.get("mode"),
                    "power": state.get("power"),
                    "stop_cm": state.get("stop_cm"),
                    "obstacle": bool(state.get("obstacle")),
                    "brake": bool(state.get("brake")),
                    "ai_block": bool(state.get("ai_block")),
                    "danger_level": state.get("danger_level") or "green",
                    "retreat": bool(state.get("retreat")),
                    "score": float(state.get("obstacle_score") or 0.0),
                    "est_cm": state.get("est_cm"),
                    "t": state.get("actual_throttle"),
                    "s": state.get("actual_steer"),
                    "come": come_to_me.public_status(dict(state.get("come") or {})),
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
                        output.condition.wait()
                        frame = output.view_frame or output.frame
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

        # Static Vite UI (fallback to embedded PAGE if no build).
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
                if path.startswith("/assets/") or path.startswith("/icons/"):
                    self.send_header("Cache-Control", "public, max-age=86400")
                else:
                    self.send_header("Cache-Control", "no-cache")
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
        path = parsed.path
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
            if not isinstance(payload, dict):
                payload = {}
        except Exception:
            payload = {}

        if path == "/settings":
            self._json(200, apply_settings_patch(payload))
            return

        if path == "/come/start":
            sid = str(payload.get("session_id") or payload.get("session") or "").strip()
            self._json(200, start_come(sid))
            return

        if path == "/come/stop":
            self._json(200, stop_come())
            return

        if path == "/sound":
            self._json(200, save_sound_cfg(payload))
            return

        if path == "/sound/test":
            # Prefer posted overrides, then play
            if payload:
                save_sound_cfg(payload)
            self._json(200, run_sound_chirp())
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
            try:
                _ws_send_text(self.wfile, json.dumps(settings_snapshot(), separators=(",", ":")))
            except Exception:
                pass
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
                    if isinstance(payload, dict) and payload.get("type") == "settings":
                        apply_settings_patch(payload)
                    continue
                apply_cmd(text)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            with _ws_clients_lock:
                _ws_clients.discard(self.wfile)
                alone = len(_ws_clients) == 0
            # Only hard-stop when last controller disconnects.
            if alone:
                apply_cmd("t=0;s=0")

    def log_message(self, fmt: str, *args) -> None:
        msg = fmt % args
        # /status + MJPEG spam kills responsiveness when multiple phones poll.
        if " /status " in msg or " /stream.mjpg " in msg:
            return
        logging.info("%s - %s", self.client_address[0], msg)


class ThreadingServer(socketserver.ThreadingMixIn, server.HTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def main() -> None:
    global car, oled
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    state["ip"] = local_ip()

    i2c = busio.I2C(SCL, SDA)
    # OLED stays blank until motor/servo self-test finishes
    oled = SSD1306_I2C(128, 32, i2c, addr=0x3C)
    oled_blank()
    global battery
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

    picam2 = Picamera2()
    cfg = picam2.create_video_configuration(
        main={"size": (WIDTH, HEIGHT), "format": "RGB888"},
        controls={"FrameRate": FPS},
        transform=Transform(hflip=True, vflip=True),
    )
    picam2.configure(cfg)
    picam2.start_recording(JpegEncoder(), FileOutput(output))

    stop_evt = threading.Event()
    threading.Thread(target=control_loop, args=(stop_evt,), daemon=True).start()
    threading.Thread(target=ai_loop, args=(stop_evt,), daemon=True).start()
    threading.Thread(target=come_loop, args=(stop_evt,), daemon=True).start()

    logging.info(
        "floor app http://%s:%s/  power=%s%% mode=%s",
        state["ip"],
        PORT,
        int(state["power"] * 100),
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
        picam2.stop_recording()


if __name__ == "__main__":
    main()
