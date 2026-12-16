# Come-to-me v2 (2026-12-14) — RSSI, no white screen

User rejected ArUco fullscreen beacon. Reasons for old bugs: low SEARCH_THROTTLE motor buzz; servo updated every frame; no MJPEG boxes.

## Now
- Come = Wi-Fi RSSI gradient toward current AP + obstacle avoid
- Session id only = who called
- **True phone homing** only if Pi is on **phone hotspot** (RSSI=phone). On MTruck RSSI=router — UI warns.
- Stream overlay: FOV + motion/obstacle boxes (`annotate_frame`)
- Servo: command latch + quantized steer; no continuous micro-throttle search

## Files
`come_to_me.py` RssiHomer; `floor_app` come_loop/ai overlay; web no ComeBeacon.