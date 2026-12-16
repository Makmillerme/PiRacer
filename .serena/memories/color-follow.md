# Color follow

`target_area` = desired blob fraction of FULL frame at stand-off (NOT search ROI).
- area < target → approach
- area > too_close → reverse
`min_area` = noise floor / **detection range**.

## Long-range (2026-12-16)
User asked for much farther color detection.
- Default `min_area` **0.0001** (was 0.0008) ≈ ~8× smaller blob accepted.
- Morph kernel **3×3** (was 5×5 OPEN) — large OPEN ate distant markers.
- HSV presets: slightly lower S/V floors for desaturated far markers.
- UI min slider: 0.00005..0.005 (`/100000`).
- Presets Дрібний/Середній/Великий mins: 0.00008 / 0.0001 / 0.0002.

AI power = MAN slider. Search FWD→pause→REV→pause.