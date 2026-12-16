# Proximity / stream (updated 2026-12-14)

## Distance source
**Object capture only** (corridor gabarit + bbox `est_cm`). Danger-zone rectangle removed — do not restore as stop sensor.

## Levels
`danger_level` name kept for HUD colors: green/yellow/red from nearest corridor object vs `stop_cm`.

## Modes
- `manual` — pad only
- `ai` — pad + object stop/retreat
- `roam` — AUTO room cruise (see `object-only-roam-2026-12-14`)

## Stream
:8088 MJPEG + overlays (corridor poly, object boxes, prox HUD).