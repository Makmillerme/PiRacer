# Control UI + centralized settings (2026-12-14)

HTTP `:8088` only.

## Shared settings (server source of truth)
- Persist: `~/piracer_app/drive_settings.json` (power, mode, stop_cm) + `sound_chirp.json`
- API: `GET/POST /settings` → snapshot `{type,power,mode,stop_cm,sound}`
- WS: on connect send settings; broadcast on change; JSON `{"type":"settings",...}` also accepted as patch
- Drive cmds from React: only `t=;s=;b=` — no per-client power overwrite
- WS disconnect STOP only when **last** client leaves

## Client
- `useDrive`: hydrate `/settings`, apply WS + `/status` sync; setters POST `/settings`
- SettingsSheet sound via shared `sound` + `saveSound`

## Layout
Top-left ☰/⛶, top-right STOP; HUD left: PiRacer+t=+status+BAT/IP/WiFi; sheet scrollable.