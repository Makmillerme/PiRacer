# Turn calibration: star = 90° unit (CONFIRMED)

**User confirmed 2026-12-16:** current star pattern perfectly spins the car ~90° in place on the floor.

## Theory (source of truth)
- **1 star = 90°** (calibration unit).
- **180° = 2× star**, **270° = 3×**, **360° = 4×**.
- Direction = which side the star **starts** on:
  - left / ←90°: `L↑ R↓ L↑ R↓`
  - right / 90°→: `R↑ L↓ R↑ L↓`
- No centering / straight between legs. Power = MAN slider.
- Timing: `turn_s_per_90` is the time budget for one 90° star; each leg uses `leg_s = turn_s_per_90 * 0.5`.

## Code
- `scripts/floor_app.py`: `_star_legs_for_side`, `_run_star_once`, `run_turn_test` — all L/R buttons and pattern=star use repeated stars (`repeats = degrees // 90`).
- UI: SettingsSheet turn block explains star×N theory.

## Do not regress
Do not reintroduce continuous arc, center-then-reverse pivot, or single long spin for multi-90 turns. Scale by repeating the confirmed star.