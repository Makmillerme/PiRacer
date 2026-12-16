# PiRacer Web (Vite PWA)

Android-friendly control UI. Built statically; served by `floor_app` on the Pi.

## Dev

```powershell
cd web
npm install
npm run dev
```

Proxies API/stream to `192.168.0.215:8088` (edit `vite.config.ts` if IP changes).

## Build & deploy to Pi

```powershell
cd web
npm run build
```

Copy `web/dist/*` → `/home/piracer/piracer_app/web_dist/` and restart `piracer-floor.service`.

## Install on Android

1. Power on car → wait for OLED IP (after self-test + Wi‑Fi chirp).
2. Chrome → `http://<IP>:8088/`
3. Menu → **Install app** / **Add to Home screen**.
