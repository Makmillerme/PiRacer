# OLED + stream UI (2026-12-14 ~04:51)

## OLED 3 lines (after boot self-test only)
1. `WiFi <SSID>`
2. SSH IP (wlan0)
3. `BAT xx%` (INA219)
OLED stays blank during motor/servo self-test.

## Stream HUD (`#netinfo`)
- BAT %
- IP
- WiFi SSID
Fed by `/status` fields `batt_pct`, `ip`, `ssid`.

## Wi-Fi roam (`wifi_signal_roam.py`)
1. Prefer **POCO X6 5G** when visible
2. Else strongest open AP
3. Fallback OnePlus

## Autostart
`piracer-wifi-roam.service` + `piracer-floor.service` enabled WantedBy=multi-user.target.
