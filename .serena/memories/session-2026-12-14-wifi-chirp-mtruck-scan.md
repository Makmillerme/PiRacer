# Boot WiFi chirp fix (2026-12-14 ~14:22)

## Why no auto sound after reboot
NM journal: dispatcher `99-piracer-wifi-chirp` **exec failed: No such file or directory** — classic **CRLF shebang** (`#!/bin/sh\r`). File looked present via ls but kernel could not exec.
Also WiFi `up` fires before floor_app finishes boot self-test.

## Fix
1. Reinstall dispatcher with Unix LF; wait up to 90s for `POST /sound/test` then fallback script
2. `boot_self_test` end: if SSID present → `chirp_pattern(car=vehicle)` (after motors/servo test)

## Sound settings kept
duty=0.17 dither_hz=250 tuk_s=0.14 mode=dither cap≤0.20