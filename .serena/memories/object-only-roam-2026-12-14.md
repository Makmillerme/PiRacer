# Object-only avoidance + AUTO roam (2026-12-14)

## Change
- Removed danger-zone rect as distance source. Stop/prox from **object capture** in gabarit corridor (`metric_in_corridor` + bbox `est_cm` vs `stop_cm`).
- HUD: corridor polygon + object boxes; `prox:green|yellow|red` (no DANGER rect).
- New drive mode **`roam` (AUTO)**: cruise `ROAM_THROTTLE=0.52`, yellow soft-steer away via `obj_side`, red → hard brake + retreat (same as AI), then `turn` phase `ROAM_TURN_S=0.85`.
- STOP in roam drops to **manual**.
- Modes cycle UI: MAN → ШІ → AUTO (Q key / settings button).

## Files
- `scripts/floor_app.py`, `scripts/vision_geometry.py` (no `danger_zone_rect`)
- Web: `lib/drive.ts` (`roam`), `SettingsSheet`, `useDrive`, `App`

## Deploy
- Pi `192.168.0.215` `~/piracer_app/{floor_app.py,vision_geometry.py,web_dist}`
- `piracer-floor.service` active; `/settings` accepts `mode:roam`

## How to use
Settings → Режим → tap until **AUTO · кімната**. Space = STOP → manual.